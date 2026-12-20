import { manualNavigation, navigationEpoch, withAssistantNavigation } from '../utils/navigationEpoch'
import { useUIStore, type CanvasView, type PropertiesEditRequest } from '../store/uiStore'
import { withReturnFrom } from '../layout/flowNavigation'
import toast from 'react-hot-toast'
import { openParameter, pickAssetFor, resolveEntry } from '../catalogue/openParameter'
import { HUB_STEPS, useHubDesignStore, type HubStep } from '../pages/hubDesign/hubDesignStore'
import { ALL_TABS } from '../pages/results/resultTabs'
import { runWhen } from '../pages/results/runWhen'

/**
 * Map chat tool panel_id → SlidePanel / special navigation targets.
 *
 * Not every value here is a `SlidePanel`. 'topology', 'map', 'properties',
 * 'palette', 'bottom', 'import_export', 'project_picker', 'new_project' and
 * 'chat' name surfaces that live outside `activeSlidePanel`; applyUiNavigate
 * dispatches on each of them explicitly before falling through to the
 * setSlidePanel branch. 'chat' in particular now resolves to the assistant
 * dock, not to a slide panel.
 *
 * Shared with the live companion so a spoken walk uses the same function the
 * chat stream calls when the harness tool `ui_open_panel` emits a ui_event.
 */
function _normalizePanelId(raw: string): string {
  const key = raw.trim()
  const aliases: Record<string, string> = {
    Results: 'results', results: 'results',
    SolverSettings: 'simparams', simparams: 'simparams',
    TimeSeriesManager: 'timeseries', LoadProfileManager: 'timeseries', timeseries: 'timeseries',
    VintagePeriodBoundsModal: 'capacityBounds', capacityBounds: 'capacityBounds',
    OverviewPanel: 'overview', overview: 'overview',
    IssuesPanel: 'issues', issues: 'issues',
    Scenarios: 'scenarios', scenarios: 'scenarios',
    Snapshots: 'snapshots', snapshots: 'snapshots',
    Horizon: 'horizon', horizon: 'horizon',
    SolveQueue: 'solveQueue', solveQueue: 'solveQueue',
    Chat: 'chat', chat: 'chat',
    Compare: 'compare', compare: 'compare',
    Topology: 'topology', topology: 'topology',
    MapCanvas: 'map', map: 'map',
    PropertiesPanel: 'properties', properties: 'properties',
    BottomPanel: 'bottom',
    CommandPalette: 'palette', palette: 'palette',
    ImportExport: 'import_export', import_export: 'import_export',
    GenerationStack: 'results',
    ProjectPicker: 'project_picker', project_picker: 'project_picker',
    OpenProject: 'project_picker',
    NewProject: 'new_project', new_project: 'new_project',
    NewProjectWizard: 'new_project',
    // Guided-mode spec §3.6 — the hub-design panel slot.
    HubDesign: 'hubDesign', hubDesign: 'hubDesign', hub_design: 'hubDesign',
    Workspace: 'workspace', workspace: 'workspace',
    Settings: 'settings', settings: 'settings',
    GridSpine: 'gridspine', gridspine: 'gridspine',
    Reports: 'reports', reports: 'reports',
    CampusElectrical: 'campusElectrical', campusElectrical: 'campusElectrical',
    CampusStudy: 'campusStudy', campusStudy: 'campusStudy',
    CampusResults: 'campusResults', campusResults: 'campusResults',
    // The guided investment study (decision study) slide panel.
    DecisionStudy: 'decision', decision: 'decision',
    // Economics in Expert: the inputs that decide what the model charges.
    Economics: 'economics', economics: 'economics',
    // The renewable profile generator (Profile Studio).
    ProfileStudio: 'profiles', profiles: 'profiles',
    // The Commercial library page.
    CommercialLibrary: 'library', library: 'library',
  }
  return aliases[key] ?? key
}

/** The panels whose sections chat can name (backend `_PANEL_SECTIONS`). */
const SECTION_PANELS: ReadonlySet<string> = new Set(['campusElectrical', 'campusStudy', 'campusResults', 'gridspine'])

/** Kind `parameter` with an id the catalogue does not hold (or for another class). */
export const UNKNOWN_PARAMETER_NOTICE = 'That parameter is not in the list. Search for it in the command palette.'
/** Kind `parameter` for a parameter with no field on an asset's Properties (opens in the guide from slice 02b). */
export const NOT_OPENABLE_NOTICE = 'No asset in this project has that parameter to open.'
/** Kind `parameter` while the parameter list could not be loaded. */
export const CATALOGUE_UNAVAILABLE_NOTICE = 'The parameter list could not be loaded. Try again in a moment.'
/** The parameter notices are read out politely, never as alerts. */
export const PARAMETER_NOTICE_OPTIONS = { ariaProps: { role: 'status', 'aria-live': 'polite' } } as const

