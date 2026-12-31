// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { create } from 'zustand'
import { STEPS } from '../frame/steps'
import { useUIStore, type SlidePanel } from '../store/uiStore'
import type { Mode } from '../ui/contracts'
import { openSectionInExpert, openSectionInGuided } from './flowNavigation'

/** The step opened last: several steps share a section of today, so the section alone does not tell which. */
export const useLastStep = create<{ last: string | null }>(() => ({ last: null }))

/** Opens a step or page where today's app keeps it. Goes when the pages are rebuilt. */
export function openStep(id: string, mode: Mode): void {
  const step = STEPS.find(s => s.id === id)
  if (!step) return
  const section = step.group ? step.oldSections?.[0] : undefined
  if (step.group) useLastStep.setState({ last: id })
  if (mode === 'guided' && section) openSectionInGuided(section)
  else if (step.oldPanel) useUIStore.getState().setSlidePanel(step.oldPanel as SlidePanel)
  else if (section) openSectionInExpert(section)
}
