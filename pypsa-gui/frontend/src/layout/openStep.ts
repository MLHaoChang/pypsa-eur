// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { create } from 'zustand'
import type { FlowSectionId } from '../api/flow'
import { newFrame } from '../frame/frameSwitch'
import { STEPS } from '../frame/steps'
import { useUIStore, type SlidePanel } from '../store/uiStore'
import type { Mode } from '../ui/contracts'
import { openSectionInExpert, openSectionInGuided } from './flowNavigation'

interface PlaceOrigin {
  project: string
  projectId: string | null
  panel: SlidePanel | null
  section: FlowSectionId | null
}

/** Several steps share an old section. Place also remembers the view its own page opened over. */
export const useLastStep = create<{ last: string | null; placeOrigin: PlaceOrigin | null }>(() => ({
  last: null, placeOrigin: null,
}))

// Match both views that the existing mode switch uses for this section.
useUIStore.subscribe(ui => {
  const { placeOrigin } = useLastStep.getState()
  if (placeOrigin && (ui.currentProject !== placeOrigin.project || ui.lastProjectId !== placeOrigin.projectId
    || ui.activeSection !== 'project' || (ui.activeSlidePanel !== 'hubDesign' && ui.activeSlidePanel !== 'horizon')
    || ui.fieldDrawer)) useLastStep.setState({ placeOrigin: null })
})

export function closePlaceStep(): void {
  const { placeOrigin } = useLastStep.getState()
  if (!placeOrigin) return
  useLastStep.setState({ placeOrigin: null })
  const ui = useUIStore.getState()
  ui.setSlidePanel(placeOrigin.panel)
  ui.setActiveSection(placeOrigin.section)
}

/** Keep one navigation entry for rebuilt steps and steps still on their old pages. */
export function openStep(id: string, mode: Mode): void {
  const step = STEPS.find(s => s.id === id)
  if (!step) return
  const ui = useUIStore.getState()
  const placeOrigin = id === 'place' && newFrame() && ui.currentProject
    ? useLastStep.getState().placeOrigin ?? {
      project: ui.currentProject, projectId: ui.lastProjectId, panel: ui.activeSlidePanel, section: ui.activeSection,
    } : null
  if (placeOrigin) ui.setFieldDrawer(null)
  else useLastStep.setState({ placeOrigin: null })
  const section = step.group ? step.oldSections?.[0] : undefined
  if (step.group) useLastStep.setState({ last: id })
  if (mode === 'guided' && section) openSectionInGuided(section)
  else if (step.oldPanel) ui.setSlidePanel(step.oldPanel as SlidePanel)
  else if (section) openSectionInExpert(section)
  if (placeOrigin) useLastStep.setState({ placeOrigin })
}
