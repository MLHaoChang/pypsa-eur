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
import { saveBeforeLeaving } from '../../../utils/projectActions'
import { mismatchSentence, type ProjectMismatch } from '../../../utils/projectMismatch'

export type StartRequest = { name: string; templateId: string; params?: Record<string, unknown> }
type Binding = { name: string | null; id: string | null; file: string | null }
type Pending = { binding: Binding; request?: StartRequest }
type Stage = 'checking' | 'saving' | 'creating' | 'opening'
type FailureAction = 'create' | 'save' | 'open'

function currentBinding(): Binding {
  const { currentProject, lastProjectId, unsavedNetwork } = useUIStore.getState()
  return currentProject
    ? { name: currentProject, id: lastProjectId === currentProject ? null : lastProjectId, file: null }
    : { name: null, id: null, file: unsavedNetwork }
}

function sameBinding(before: Binding, now: Binding) {
  return before.name === now.name && (before.id === null || before.id === now.id) && before.file === now.file
}

function checkBinding(before: Binding) {
  const now = currentBinding()
  if (!sameBinding(before, now)) throw new Error(text.activeChanged)
  // The projects list fills in the ID of a tab first restored by name.
  // Once known, keep comparing that concrete ID across later awaits.
  before.id ??= now.id
}

function checkOpeningMismatch(before: ProjectMismatch | null, name: string) {
  const now = useUIStore.getState().projectMismatch
  if (now !== before && now?.backend !== name) throw new Error(text.activeChanged)
}

