// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useState, type ReactNode } from 'react'
import { Frame, focusPage } from '../frame/Frame'
import { StepList } from '../frame/StepList'
import { GROUPS, STEPS, stepOfPanel, stepOfSection, stepsFor } from '../frame/steps'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { useOpenProjectIsStudy, useOpenProjectKindPending } from '../hooks/useOpenProjectKind'
import { STEP_SECTION, useHubDesignStore } from '../pages/hubDesign/hubDesignStore'
import { useUIStore } from '../store/uiStore'
import type { StepGroup } from '../ui/contracts'
import { openSectionInGuided } from './flowNavigation'
import Sidebar from './Sidebar'

/** Below this width the list would leave the page too little room. */
const NARROW = '(max-width: 1100px)'

const groupOf = (stepId: string | null): StepGroup => STEPS.find(s => s.id === stepId)?.group ?? 'site'

/** The step list over today's sections. Goes when the pages of the steps are rebuilt. */
function useSteps() {
  const panel = useUIStore(s => s.activeSlidePanel)
  const section = useUIStore(s => s.activeSection)
  const card = useHubDesignStore(s => s.step)
  const narrow = useMediaQuery(NARROW)
  const assistant = useUIStore(s => s.assistantDockOpen)
  const readOnly = useUIStore(s => s.readOnly)
  const [last, setLast] = useState<string | null>(null)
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
    const to = STEPS.find(s => s.id === id)?.oldSections?.[0]
    if (!to) return
    setLast(id)
    openSectionInGuided(to)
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
        // The server says nothing about a step yet, so none reads "done" or "assumed".
        states={{}}
        steps={stepsFor('guided')}
      />
    </div>
  )
  return { list, folded }
}

/**
 * Today's app inside the new frame. Expert keeps its sidebar until its tree is
 * built, and so does a planning → dynamics study, which has steps of its own.
 * Else the sidebar is out of sight in Guided but stays mounted: it holds the
 * autosave and the dialogs for a new project and for import and export. Without
 * an open project there are no steps, as on the start page and the project list.
 */
export function NewFrame({ header, bands, statusBar, assistant, children }: { header: ReactNode; bands: ReactNode; statusBar: ReactNode; assistant: ReactNode; children: ReactNode }) {
  const mode = useUIStore(s => s.uiMode)
  const { list, folded } = useSteps()
  const project = useUIStore(s => s.currentProject)
  const isStudy = useOpenProjectIsStudy()
  const kindPending = useOpenProjectKindPending()
  const hideSidebar = mode === 'guided' && !isStudy
  const showSteps = hideSidebar && !!project && !kindPending
  return (
    <Frame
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
      <div className="flex min-h-0 flex-1 overflow-hidden">{children}</div>
    </Frame>
  )
}
