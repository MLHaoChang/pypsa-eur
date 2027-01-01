// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useContext, useState, type ReactNode } from 'react'
import { AuthContext } from '../auth/authContext'
import { Frame, focusPage } from '../frame/Frame'
import { StepList } from '../frame/StepList'
import { GROUPS, STEPS, stepOfPanel, stepOfSection, stepsFor } from '../frame/steps'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { useOpenProjectIsStudy, useOpenProjectKindPending } from '../hooks/useOpenProjectKind'
import { useProjectFlow } from '../hooks/useProjectFlow'
import { GuidedPlace } from '../pages/guided/place/GuidedPlace'
import { usePlaceProgress } from '../pages/guided/place/placeProgress'
import { StepDrafts, StepDraftScope } from '../pages/guided/shell/stepDraft'
import { STEP_SECTION, useHubDesignStore } from '../pages/hubDesign/hubDesignStore'
import { useUIStore } from '../store/uiStore'
import type { StepGroup } from '../ui/contracts'
import { closePlaceStep, openStep, useLastStep } from './openStep'
import Sidebar from './Sidebar'

/** Below this width the list would leave the page too little room. */
const NARROW = '(max-width: 1100px)'

const groupOf = (stepId: string | null): StepGroup => STEPS.find(s => s.id === stepId)?.group ?? 'site'

/** The step list over today's sections. Goes when the pages of the steps are rebuilt. */
function useSteps(project: string | null) {
  const panel = useUIStore(s => s.activeSlidePanel)
  const section = useUIStore(s => s.activeSection)
  const card = useHubDesignStore(s => s.step)
  const narrow = useMediaQuery(NARROW)
  const assistant = useUIStore(s => s.assistantDockOpen)
  const readOnly = useUIStore(s => s.readOnly)
  const last = useLastStep(s => s.last)
  const placeProgress = usePlaceProgress(project)
  const [menu, setMenu] = useState(false)
  // Only a step's own page marks a step: not the library, the settings or the bare map.
  const step = panel === 'hubDesign' ? stepOfSection(section ?? STEP_SECTION[card], last) : stepOfPanel(panel)
  const current = step?.id ?? null
  // The group of the step in view is open; a click on a group's title overrules that until the step changes.
  const [clicked, setClicked] = useState<{ current: string | null; open: Partial<Record<StepGroup, boolean>> }>({ current, open: {} })
  const byHand = clicked.current === current ? clicked.open : {}
  const isOpen = (group: StepGroup) => byHand[group] ?? group === groupOf(current)
  const folded = narrow || assistant || readOnly || !current
  // A menu left open is closed when the list folds again.
  if (menu && !folded) setMenu(false)

  const open = (id: string) => {
    openStep(id, 'guided')
    if (!folded) return
    setMenu(false)
    focusPage()
  }

  const list = (
    // A click on a step is no click beside the open page, which would close it.
    <div className="contents" data-no-panel-close>
      <StepList
        current={current}
        folded={folded ? { label: step?.name ?? 'All steps', open: menu, onToggle: () => setMenu(!menu) } : undefined}
        groups={{
          site: { name: GROUPS.site, done: false, open: isOpen('site') },
          goals: { name: GROUPS.goals, done: false, open: isOpen('goals') },
          calculate: { name: GROUPS.calculate, done: false, open: isOpen('calculate') },
        }}
        onOpen={open}
        onToggleGroup={group => setClicked({ current, open: { ...byHand, [group]: !isOpen(group) } })}
        states={project ? { place: placeProgress } : {}}
        steps={stepsFor('guided')}
      />
    </div>
  )
  return { list, folded }
}

function PlacePage({ project, scope, mode }: { project: string; scope: string; mode: 'guided' | 'expert' }) {
  const { flow, section, isError } = useProjectFlow()
  const ordered = stepsFor(mode)
  const next = ordered[ordered.findIndex(step => step.id === 'place') + 1]
  return (
    <div className="min-h-0 flex-1 overflow-y-auto text-ui" data-no-panel-close>
      <div className="mx-auto w-full max-w-ui-page px-10 pt-8 pb-15">
        <GuidedPlace project={project} scope={scope}
          resultOutOfDate={!isError && !!flow && !flow.deferred && section('results')?.freshness === 'stale'}
          onBack={() => { closePlaceStep(); focusPage() }}
          onNext={() => { if (next) openStep(next.id, mode); focusPage() }} />
      </div>
    </div>
  )
}

/**
 * Today's app inside the new frame. Expert keeps its sidebar until its tree is
 * built, and so does a planning → dynamics study, which has steps of its own.
 * Else the sidebar is out of sight in Guided but stays mounted: it holds the
 * autosave and the dialogs for a new project and for import and export. Without
 * an open project there are no steps, as on the start page and the project list.
 */
export function NewFrame({ header, bands, statusBar, assistant, children }: { header: ReactNode; bands: ReactNode; statusBar: ReactNode; assistant: ReactNode; children: ReactNode }) {
  const actor = useContext(AuthContext)?.user?.id
  const mode = useUIStore(s => s.uiMode)
  const project = useUIStore(s => s.currentProject)
  // A scenario is a separately opened project in the current app.
  const projectId = useUIStore(s => s.lastProjectId)
  const scope = project ? projectId ?? project : null
  const { list, folded } = useSteps(project)
  const placeDraft = useLastStep(s => s.placeOrigin?.draftId)
  const isStudy = useOpenProjectIsStudy()
  const kindPending = useOpenProjectKindPending()
  const hideSidebar = mode === 'guided' && !isStudy
  const showSteps = hideSidebar && !!project && !kindPending
  return (
    <StepDrafts key={actor}><Frame
      assistant={assistant}
      bands={bands}
      fill
      header={header}
      mode={mode}
      statusBar={statusBar}
      steps={<>
        <div className={hideSidebar ? 'contents [&>aside]:hidden [&>button]:hidden [&>[data-testid=sidebar-flyout]]:hidden' : 'contents'}><Sidebar /></div>
        {showSteps && !folded && list}
      </>}
    >
      {showSteps && folded && <div className="flex-none border-b border-line px-4 py-2">{list}</div>}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {placeDraft !== undefined && project && scope && !kindPending && !isStudy
          ? <StepDraftScope id={placeDraft}><PlacePage key={placeDraft} project={project} scope={scope} mode={mode} /></StepDraftScope>
          : children}
      </div>
    </Frame></StepDrafts>
  )
}