export function useStartCreation({ taken, disabled, blankAvailable, onOpened }: {
  taken: readonly string[]
  disabled?: string
  blankAvailable?: boolean
  onOpened: (projectId: string) => void
}) {
  const query = useQueryClient()
  const template = useCreateFromTemplate({ guarded: true })
  const operation = useRef(false)
  const waiting = useRef<Pending | null>(null)
  const lastRequest = useRef<StartRequest | null>(null)
  const created = useRef<{ name: string; blank: boolean; binding: Binding } | null>(null)
  const stageRef = useRef<Stage | undefined>(undefined)
  const [stage, setVisibleStage] = useState<Stage>()
  function setStage(next?: Stage) {
    stageRef.current = next
    setVisibleStage(next)
  }
  const [error, setError] = useState<string>()
  const [nameConflict, setNameConflict] = useState(false)
  const [confirming, setConfirming] = useState<string | false>(false)
  const [createdName, setCreatedName] = useState<string>()
  const [failureAction, setFailureAction] = useState<FailureAction>('create')
  const [canContinue, setCanContinue] = useState(false)
  const [confirmingUnbound, setConfirmingUnbound] = useState(false)

  async function identify(binding: Binding, activate = false) {
    const saved = created.current
    if (!saved) return
    setStage('opening')
    checkBinding(binding)
    const mismatch = useUIStore.getState().projectMismatch
    const projects = await projectsApi.list()
    checkBinding(binding)
    checkOpeningMismatch(mismatch, saved.name)
    const matches = projects.filter(project => project.name === saved.name)
    const id = matches.length === 1 ? matches[0].id : undefined
    if (!id) throw new Error(text.openFailed)
    if (activate) {
      await projectsApi.activate(id)
      checkBinding(binding)
      checkOpeningMismatch(mismatch, saved.name)
    }
    const store = useUIStore.getState()
    store.noteNewProjectCreated(saved.blank ? 'blank' : 'template')
    store.setCurrentProject(saved.name, id)
    // If a subscriber changed the latch during binding, leave its newer state.
    if (useUIStore.getState().projectMismatch === store.projectMismatch) store.setProjectMismatch(null)
    onOpened(id)
  }

  async function create(request: StartRequest, binding: Binding) {
    const blocked = denial(request)
    if (blocked) throw new Error(blocked)
    checkBinding(binding)
    setStage('creating')
    const blank = request.templateId === 'blank'
    try {
      const result = await template.mutateAsync(request)
      created.current = { name: result.imported, blank, binding }
    } catch (failure) {
      const response = (failure as { response?: {
        status?: number; data?: { detail?: { error_kind?: string } }
      } })?.response
      const kind = response?.data?.detail?.error_kind
      if ((response?.status === 409 && (kind === 'project_exists' ||
        nameClashFrom(blockerMessage(failure)) === request.name)) ||
        (blank && response?.status === 403 && kind === 'project_view_only')) {
        setNameConflict(true)
        return
      }
      throw failure
    }
    // The template endpoint has already activated the created project on
    // the server. Block outgoing writes before attempting the identity lookup.
    const store = useUIStore.getState()
    if (store.currentProject && store.currentProject !== created.current.name) {
      store.setProjectMismatch({ tab: store.currentProject, backend: created.current.name })
    }
    setCreatedName(created.current.name)
    await identify(binding)
  }

  function denial(request: StartRequest) {
    return disabled ?? (!navigator.onLine ? text.offline : undefined) ??
      (request.templateId === 'blank' && !blankAvailable ? text.blankUnavailable : undefined) ??
      nameProblem(request.name, taken)
  }

  async function run(task: () => Promise<void>) {
    if (operation.current) return
    operation.current = true
    setError(undefined)
    setNameConflict(false)
    setCanContinue(false)
    try {
      await task()
    } catch (failure) {
      setFailureAction(stageRef.current === 'saving' ? 'save' : created.current ? 'open' : 'create')
      setError(blockerMessage(failure))
    } finally {
      operation.current = false
      setStage(undefined)
    }
  }

  async function complete(pending: Pending) {
    if (pending.request) await create(pending.request, pending.binding)
    else await identify(pending.binding, true)
  }

  async function checkDirty(pending: Pending) {
    const { binding } = pending
    setStage('checking')
    const undo = await networkApi.undoInfo()
    checkBinding(binding)
    const inFile = undo.in_file ?? !(undo.unsaved || (!!binding.name && undo.depth > 0))
    if (!inFile || binding.file || (binding.name && useUIStore.getState().saveHeldForResults)) {
      waiting.current = pending
      setConfirming(binding.name ?? binding.file ?? text.loadedNetwork)
      setConfirmingUnbound(!binding.name)
      return
    }
    await complete(pending)
  }

  async function start(input: StartRequest) {
    if (operation.current || waiting.current || created.current) return
    const request = { ...input, name: input.name.trim() }
    lastRequest.current = request
    const blocked = denial(request)
    if (blocked) { setFailureAction('create'); setError(blocked); return }
    await run(() => checkDirty({ request, binding: currentBinding() }))
  }

  function restoreCreatedFailure() {
    const saved = created.current
    setFailureAction('open')
    setError(saved ? (sameBinding(saved.binding, currentBinding()) ? text.openFailed : text.activeChanged) : undefined)
  }

  async function finish(save: boolean, input?: string) {
    const pending = waiting.current
    if (operation.current || !pending) return
    waiting.current = null
    setConfirming(false)
    setConfirmingUnbound(false)
    await run(async () => {
      if (pending.request) {
        const blocked = denial(pending.request)
        if (blocked) throw new Error(blocked)
      }
      checkBinding(pending.binding)
      if (!save) {
        await complete(pending)
        return
      }

      setStage('saving')
      const { binding } = pending
      let refusal: string | undefined
      if (binding.name) {
        const left = await saveBeforeLeaving(binding.name, false, reason => {
          refusal = (reason !== undefined && blockerMessage(reason)) || text.saveFailed
          return false
        })
        checkBinding(binding)
        if (left) {
          await complete(pending)
          return
        }
        if (!refusal && created.current) restoreCreatedFailure()
      } else {
        const name = input?.trim() ?? ''
        try {
          const names = (await projectsApi.list()).map(project => project.name)
          if (pending.request) names.push(pending.request.name)
          const takenName = names.some(existing => existing.toLowerCase() === name.toLowerCase())
          const invalid = nameProblem(name, takenName ? [name] : [])
          if (invalid) throw new Error(invalid)
          checkBinding(binding)
          // A real first save binds automatically. Keep the server's expected
          // binding check and avoid a rebind that could overwrite another project.
          const result = await projectsApi.save(name, false, true, name)
          checkBinding(binding)
          const store = useUIStore.getState()
          store.noteNewProjectCreated('file')
          store.setCurrentProject(result.saved)
          store.setProjectName(result.saved)
          void query.invalidateQueries({ queryKey: ['projects'] })
        } catch (failure) {
          checkBinding(binding)
          refusal = blockerMessage(failure) || text.saveFailed
        }
        if (!refusal) {
          await complete({ ...pending, binding: currentBinding() })
          return
        }
      }
      if (refusal) {
        waiting.current = pending
        setCanContinue(true)
        throw new Error(refusal)
      }
    })
  }

  function cancel() {
    waiting.current = null
    setConfirming(false)
    setConfirmingUnbound(false)
    setCanContinue(false)
    if (created.current) restoreCreatedFailure()
    else setError(undefined)
  }

  return {
    start, stage, error, failureAction, confirming, confirmingUnbound, canContinue, nameConflict,
    hasCreated: !!createdName, createdName,
    confirm: (name?: string) => finish(true, name),
    continueWithoutSaving: () => finish(false),
    retrySave() {
      const binding = waiting.current?.binding
      if (!binding) return
      setError(undefined)
      setCanContinue(false)
      setConfirming(binding.name ?? binding.file ?? text.loadedNetwork)
      setConfirmingUnbound(!binding.name)
    },
    clearNameConflict: () => setNameConflict(false),
    cancel,
    back() {
      cancel()
      setError(undefined)
      created.current = null
      lastRequest.current = null
      setCreatedName(undefined)
    },
    async openCreated() {
      const saved = created.current
      if (!saved || waiting.current) return
      await run(async () => {
        setStage('opening')
        const binding = currentBinding()
        const mismatch = useUIStore.getState().projectMismatch
        const { loaded_project: backend } = await networkApi.getMeta()
        checkBinding(binding)
        const store = useUIStore.getState()
        if (store.projectMismatch !== mismatch) throw new Error(text.activeChanged)
        if (backend === saved.name) {
          // Undo and save would target the new project, not the displayed tab.
          await identify(binding, true)
          return
        }
        if (backend !== binding.name) {
          if (binding.name && backend) {
            const current = { tab: binding.name, backend }
            store.setProjectMismatch(current)
            throw new Error(mismatchSentence(current))
          }
          throw new Error(text.recoveryBindingUnknown)
        }
        // The fresh sample confirms alignment. Clear the latch so an explicit
        // save of the displayed project can use the ordinary write path.
        if (mismatch) store.setProjectMismatch(null)
        await checkDirty({ binding })
      })
    },
    async retry() {
      const saved = created.current
      if (saved) await run(() => identify(saved.binding))
      else if (lastRequest.current) await start(lastRequest.current)
    },
  }
}
