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
import { nameClashFrom } from '../../../utils/nameClashToast'
import { invalidateNetworkQueries, saveProjectQuietly } from '../../../utils/projectActions'

export type StartRequest =
  | { name: string; templateId: string; params?: Record<string, unknown> }
  | { name: string; templateId?: never }
type Binding = { name: string | null; id: string | null }
type Pending = { request: StartRequest; binding: Binding }
export type CreateBlank = (name: string) => Promise<{ saved: string }>

function currentBinding(): Binding {
  const { currentProject, lastProjectId } = useUIStore.getState()
  return { name: currentProject, id: currentProject ? lastProjectId : null }
}

function sameBinding(before: Binding, now: Binding) {
  return before.name === now.name && before.id === now.id
}

function checkBinding(before: Binding) {
  if (!sameBinding(before, currentBinding())) throw new Error(text.activeChanged)
}

export function useStartCreation({ taken, disabled, createBlank, onOpened }: {
  taken: readonly string[]
  disabled?: string
  createBlank?: CreateBlank
  onOpened: (projectId: string) => void
}) {
  const query = useQueryClient()
  const template = useCreateFromTemplate({ guarded: true })
  const operation = useRef(false)
  const waiting = useRef<Pending | null>(null)
  const lastRequest = useRef<StartRequest | null>(null)
  const created = useRef<{ name: string; blank: boolean; binding: Binding } | null>(null)
  const [stage, setStage] = useState<'checking' | 'creating' | 'opening'>()
  const [error, setError] = useState<string>()
  const [nameConflict, setNameConflict] = useState(false)
  const [confirming, setConfirming] = useState<string | false>(false)
  const [hasCreated, setHasCreated] = useState(false)

  async function identify() {
    const saved = created.current
    if (!saved) return
    checkBinding(saved.binding)
    setStage('opening')
    const projects = await projectsApi.list()
    checkBinding(saved.binding)
    const matches = projects.filter(project => project.name === saved.name)
    const id = matches.length === 1 ? matches[0].id : undefined
    if (!id) throw new Error(text.openFailed)
    const store = useUIStore.getState()
    store.noteNewProjectCreated(saved.blank ? 'blank' : 'template')
    if (saved.blank) invalidateNetworkQueries(query, saved.name)
    store.setCurrentProject(saved.name, id)
    onOpened(id)
  }

  async function create({ request, binding }: Pending) {
    checkBinding(binding)
    setStage('creating')
    try {
      if (request.templateId !== undefined) {
        const result = await template.mutateAsync(request)
        created.current = { name: result.imported, blank: false, binding }
      } else {
        if (!createBlank) throw new Error(text.blankUnavailable)
        const result = await createBlank(request.name)
        created.current = { name: result.saved, blank: true, binding }
      }
    } catch (failure) {
      const response = (failure as { response?: {
        status?: number; data?: { detail?: { error_kind?: string } }
      } })?.response
      const kind = response?.data?.detail?.error_kind
      const blank = request.templateId === undefined
      if ((response?.status === 409 && (kind === 'project_exists' ||
        (!blank && nameClashFrom(blockerMessage(failure)) === request.name))) ||
        (blank && response?.status === 403 && kind === 'project_view_only')) {
        setNameConflict(true)
        return
      }
      throw failure
    }
    setHasCreated(true)
    await identify()
  }

  function denial(request: StartRequest) {
    return disabled ?? (!navigator.onLine ? text.offline : undefined) ??
      (request.templateId === undefined && !createBlank ? text.blankUnavailable : undefined) ??
      nameProblem(request.name, taken)
  }

  async function run(task: () => Promise<void>) {
    if (operation.current) return
    operation.current = true
    setError(undefined)
    setNameConflict(false)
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
    start, confirm, stage, error, confirming, hasCreated, nameConflict,
    clearNameConflict: () => setNameConflict(false),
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
