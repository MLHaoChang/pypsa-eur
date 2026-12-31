// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { networkApi } from '../../../api/network'
import { projectsApi } from '../../../api/projects'
import { nameProblem } from '../../../components/workbook/workbookWords'
import { useCreateFromTemplate } from '../../../hooks/useCreateFromTemplate'
import { useUIStore } from '../../../store/uiStore'
import { startNewText as text } from '../../../texts/pages/startNew'
import { blockerMessage } from '../../../utils/blockerMessage'
import { invalidateNetworkQueries, saveProjectQuietly } from '../../../utils/projectActions'

export type StartRequest =
  | { name: string; templateId: string; params?: Record<string, unknown> }
  | { name: string; templateId?: never }
type Binding = { name: string | null; id: string | null }
type Pending = { request: StartRequest; binding: Binding }

function currentBinding(): Binding {
  const { currentProject, lastProjectId } = useUIStore.getState()
  return { name: currentProject, id: currentProject ? lastProjectId : null }
}

function checkBinding(before: Binding) {
  const now = currentBinding()
  if (before.name !== now.name || before.id !== now.id) throw new Error(text.activeChanged)
}

export function useStartCreation({ taken, disabled, onOpened }: {
  taken: readonly string[]
  disabled?: string
  onOpened: (projectId: string) => void
}) {
  const query = useQueryClient()
  const template = useCreateFromTemplate()
  const operation = useRef(false)
  const waiting = useRef<Pending | null>(null)
  const lastRequest = useRef<StartRequest | null>(null)
  const created = useRef<{ name: string; blank: boolean } | null>(null)
  const [stage, setStage] = useState<'checking' | 'creating' | 'opening'>()
  const [error, setError] = useState<string>()
  const [confirming, setConfirming] = useState<string | false>(false)
  const [hasCreated, setHasCreated] = useState(false)

  async function identify() {
    const saved = created.current
    if (!saved) return
    setStage('opening')
    const projects = await projectsApi.list()
    const matches = projects.filter(project => project.name === saved.name)
    const id = matches.length === 1 ? matches[0].id : undefined
    if (!id) throw new Error(text.openFailed)
    const store = useUIStore.getState()
    if (saved.blank) {
      store.noteNewProjectCreated('blank')
      invalidateNetworkQueries(query, saved.name)
      void query.invalidateQueries({ queryKey: ['projects'] })
      store.setCurrentProject(saved.name)
      store.setProjectName(saved.name)
    }
    store.setLastProjectId(id)
    onOpened(id)
  }

  async function create({ request, binding }: Pending) {
    checkBinding(binding)
    setStage('creating')
    if (request.templateId !== undefined) {
      const result = await template.mutateAsync(request)
      created.current = { name: result.imported, blank: false }
    } else {
      await networkApi.resetNetwork()
      const result = await projectsApi.save(request.name)
      created.current = { name: result.saved, blank: true }
    }
    setHasCreated(true)
    await identify()
  }

  function denial(request?: StartRequest) {
    return disabled ?? (!navigator.onLine ? text.offline : undefined) ?? (request ? nameProblem(request.name, taken) : null)
  }

  async function run(task: () => Promise<void>) {
    if (operation.current) return
    operation.current = true
    setError(undefined)
    try {
      await task()
    } catch (failure) {
      setError(blockerMessage(failure))
    } finally {
      operation.current = false
      setStage(undefined)
    }
  }

  async function start(input: StartRequest) {
    if (operation.current || waiting.current || created.current) return
    const request = { ...input, name: input.name.trim() }
    lastRequest.current = request
    const blocked = denial(request)
    if (blocked) { setError(blocked); return }
    await run(async () => {
      const binding = currentBinding()
      if (binding.name) {
        setStage('checking')
        const undo = await networkApi.undoInfo()
        checkBinding(binding)
        if (undo.unsaved || undo.depth > 0) {
          waiting.current = { request, binding }
          setConfirming(binding.name)
          return
        }
      }
      await create({ request, binding })
    })
  }

  async function confirm() {
    const pending = waiting.current
    if (operation.current || !pending) return
    waiting.current = null
    setConfirming(false)
    await run(async () => {
      const blocked = denial(pending.request)
      if (blocked) throw new Error(blocked)
      checkBinding(pending.binding)
      setStage('checking')
      if (!pending.binding.name || !await saveProjectQuietly(pending.binding.name)) throw new Error(text.saveFailed)
      await create(pending)
    })
  }

  return {
    start, confirm, stage, error, confirming, hasCreated,
    cancel() {
      waiting.current = null
      setConfirming(false)
    },
    async retry() {
      if (created.current) await run(identify)
      else if (lastRequest.current) await start(lastRequest.current)
    },
  }
}