/** Every `ui_event` kind this file handles; any other kind is read as `navigate`. */
export const NAVIGATE_KINDS = [
  'navigate', 'open_panel', 'select_component', 'open_properties', 'open_asset_detail',
  'open_run_result', 'set_snapshot', 'parameter',
] as const

type NavigationRequest = {
  kind?: string
  /** Kind `parameter` (expert-catalogue §7.1): the catalogue entry to open on asset `name`. */
  entry_id?: string
  panel_id?: string
  results_tab?: string
  bottom_tab?: string
  compare_rail?: boolean
  compare_a?: string
  compare_b?: string
  compare_tab?: string
  component_class?: string
  name?: string
  snapshot_index?: number
  canvas_view?: string
  /** LC-14: open one Guided card with panel hubDesign. */
  guided_step?: string
  /** LC-14: scroll the grid connection, grid study, grid study results or GridSpine panel to one section. */
  panel_section?: string
  snapshot_iso?: string
  period?: number | null
  category?: string
  metrics?: string[]
  mode?: 'chronological' | 'duration' | 'monthly' | string
  chart?: boolean
  run_id?: string
  section?: string
  baseline_run_id?: string
  status?: string
  fingerprint?: string
  evidence_available?: boolean
  loadflow_source?: string | null
  window_from?: number | null
  window_to?: number | null
  /** AA 33: Energy flow / Load shape investment period and Load shape week. */
  results_period?: number | null
  results_week?: number | null
  highlight?: { component?: string; name?: string } | null
  /** LC-17: scenario rows to highlight (project ids), with panel scenarios. */
  highlight_projects?: string[]
}

/** LC-17: open Scenarios with these cases highlighted, with "Back to <origin>". */
export function openScenariosHighlight(ids: string[]): void {
  manualNavigation()
  withReturnFrom(() => {
    const ui = useUIStore.getState()
    ui.setSlidePanel('scenarios')
    ui.setScenariosHighlight(ids)
  })
}

/** A5.5: the polite status line for an assistant's Results navigation, or null
 * for any other navigation. The chat announcer drops a repeat of its last line.
 * A past run is named by when it started (`startedAt`, from the run view's cached
 * read), never by its id; a Load flow window is left out, since the frame carries
 * snapshot positions, not times (RAW-NAMES-1). */
export function navigationAnnouncement(d: NavigationRequest, startedAt?: string | null): string | null {
  const label = d.results_tab ? ALL_TABS.find(t => t.id === d.results_tab)?.label ?? null : null
  if (d.kind === 'open_run_result' && d.run_id) {
    const when = runWhen(startedAt)
    return `Showing ${when ? `the run of ${when}` : 'an earlier run'}${label ? `, ${label}` : ''}`
  }
  if ((d.kind ?? 'navigate') !== 'navigate' && d.kind !== 'open_panel') return null
  return label ? `Showing ${label}` : null
}

/** The Results tabs, besides Load flow, a navigate may name a window for (backend navigation.VIEW_PARAMS). */
const SHARED_WINDOW_TABS = new Set(['dispatch', 'storage', 'curtailment', 'prices', 'lostload'])

export function applyUiNavigate(d: NavigationRequest, expectedEpoch?: number,
  opts?: { fromModelTurn?: boolean }): boolean {
  if (expectedEpoch !== undefined && expectedEpoch !== navigationEpoch()) return false
  if (d.kind === 'set_snapshot' && typeof d.snapshot_index !== 'number') return true
  if (expectedEpoch === undefined) manualNavigation()
  // A model turn is the stream's epoch: each turn starts with a manual navigation.
  withAssistantNavigation(() => apply(d, opts?.fromModelTurn === true ? expectedEpoch ?? null : null))
  return true
}

// The model turn (its epoch) whose open_run_result put the past run on screen.
let pastRunTurn: number | null = null

