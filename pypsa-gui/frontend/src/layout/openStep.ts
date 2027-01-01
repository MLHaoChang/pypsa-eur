// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { create } from 'zustand'
import type { FlowSectionId } from '../api/flow'
import { newFrame } from '../frame/frameSwitch'
import { STEPS } from '../frame/steps'
import { useLookedAtStore } from '../pages/guided/shell/lookedAt'
import { useUIStore, type SlidePanel } from '../store/uiStore'
import type { Mode } from '../ui/contracts'
import { openSectionInExpert, openSectionInGuided } from './flowNavigation'

interface PlaceOrigin {
  project: string
  projectId: string | null
  draftId: number
  panel: SlidePanel | null
  section: FlowSectionId | null
}

/** Several steps share an old section. Place also remembers the view its own page opened over. */
export const useLastStep = create<{ last: string | null; placeOrigin: PlaceOrigin | null }>(() => ({
  last: null, placeOrigin: null,
}))

let nextDraft = 0
const draftIds = new Map<string, number>()
const identity = (name: string, id: string | null) => id && id !== name ? `id:${id}` : `name:${name}`
const draftFor = (name: string, id: string | null) => {
  const key = identity(name, id)
  const existing = draftIds.get(key)
  if (existing !== undefined) return existing
  const next = ++nextDraft
  draftIds.set(key, next)
  return next
}

useUIStore.subscribe((ui, previous) => {
  if (!newFrame()) return
  const { placeOrigin } = useLastStep.getState()
  const oldName = previous.currentProject
  const name = ui.currentProject
  const oldId = previous.lastProjectId
  const id = ui.lastProjectId
  if (!name || !oldName) {
    if (placeOrigin) useLastStep.setState({ placeOrigin: null })
    return
  }
  const rename = ui.projectRename !== previous.projectRename
    && ui.projectRename?.from === oldName && ui.projectRename.to === name
  const enriched = name === oldName && (!oldId || oldId === oldName) && id && id !== name
  if (rename || enriched) {
    const from = identity(oldName, oldId)
    const to = identity(name, id)
    if (from !== to) {
      const draftId = draftIds.get(from)
      if (draftId !== undefined) draftIds.set(to, draftId)
      draftIds.delete(from)
      useLookedAtStore.getState().move(oldId ?? oldName, id ?? name)
    }
  }
  if (!placeOrigin) return
  if ((!rename && !enriched && (name !== placeOrigin.project || id !== placeOrigin.projectId))
    || ui.activeSection !== 'project' || (ui.activeSlidePanel !== 'hubDesign' && ui.activeSlidePanel !== 'horizon')
    || ui.fieldDrawer) {
    useLastStep.setState({ placeOrigin: null })
  } else if (rename || enriched) {
    useLastStep.setState({ placeOrigin: { ...placeOrigin, project: name, projectId: id } })
  }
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
      project: ui.currentProject, projectId: ui.lastProjectId, draftId: draftFor(ui.currentProject, ui.lastProjectId),
      panel: ui.activeSlidePanel, section: ui.activeSection,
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
