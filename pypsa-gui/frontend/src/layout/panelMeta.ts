import type { FlowSectionId } from '../api/flow'
import type { SlidePanel } from '../store/uiStore'
import { sectionMeta } from './flowSections'

// One name per section (UI-COHESION-1 F9): a panel's eyebrow is the flow section name the panel belongs to
// (`SECTION_META`), the same words as the Guided stepper and the sidebar. Only the panels in
// EYEBROW_EXCEPTIONS carry another word; panelMeta.test.ts fails for any other eyebrow.
const PANEL_FLOW_SECTION: Partial<Record<SlidePanel, FlowSectionId>> = {
  overview: 'project',
  workspace: 'project',
  horizon: 'project',
  snapshots: 'profiles',
  timeseries: 'profiles',
  profiles: 'profiles',
  capacityBounds: 'assets',
  economics: 'commercial',
  library: 'commercial',
  campusElectrical: 'connection',
  scenarios: 'scenarios',
  simparams: 'scenarios',
  campusStudy: 'scenarios',
  issues: 'readiness',
  solveQueue: 'readiness',
  results: 'results',
  campusResults: 'results',
  compare: 'results',
  reports: 'results',
  decision: 'results',
  gridspine: 'results',
}

/** Panels whose eyebrow is not a flow section name, with the word they use ('' = no eyebrow). */
export const EYEBROW_EXCEPTIONS: Partial<Record<SlidePanel, string>> = {
  settings: 'Application',
  hubDesign: '', // the title says it; no eyebrow, and no mode word
  economics: '', // section 7's panel is titled with the section's own name (SCU 03 K1)
}

const TITLES: Record<SlidePanel, string> = {
  overview: 'Project info',
  snapshots: 'Network snapshots',
  scenarios: 'Scenarios',
  compare: 'Compare scenarios',
  timeseries: 'Time series',
  simparams: 'Solver settings',
  horizon: 'Model horizon',
  economics: sectionMeta('commercial').label,
  capacityBounds: 'Capacity bounds',
  issues: 'Issues',
  results: 'Results',
  solveQueue: 'Solve queue',
  gridspine: 'Planning → dynamics',
  reports: 'Reports',
  campusElectrical: 'Grid connection',
  campusStudy: 'Grid study',
  campusResults: 'Grid study results',
  profiles: 'Profile studio',
  decision: 'Decision study',
  workspace: 'Workspace',
  library: 'Commercial library',
  settings: 'Settings',
  hubDesign: 'Hub design',
}

export const PANEL_META: Record<SlidePanel, { eyebrow: string; title: string }> = Object.fromEntries(
  (Object.keys(TITLES) as SlidePanel[]).map(p => {
    const section = PANEL_FLOW_SECTION[p]
    const exception = EYEBROW_EXCEPTIONS[p]
    return [p, { eyebrow: exception ?? (section ? sectionMeta(section).label : ''), title: TITLES[p] }]
  }),
) as Record<SlidePanel, { eyebrow: string; title: string }>