function apply(d: NavigationRequest, modelTurn: number | null = null) {
  const ui = useUIStore.getState()
  // A highlight lasts until the next navigation.
  ui.setResultsHighlight(null)
  ui.setScenariosHighlight(null)
  // A kind not on the list reads as `navigate` (the fallthrough below).
  const kind = NAVIGATE_KINDS.find(k => k === d.kind) ?? 'navigate'
  const closePanelWithReturn = () => withReturnFrom(() => useUIStore.getState().setSlidePanel(null))
  if (kind === 'select_component' && d.component_class && d.name) {
    if (ui.activeSlidePanel && ui.activeSlidePanel !== 'issues') closePanelWithReturn()
    ui.setSelectedComponent({ type: d.component_class, name: d.name })
    ui.openRightPanel()
    return
  }
  if (kind === 'open_properties' && d.component_class && d.name) {
    if (ui.activeSlidePanel && ui.activeSlidePanel !== 'issues') closePanelWithReturn()
    ui.setSelectedComponent({ type: d.component_class, name: d.name })
    ui.openRightPanel()
    ui.requestPropertiesEdit({ type: d.component_class as PropertiesEditRequest['type'], name: d.name })
    return
  }
  if (kind === 'parameter') {
    // The entry may need the catalogue fetched first; a later navigation wins over it.
    if (!d.entry_id) return
    const name = d.name
    const epoch = navigationEpoch()
    void resolveEntry(d.entry_id).then(entry => {
      if (navigationEpoch() !== epoch) return
      if (!entry || (d.component_class && d.component_class !== entry.scope)) {
        toast(UNKNOWN_PARAMETER_NOTICE, PARAMETER_NOTICE_OPTIONS)
        return
      }
      if (!name) { withAssistantNavigation(() => pickAssetFor(entry)); return }
      if (!withAssistantNavigation(() => openParameter({ entry, asset: name }))) toast(NOT_OPENABLE_NOTICE, PARAMETER_NOTICE_OPTIONS)
    }, () => { if (navigationEpoch() === epoch) toast(CATALOGUE_UNAVAILABLE_NOTICE, PARAMETER_NOTICE_OPTIONS) })
    return
  }
  if (kind === 'open_asset_detail' && d.component_class && d.name) {
    ui.requestAssetDetail({
      componentClass: d.component_class,
      name: d.name,
      category: d.category,
      metrics: d.metrics,
      mode: d.mode as 'chronological' | 'duration' | 'monthly' | undefined,
      chart: d.chart,
    })
    return
  }
  if (kind === 'open_run_result' && d.run_id) {
    pastRunTurn = modelTurn
    ui.requestRunResult({
      runId: d.run_id,
      status: d.status,
      resultsTab: d.results_tab,
      section: d.section,
      baselineRunId: d.baseline_run_id,
      mode: typeof d.mode === 'string' ? d.mode : undefined,
      fingerprint: d.fingerprint,
      evidenceAvailable: d.evidence_available,
    })
    return
  }
  if (kind === 'set_snapshot') {
    if (typeof d.snapshot_index !== 'number') return
    if (ui.activeSlidePanel) closePanelWithReturn()
    ui.setResultsSnapshotIdx(d.snapshot_index)
    ui.setResultsOverlay(true)
    return
  }
  // kind === 'navigate' | legacy 'open_panel'
  const panel = d.panel_id ? _normalizePanelId(d.panel_id) : null
  // LC-T10: a model turn's Results navigation shows the current results (a past
  // run opens only through open_run_result), so it ends a past run's view rather
  // than leave it under a newer answer. The turn that opened the past run keeps
  // it, so the view matches that answer's run; so do the live walk's own steps.
  if (modelTurn !== null && modelTurn !== pastRunTurn && panel === 'results' && ui.discussedRun) {
    ui.clearDiscussedRun()
  }
  if (panel === 'topology' || panel === 'map') {
    if (ui.activeSlidePanel) closePanelWithReturn()
    const view = d.canvas_view && ['blank', 'satellite', 'hybrid', 'site'].includes(d.canvas_view)
      ? d.canvas_view as CanvasView : panel === 'topology' ? 'blank' : 'satellite'
    ui.setCanvasView(view)
  } else if (panel === 'properties') {
    ui.openRightPanel()
  } else if (panel === 'palette') {
    ui.setPaletteMode('all')
  } else if (panel === 'import_export') {
    ui.requestIoModal('import')
  } else if (panel === 'project_picker') {
    window.dispatchEvent(new CustomEvent('chat:open-project-picker'))
  } else if (panel === 'new_project') {
    window.dispatchEvent(new CustomEvent('chat:open-new-project-wizard'))
  } else if (panel === 'bottom') {
    // Expand bottom panel on a default tab if none specified below.
    if (!d.bottom_tab) ui.requestBottomTab('Buses')
  } else if (panel === 'compare') {
    // LC-18 (UX): Compare opened from chat keeps "Back to <origin>".
    withReturnFrom(() => {
      useUIStore.getState().setSlidePanel('results')
      useUIStore.getState().setCompareRailOpen(true)
    })
  } else if (panel === 'chat') {
    // 'chat' is no longer a SlidePanel member — it resolves to the dock. The
    // agent can still be asked to open the assistant, and doing so no longer
    // evicts whatever view is currently on screen.
    ui.setAssistantDockOpen(true)
  } else if (
    panel === 'results' || panel === 'simparams' || panel === 'timeseries'
    || panel === 'capacityBounds' || panel === 'overview' || panel === 'issues'
    || panel === 'scenarios' || panel === 'snapshots' || panel === 'horizon'
    || panel === 'solveQueue' || panel === 'hubDesign'
    || panel === 'workspace' || panel === 'settings' || panel === 'gridspine'
    || panel === 'reports' || panel === 'campusElectrical' || panel === 'campusStudy' || panel === 'campusResults' || panel === 'decision'
    || panel === 'economics' || panel === 'profiles'
  ) {
    // LC-17 (UX): Scenarios opened from chat keeps "Back to <origin>".
    if (panel === 'scenarios') withReturnFrom(() => useUIStore.getState().setSlidePanel('scenarios'))
    else if (panel === 'hubDesign' && HUB_STEPS.includes(d.guided_step as HubStep)) {
      const step = d.guided_step as HubStep
      const showing = ui.activeSlidePanel === 'hubDesign' && useHubDesignStore.getState().step === step
      // The card already showing: nothing to jump from, so no "Back to" pointing at itself.
      if (!showing) {
        withReturnFrom(() => {
          useUIStore.getState().setSlidePanel('hubDesign')
          useHubDesignStore.getState().setStep(step, { user: true })
        })
      }
    }
    else if (SECTION_PANELS.has(panel) && typeof d.panel_section === 'string') {
      const target = panel as NonNullable<typeof ui.activeSlidePanel>
      // Already on this panel: scroll in place, with no "Back to" pointing at the view it would return from.
      if (ui.activeSlidePanel === target) useUIStore.getState().requestPanelSection(target, d.panel_section)
      else {
        withReturnFrom(() => {
          useUIStore.getState().setSlidePanel(target)
          useUIStore.getState().requestPanelSection(target, d.panel_section as string)
        })
      }
    }
    else ui.setSlidePanel(panel as NonNullable<typeof ui.activeSlidePanel>)
  }

  if (d.results_tab) ui.requestResultsTab(d.results_tab)
  // Live-voice 07: Load flow opens on the source and window the assistant read,
  // with the named branch highlighted; the ACK checks all three are shown.
  if (d.results_tab === 'loadflow') {
    if (d.loadflow_source === 'lopf' || d.loadflow_source === 'ac_pf') ui.setResultSource(d.loadflow_source)
    if (typeof d.window_from === 'number' && typeof d.window_to === 'number') {
      ui.requestResultsWindow({ fromIndex: d.window_from, toIndex: d.window_to })
    }
    if (d.highlight?.component && d.highlight.name) {
      ui.setResultsHighlight({ component: d.highlight.component, name: d.highlight.name })
    }
  } else if (d.results_tab === 'flows' || d.results_tab === 'loadshape') {
    // AA 33: these tabs hold their own period, window and week; the tab opens on
    // the ones the ACK was bound to. With no params, Energy flow is left as it
    // is (as on master); Load shape opens on week 0, which its ACK binds.
    const hasWindow = typeof d.window_from === 'number' && typeof d.window_to === 'number'
    if (d.results_tab === 'loadshape' || hasWindow || typeof d.results_period === 'number' || typeof d.results_week === 'number') {
      ui.requestResultsView({
        tab: d.results_tab,
        period: typeof d.results_period === 'number' ? d.results_period : null,
        window: hasWindow ? [d.window_from as number, d.window_to as number] : null,
        week: typeof d.results_week === 'number' ? d.results_week : 0,
      })
    }
  } else if (d.results_tab && SHARED_WINDOW_TABS.has(d.results_tab)) {
    // AA 33: these tabs read the shared Results window (Dispatch also the
    // LP / AC power flow source), so they open on the view the ACK was bound to.
    if (d.results_tab === 'dispatch' && (d.loadflow_source === 'lopf' || d.loadflow_source === 'ac_pf')) {
      ui.setResultSource(d.loadflow_source)
    }
    if (typeof d.window_from === 'number' && typeof d.window_to === 'number') {
      ui.requestResultsWindow({ fromIndex: d.window_from, toIndex: d.window_to })
    }
  }
  if (panel === 'scenarios' && Array.isArray(d.highlight_projects) && d.highlight_projects.length) {
    ui.setScenariosHighlight(d.highlight_projects.filter((id): id is string => typeof id === 'string'))
  }
  if (d.bottom_tab) ui.requestBottomTab(d.bottom_tab)
  if (typeof d.compare_rail === 'boolean') ui.setCompareRailOpen(d.compare_rail)
  if (d.compare_a || d.compare_b || d.compare_tab) {
    ui.requestCompareNav({
      a: d.compare_a,
      b: d.compare_b,
      tab: d.compare_tab,
    })
  }
}
