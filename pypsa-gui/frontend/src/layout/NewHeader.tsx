// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The parts of the new page frame's header with the app's own state behind them.
import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { useNavigate } from 'react-router-dom'
import { projectsApi } from '../api/projects'
import { authEnabled } from '../auth/config'
import { EditLock } from '../frame/EditLock'
import { focusPage } from '../frame/Frame'
import { Header } from '../frame/Header'
import { OtherProject } from '../frame/OtherProject'
import { SavedState } from '../frame/SavedState'
import { useOtherProject } from '../frame/useOtherProject'
import { useLLMSettingsAvailable } from '../hooks/useLLMSettings'
import { useLocalSettingsAvailable } from '../hooks/useLocalSettings'
import { useUIStore } from '../store/uiStore'
import type { OpenProject, UseSave } from '../ui/contracts'
import { projectRoot } from '../utils/projectTree'
import { uiModeToast } from '../utils/uiMode'

/** The open network. A project saved under another one is a scenario of the project at the top. */
function useOpenProject(): OpenProject {
  const open = useUIStore(s => s.currentProject)
  const name = useUIStore(s => s.projectName)
  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list, staleTime: 10_000 })
  const me = open ? projects?.find(p => p.id === open || p.name === open) : undefined
  const top = me && projects ? projectRoot(projects, me.name) : undefined
  if (me && top && top !== me.name) {
    return { id: projects?.find(p => p.name === top)?.id ?? top, name: top, scenario: { id: me.id ?? me.name, name } }
  }
  return { id: me?.id ?? open, name, scenario: null }
}

/** `running`: a calculation is on, so nothing can be saved now; its own line says so. */
export function NewHeader({ save, saveNow, saving, running }: Pick<UseSave, 'save' | 'saveNow' | 'saving'> & { running: boolean }) {
  const project = useOpenProject()
  const navigate = useNavigate()
  const mode = useUIStore(s => s.uiMode)
  const readOnly = useUIStore(s => s.readOnly)
  const assistantOpen = useUIStore(s => s.assistantDockOpen)
  const { setSlidePanel, setUiMode, setAssistantDockOpen, setAssistantEntry } = useUIStore.getState()
  const local = useLocalSettingsAvailable()
  const llm = useLLMSettingsAvailable()
  // `save` is null for a network without a name and without edits; it can still be saved under one.
  const toSave = save ? save.state !== 'saved' && save.state !== 'saving' && save.state !== 'viewOnly' : project.id === null
  return (
    // A click in the header is no click beside the open page, which would close it.
    <div className="contents" data-no-panel-close>
      <Header
        assistant={assistantOpen ? null : { label: 'Assistant', onClick: () => { setAssistantEntry('compose'); setAssistantDockOpen(true) } }}
        mode={mode}
        onHome={() => navigate('/projects')}
        onLibrary={() => setSlidePanel('library')}
        onModeAgain={() => setUiMode(mode, { explicit: true })}
        onMode={next => { setUiMode(next, { explicit: true }); toast.success(uiModeToast(next)) }}
        onOpenProject={() => setSlidePanel('scenarios')}
        onSettings={local || llm ? () => setSlidePanel('settings') : undefined}
        project={project}
        saved={<SavedState onOpenVersions={() => setSlidePanel('snapshots')} onSave={toSave && !saving && !running && !readOnly ? saveNow : undefined} save={save} />}
      />
    </div>
  )
}

/** Without sign-in nobody else can hold the project. */
export function OpenEditLock() {
  const readOnly = useUIStore(s => s.readOnly)
  const reason = useUIStore(s => s.readOnlyReason)
  const holder = useUIStore(s => s.lockHolderEmail)
  const owner = useUIStore(s => s.ownerEmail)
  if (!authEnabled || !readOnly) return null
  return <EditLock holder={holder} owner={owner} reason={reason} />
}

export function OpenOtherProject() {
  const other = useOtherProject()
  const shown = other !== null
  // The buttons go with the line; a keyboard focus that was on them goes to the page.
  useEffect(() => {
    if (!shown) return
    return () => { if (document.activeElement === document.body) focusPage() }
  }, [shown])
  if (!other) return null
  const { mismatch, busy, reload, adopt, abort, reloadError, switchError } = other
  return (
    <OtherProject
      abortAndSwitch={abort && { label: 'Abort and switch', onClick: abort }}
      busy={busy !== null}
      here={mismatch.tab}
      onReload={reload}
      onSwitch={adopt}
      reloadFault={reloadError}
      server={mismatch.backend}
      switchFault={switchError}
    />
  )
}
