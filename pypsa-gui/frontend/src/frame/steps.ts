// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { FlowSectionId } from '../api/flow'
import type { Mode, Step, StepGroup } from '../ui/contracts'

// The one list of steps and pages: today the step list reads it, later the
// search and the assistant too. `oldPanel` and `oldSections` say where today's
// app keeps the content, and go when the step's page is rebuilt.

export const GROUPS: Readonly<Record<StepGroup, string>> = {
  site: 'Your site',
  goals: 'Your goals',
  calculate: 'Calculate',
}

const BOTH: readonly Mode[] = ['guided', 'expert']

export const STEPS: readonly Step[] = [
  { id: 'place', name: 'Place', group: 'site', modes: BOTH, oldPanel: 'horizon', oldSections: ['project'] },
  { id: 'load', name: 'Years and load', group: 'site', modes: BOTH, oldSections: ['loads', 'carriers'] },
  { id: 'connection', name: 'Site and grid connection', group: 'site', modes: BOTH, oldPanel: 'campusElectrical', oldSections: ['connection'] },
  { id: 'hours', name: 'Hour by hour', group: 'site', modes: BOTH, oldPanel: 'timeseries', oldSections: ['profiles'] },
  { id: 'equipment', name: 'What may be built', group: 'site', modes: BOTH, oldPanel: 'capacityBounds', oldSections: ['assets'] },
  { id: 'prices', name: 'Prices and contracts', group: 'site', modes: BOTH, oldPanel: 'economics', oldSections: ['commercial'] },
  { id: 'reliability', name: 'Reliability', group: 'goals', modes: BOTH, oldPanel: 'simparams', oldSections: ['scenarios'] },
  { id: 'outages', name: 'Outages and maintenance', group: 'goals', modes: BOTH, oldSections: ['scenarios'] },
  { id: 'limits', name: 'Technical limits', group: 'goals', modes: BOTH, oldSections: ['connection'] },
  { id: 'co2', name: 'CO2 and sustainability', group: 'goals', modes: BOTH, oldSections: ['scenarios'] },
  { id: 'money', name: 'Money', group: 'goals', modes: BOTH, oldSections: ['commercial'] },
  { id: 'check', name: 'Check', group: 'calculate', modes: BOTH, oldPanel: 'issues', oldSections: ['readiness'] },

  // Pages outside the steps. None of them marks a step as the current one.
  { id: 'result', name: 'Results', group: null, modes: BOTH, oldPanel: 'results', oldSections: ['results'] },
  { id: 'projects', name: 'Workspace', group: null, modes: BOTH, oldPanel: 'workspace' },
  { id: 'project', name: 'Project info', group: null, modes: BOTH, oldPanel: 'overview' },
  { id: 'versions', name: 'Network snapshots', group: null, modes: BOTH, oldPanel: 'snapshots' },
  { id: 'scenarios', name: 'Scenarios', group: null, modes: BOTH, oldPanel: 'scenarios' },
  { id: 'compare', name: 'Compare scenarios', group: null, modes: BOTH, oldPanel: 'compare' },
  { id: 'queue', name: 'Solve queue', group: null, modes: BOTH, oldPanel: 'solveQueue' },
  { id: 'reports', name: 'Reports', group: null, modes: BOTH, oldPanel: 'reports' },
  { id: 'library', name: 'Library', group: null, modes: BOTH, oldPanel: 'library' },
  { id: 'settings', name: 'Settings', group: null, modes: BOTH, oldPanel: 'settings' },
  { id: 'profiles', name: 'Profile studio', group: null, modes: BOTH, oldPanel: 'profiles' },
  { id: 'gridStudy', name: 'Grid study', group: null, modes: BOTH, oldPanel: 'campusStudy' },
  { id: 'gridStudyResult', name: 'Grid study results', group: null, modes: BOTH, oldPanel: 'campusResults' },
  { id: 'decision', name: 'Decision study', group: null, modes: BOTH, oldPanel: 'decision' },
  { id: 'dynamics', name: 'Planning → dynamics', group: null, modes: BOTH, oldPanel: 'gridspine' },
  { id: 'inputs', name: 'All inputs', group: null, modes: BOTH, oldPanel: 'hubDesign' },
]

/** The steps of the list, in order, without the pages outside it. */
export const stepsFor = (mode: Mode): readonly Step[] =>
  STEPS.filter(s => s.group !== null && s.modes.includes(mode))

/**
 * The step in view while today's pages are in the frame: the one opened last if
 * it shows this section, else the first that does. Several steps share a section.
 */
export function stepOfSection(section: FlowSectionId | null, last: string | null): Step | null {
  const shows = STEPS.filter(s => s.group && section && s.oldSections?.includes(section))
  return shows.find(s => s.id === last) ?? shows[0] ?? null
}

/** The step whose content today stands in this panel of its own, such as Issues. */
export const stepOfPanel = (panel: string | null): Step | null =>
  STEPS.find(s => s.group && s.oldPanel === panel) ?? null
