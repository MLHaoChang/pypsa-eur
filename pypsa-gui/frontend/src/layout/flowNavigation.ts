import type { FlowTarget, FlowSectionId, SitePart } from '../api/flow'
import { DC_LAYOUT_ANCHOR } from '../pages/hubDesign/dcLayout'
import { useUIStore, type CanvasView, type EconomicsTab, type PropertiesEditRequest, type SitePartSelection, type SlidePanel } from '../store/uiStore'
import { useDesignGoalStore } from '../store/designGoalStore'
import { onManualNavigation } from '../utils/navigationEpoch'
import { fieldWords } from '../utils/flowItems'
import { RECIPE_FIELD } from '../pages/hubDesign/holdWords'
import { SCENARIO_BUNDLE_FIELD } from '../pages/scenarioBundle/bundleField'
import { PANEL_SECTION, SECTION_OPEN, sectionMeta } from './flowSections'
import { focusWhenShown } from '../catalogue/openParameter'
import { useScorecardOpen } from '../components/gridReadiness/GridReadinessScorecard'

// Showing a section or one flow item's field: the Guided cards, the Run's
// reason, and Issues all go through here. Each jump remembers the view it left
// (`flowReturn`), so one "Back to <origin>" button brings the user back
// (design §2.2); the callers add nothing.

/** The view a fix link left, enough to put it back. */
export interface FlowReturn {
  label: string
  mode: 'guided' | 'expert'
  section: FlowSectionId | null
  panel: SlidePanel | null
  /** Guided: the drawer that was open (replaced by the jump), or null. */
  drawer: FlowTarget | null
  selected: { type: string; name: string } | null
  scroll: { path: string; top: number } | null
  /** SC-00 N frozen extension: 'site' when the jump left Site 3D, else null. */
  mapMode: CanvasView | null
  /** The sites.json Site id shown in Site 3D. */
  siteId: string | null
  part: SitePart | null
  /** A stable id (building id or target key), never a display name. */
  partSelection: SitePartSelection | null
  /** A jump from inside Results: the tab (and block) Back shows again. */
  resultsBack?: { tab: string; section?: string }
  /** A jump from a section 7 (Economics) tab: the tab Back shows again (SCU04 K7a). */
  economicsBack?: EconomicsTab
  /** Solver settings' reliability goal, which a jump to the goal of the integrated design leaves for another tab. */
  goalBack?: boolean
}

/** The return label for a jump that leaves Site 3D (SC-00 N, SITE3D-NAME-1). */
export const SITE3D_RETURN_LABEL = 'Site 3D'

const cssPath = (el: Element): string => {
  const parts: string[] = []
  for (let n: Element | null = el; n && n !== document.body; n = n.parentElement) {
    const i = n.parentElement ? Array.prototype.indexOf.call(n.parentElement.children, n) + 1 : 1
    parts.unshift(`:nth-child(${i})`)
  }
  return 'body > ' + parts.join(' > ')
}

/** The scroll offset of the container holding the link the user clicked. */
function captureScroll(): FlowReturn['scroll'] {
  for (let n: Element | null = document.activeElement; n && n !== document.body; n = n.parentElement) {
    if (n.scrollTop > 0 && n.scrollHeight > n.clientHeight) return { path: cssPath(n), top: n.scrollTop }
  }
  return null
}

function restoreScroll(scroll: FlowReturn['scroll'], tries = 12): void {
  if (!scroll || typeof requestAnimationFrame === 'undefined') return
  requestAnimationFrame(() => {
    const el = document.querySelector(scroll.path)
    if (el && el.scrollHeight - el.clientHeight >= scroll.top) { el.scrollTop = scroll.top; return }
    if (tries > 0) restoreScroll(scroll, tries - 1)
  })
}

const sameTarget = (a: FlowTarget | null, b: FlowTarget): boolean =>
  !!a && a.section === b.section && a.panel === b.panel && a.component === b.component
    && a.entity === b.entity && a.field === b.field

/** The view the user is on now, or null when the jump stays in it. */
function currentOrigin(target: FlowTarget | null, fromSite3D = false): FlowReturn | null {
  const ui = useUIStore.getState()
  if (fromSite3D) {
    return {
      label: SITE3D_RETURN_LABEL, mode: ui.uiMode, section: ui.activeSection, panel: ui.activeSlidePanel,
      drawer: ui.fieldDrawer, selected: null, scroll: null,
      mapMode: 'site', siteId: ui.activeSiteId, part: ui.sitePart, partSelection: ui.sitePartSelection,
    }
  }
  const guided = ui.uiMode === 'guided'
  if (target && guided && sameTarget(ui.fieldDrawer, target)) return null
  if (target && !guided && target.panel && ui.activeSlidePanel === target.panel) return null
  const panel = ui.activeSlidePanel
  const section = guided
    ? (ui.fieldDrawer ? ui.fieldDrawer.section : ui.activeSection)
    : ((panel && PANEL_SECTION[panel]) || ui.activeSection)
  const where = guided && ui.fieldDrawer
    ? fieldWords(ui.fieldDrawer) ?? sectionMeta(ui.fieldDrawer.section).label
    : section ? sectionMeta(section).label : null
  return {
    label: where ?? (guided ? 'the cards' : 'the canvas'),
    mode: ui.uiMode, section: ui.activeSection, panel, drawer: ui.fieldDrawer,
    selected: ui.selectedComponent ? { type: ui.selectedComponent.type, name: ui.selectedComponent.name } : null,
    scroll: guided && !ui.fieldDrawer ? null : captureScroll(),
    mapMode: null, siteId: null, part: null, partSelection: null,
  }
}

/** Run a jump and remember where it started. The store's own navigation hooks
 *  clear a pending return, so it is set after the jump. */
function withReturn(target: FlowTarget | null, jump: () => void, fromSite3D = false, label?: string): void {
  const origin = currentOrigin(target, fromSite3D)
  if (origin && label) origin.label = label
  jump()
  if (origin) useUIStore.setState({ flowReturn: origin })
}

/** Run a programmatic jump (the assistant's) and remember the view it left;
 *  `label` names it on the Back pill when the section's name would not
 *  (an Improve card: "Back to Improve"). */
export function withReturnFrom(jump: () => void, label?: string): void { withReturn(null, jump, false, label) }

/** `withReturnFrom` from a section 7 tab: Back shows that tab again, not the panel's first. */
export function withReturnFromEconomics(jump: () => void, label: string, tab: EconomicsTab): void {
  withReturn(null, jump, false, label)
  const o = useUIStore.getState().flowReturn
  if (o) useUIStore.setState({ flowReturn: { ...o, economicsBack: tab } })
}

/** A jump that leaves Site 3D: "Back to Site 3D" lands on the same Site, part and selection. */
export function withReturnFromSite3D(jump: () => void): void { withReturn(null, jump, true) }

/** "Back to <origin>": put the view a fix link left back, with its scroll. */
export function returnToOrigin(): void {
  const o = useUIStore.getState().flowReturn
  if (!o) return
  const ui = useUIStore.getState()
  // Back from Expert to Guided abandons an Add form the jump opened (Guided's "Add a process unit
  // in Expert"); left set, it would take over the next Guided drawer.
  if (ui.uiMode === 'expert' && o.mode === 'guided') ui.setCreationItem(null)
  ui.setUiMode(o.mode)
  ui.setActiveSection(o.section)
  if (o.mode === 'guided') {
    // Site 3D with no panel open goes back to the bare canvas, not the hub.
    ui.setSlidePanel(o.mapMode === 'site' ? o.panel : (o.panel ?? 'hubDesign'))
    if (o.selected) ui.setSelectedComponent(o.selected as never)
    ui.setFieldDrawer(o.drawer)
  } else {
    ui.setSlidePanel(o.panel)
    if (!o.panel && o.selected) ui.setSelectedComponent(o.selected as never)
    ui.setFieldDrawer(null)
  }
  if (o.mapMode) {
    ui.setCanvasView(o.mapMode)
    if (o.siteId) ui.setActiveSiteId(o.siteId)
    if (o.part) ui.setSitePart(o.part)
    ui.setSitePartSelection(o.partSelection)
  }
  if (o.panel === 'results' && o.resultsBack) ui.requestResultsTab(o.resultsBack.tab, o.resultsBack.section)
  if (o.panel === 'economics' && o.economicsBack) ui.requestEconomicsTab(o.economicsBack)
  if (o.panel === 'simparams' && o.goalBack) ui.requestSolverBlock('reliability')
  useUIStore.setState({ flowReturn: null })
  restoreScroll(o.scroll)
}

// Any other navigation makes the pending return stale.
onManualNavigation(() => {
  if (useUIStore.getState().flowReturn) useUIStore.setState({ flowReturn: null })
})

/** Show a section in Expert: set it active, switch the mode, open its first
 *  panel. The switch keeps the section (workspace-reconciliation §7). */
export function openSectionInExpert(id: FlowSectionId): void {
  const ui = useUIStore.getState()
  ui.setActiveSection(id)
  ui.setUiMode('expert')
  const open = SECTION_OPEN[id]
  if (open.panel) ui.setSlidePanel(open.panel)
  else if (open.table) { ui.setSlidePanel(null); ui.requestBottomTab(open.table) }
}

/** Show a section's card in Guided: set it active and open the Guided hub, so
 *  the card is on screen (a closed panel would leave only the canvas). */
export function openSectionInGuided(id: FlowSectionId): void {
  const ui = useUIStore.getState()
  ui.setActiveSection(id)
  ui.setSlidePanel('hubDesign')
}

/** Time Series on one component (W3c's "Next: give it a time series ›"):
 *  its tab, the field's slot when given (p_set, p_max_pu, p_min_pu,
 *  marginal_cost), and that field's own editor when `openEditor` is set.
 *  Renewables and demand response have no editor; they open on their row. */
export function openTimeSeriesFor(
  type: 'Load' | 'Generator' | 'Link', name: string,
  opts: { field?: string; openEditor?: boolean } = {},
): void {
  const ui = useUIStore.getState()
  if (ui.uiMode === 'guided') {
    // In place over the card: the Time Series panel in the field drawer,
    // which reads the focus when it mounts.
    openFlowTargetInPlace({ section: 'profiles', panel: 'timeseries', component: null,
      entity: null, field: opts.field ?? null })
    useUIStore.setState({ timeSeriesFocus: { type, name, ...opts } })
    return
  }
  withReturn(null, () => { openSectionInExpert('profiles'); ui.focusTimeSeries(type, name, opts) })
}

/** The study chain's input stages and where each is read or set (DC 36): one entry per stage. The
 *  inputs are the project's own section; the time base is a solver setting. Any other stage has none. */
export const STAGE_INPUT_HOME: Record<string, { section: FlowSectionId, panel?: string, label: string }> = {
  inputs: { section: 'project', label: 'Project inputs' },
  time_base: { section: 'scenarios', panel: 'simparams', label: 'Time base' },
}

/** Open a chain stage's inputs: in place in Guided (never flips the mode), in the section in Expert. */
export function openStageInputs(stage: string, backLabel?: string): void {
  const home = STAGE_INPUT_HOME[stage]
  if (!home) return
  const ui = useUIStore.getState()
  if (ui.uiMode === 'guided') {
    if (home.panel) {
      openFlowTargetInPlace({ section: home.section, panel: home.panel, component: null, entity: null, field: null })
    } else openSectionInGuided(home.section)
    return
  }
  withReturn(null, () => openSectionInExpert(home.section), false, backLabel)
}

/** Power quality at the connection (DC 46): a block of the Load step. Guided shows it under the loads
 *  card; Expert opens the Campus electrical panel, where its section sits, with the Back pill. */
export const POWER_QUALITY_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: null,
}
export function openPowerQuality(backLabel?: string): void {
  if (useUIStore.getState().uiMode === 'expert') openFlowTarget(POWER_QUALITY_TARGET, backLabel)
  else openSectionInGuided('loads')
}

/** Show the Economic assumptions block of Solver Settings (default lifetime,
 *  CO₂ price): the section's panel, on the Dispatch tab, scrolled to the block; in place in
 *  Guided (never flips the mode). */
export function openEconomicAssumptions(): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock('economic')
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'scenarios', panel: 'simparams', component: null,
      entity: null, field: null })
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** "Three futures" (DC chain 31) from the Improve card: the manager in place
 *  in Guided, compact, never flipping the mode; Back names the card. In Expert
 *  its one place is the Scenarios tree's bundle node. */
export function openThreeFutures(): void {
  if (useUIStore.getState().uiMode === 'guided') {
    const target: FlowTarget = { section: 'scenarios', panel: 'scenarios', component: null,
      entity: 'Three futures', field: SCENARIO_BUNDLE_FIELD, entityLabel: 'Three futures' }
    withReturn(target, () => openFlowTargetInPlaceNow(target), false, 'Improve')
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** Show Solver settings' Solve strategy block (rolling horizon, its window and
 *  overlap), scrolled to it: in place in Guided, the section's panel in Expert
 *  (never flips the mode). Back returns to the view it left, named `from`. */
export function openSolveStrategy(from?: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestSolverBlock('strategy')
    if (ui.uiMode === 'guided') {
      openFlowTargetInPlaceNow({ section: 'scenarios', panel: 'simparams', component: null,
        entity: null, field: null })
    } else openSectionInExpert('scenarios')
  }, false, from)
}

/** Show the reliability goal's editor (W3b-R): Guided's Goal card (section 8),
 *  or Expert's Solver settings › Network, scrolled to the Reliability block.
 *  Never flips the mode; Back returns to the view it left. */
export function openReliabilityGoal(): void {
  withReturn(null, () => openGoalNow())
}

/** As `openReliabilityGoal`, with the Back pill naming the view it left
 *  (DC COH 03: "Back to Cost, reliability and CO₂ front"). */
export function openReliabilityGoalFrom(backLabel: string): void {
  withReturn(null, () => openGoalNow(), false, backLabel)
}

/** The goal of the integrated design (section 8), at one of its targets where `row` names one. */
export function openDesignGoal(row = '', backLabel?: string): void {
  const { uiMode, activeSection, activeSlidePanel, fieldDrawer } = useUIStore.getState()
  const guided = uiMode === 'guided'
  useDesignGoalStore.getState().ask(row)
  // Both goal cards stand under each other in Guided's section 8: a move inside it needs no Back.
  if (guided && activeSection === 'scenarios' && activeSlidePanel === 'hubDesign' && !fieldDrawer) return
  withReturn(null, () => {
    if (guided) return openSectionInGuided('scenarios')
    useUIStore.getState().requestSolverBlock('design_goal')
    openSectionInExpert('scenarios')
  }, false, backLabel)
  const o = useUIStore.getState().flowReturn
  if (o && !guided && activeSlidePanel === 'simparams') useUIStore.setState({ flowReturn: { ...o, goalBack: true } })
}

/** The project's CO₂ limit, in the goal that holds it. */
export function openCo2Limit(): void { withReturn(null, () => openGoalNow('co2')) }

/** The share of energy that may go unserved: only the reliability goal has it. */
export function openEnsTarget(): void { withReturn(null, () => openGoalNow('reliability')) }

function openGoalNow(block: 'goal' | 'co2' | 'reliability' = 'goal'): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock(block)
  if (ui.uiMode === 'guided') openSectionInGuided('scenarios')
  else openSectionInExpert('scenarios')
}

/** Show the "Cover the loss of a unit" inputs (DC chain 22): Expert's Solver
 *  settings › Network › Reliability, scrolled to that sub-block. Expert only:
 *  Guided has no home for it (UX 41), so its callers offer no link there.
 *  Back returns to the view it left. */
export function openScucSettings(): void {
  withReturn(null, () => {
    useUIStore.getState().requestSolverBlock('scuc')
    openSectionInExpert('scenarios')
  })
}

/** Show the study basis table (DC chain 40b): Expert's Solver settings ›
 *  Network, scrolled to the Study basis block. Guided's Goal card lists only
 *  the plain-word summary, so this opens Expert; Back returns to the card,
 *  named by `backLabel` (UX rule #1757: the origin card's own title). */
export function openStudyBasis(backLabel?: string): void {
  withReturn(null, () => {
    useUIStore.getState().requestSolverBlock('basis')
    openSectionInExpert('scenarios')
  }, false, backLabel)
}

/** Grid study › Island in Expert, scrolled to the Island block (where island cuts are applied and
 *  taken back, too); Back names the card it left (UX rule #1757). Guided's island fix links use it
 *  (DC COH 11), since Guided's Island requirements card neither creates, fixes nor cuts. */
export function openIslandInExpertFrom(backLabel: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestPanelSection('campusStudy', 'island')
    ui.setActiveSection('scenarios')
    ui.setUiMode('expert')
    ui.setSlidePanel('campusStudy')
  }, false, backLabel)
}

/** Show the carbon-free energy target field (DC chain 24): Guided's Goal
 *  card, or Expert's Solver settings › the reliability goal editor, scrolled
 *  to the field. Never flips the mode; Back returns to the view it left. */
export function openCfeTarget(): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestSolverBlock('cfe')
    if (ui.uiMode === 'guided') openSectionInGuided('scenarios')
    else openSectionInExpert('scenarios')
  })
}

/** Show the Value of Lost Load field: Guided's Goal card (section 8, where the
 *  field shows while VOLL is missing), or Expert's Solver settings › Network,
 *  scrolled to the VOLL block. Never flips the mode; Back returns to the view
 *  it left, named `from`. */
export function openVollField(from?: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestSolverBlock('voll')
    if (ui.uiMode === 'guided') openSectionInGuided('scenarios')
    else openSectionInExpert('scenarios')
  }, false, from)
}

/** A jump out of the investment case: Back shows the case again, not the first Results tab. */
function withReturnToInvestmentCase(jump: () => void): void {
  withReturn(null, jump, false, 'Investment case')
  const o = useUIStore.getState().flowReturn
  if (o) useUIStore.setState({ flowReturn: { ...o, resultsBack: { tab: 'investment', section: 'case' } } })
}

/** The finance inputs (section 7) from the investment case, without a mode flip. */
export function openFinanceInputs(): void {
  const guided = useUIStore.getState().uiMode === 'guided'
  withReturnToInvestmentCase(() => (guided ? openSectionInGuided : openSectionInExpert)('commercial'))
}

/** The Rates form's inflation field (`data-field`). */
export const INFLATION_FIELD = 'inflation_rate'

/** Show the inflation rate the sizing uses: section 7's Finance block, at the field. Never flips the
 *  mode. */
export function openInflationRate(): void {
  withReturnToInvestmentCase(() => {
    if (useUIStore.getState().uiMode === 'guided') openSectionInGuided('commercial')
    else {
      openSectionInExpert('commercial')
      useUIStore.getState().requestEconomicsTab('finance')
    }
    focusWhenShown(INFLATION_FIELD)
  })
}

/** Show the site type select (W3b-R): Guided's Site card (section 3), or the
 *  top of Expert's Connection & grid panel. Never flips the mode; Back
 *  returns to the view it left. */
export function openSiteType(): void {
  withReturn(null, () => {
    if (useUIStore.getState().uiMode === 'guided') openSectionInGuided('connection')
    else openSectionInExpert('connection')
  })
}

/** Show the Profile Studio (Expert's renewable-profile generator); Back returns to the view it left. */
export function openProfileStudio(): void {
  withReturn(null, () => useUIStore.getState().setSlidePanel('profiles'))
}

/** Show Solver settings › Network › Off-grid constraints (homer-parity 05): the
 *  section's panel in Expert, in place in Guided (never flips the mode). */
export function openOffGridConstraints(): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock('offgrid')
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'scenarios', panel: 'simparams', component: null,
      entity: null, field: null })
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** Show Solver settings › Dispatch › Operating reserve (control-strategy 03): the
 *  section's panel in Expert, in place in Guided (never flips the mode). */
export function openOperatingReserve(): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock('reserve')
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'scenarios', panel: 'simparams', component: null,
      entity: null, field: null })
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** Show the Island limits setting (Solver settings › Off-grid constraints), scrolled to and focused: the
 *  section's panel in Expert, in place in Guided (never flips the mode). Back returns to where it was clicked. */
export function openIslandLimits(): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock('island')
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'scenarios', panel: 'simparams', component: null,
      entity: null, field: null })
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** Show the backup inputs, their one editing home: section 5, Assets & sizing, in either mode, scrolled
 *  to the block. Back returns to where it was clicked; `origin` names it on the Back pill. */
export function openBackupInputs(origin: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    const guided = ui.uiMode === 'guided'
    ui.requestPanelSection(guided ? 'hubDesign' : 'capacityBounds', 'island-backup')
    if (guided) ui.setActiveSection('assets')
    else openSectionInExpert('assets')
  }, false, origin)
}

/** Show the cooling plant, its one editing home (DC 13): section 5, Assets & sizing, in Guided at the
 *  block, in Expert at its campus-electrical section. Back returns to where it was clicked. */
export function openCoolingPlant(origin: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    const guided = ui.uiMode === 'guided'
    ui.requestPanelSection(guided ? 'hubDesign' : 'campusElectrical', 'dc-cooling-plant')
    ui.setActiveSection('assets')
    if (!guided) ui.setSlidePanel('campusElectrical')
  }, false, origin)
}

/** Show the cooling plant's Expert section from Guided's block (UX 43 point 1). */
export function openCoolingPlantInExpert(): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestPanelSection('campusElectrical', 'dc-cooling-plant')
    ui.setActiveSection('assets')
    ui.setUiMode('expert')
    ui.setSlidePanel('campusElectrical')
  })
}

/** DC 14 S4: the campus layout's one editing home, the IT load's "Data-centre set-up" in Expert,
 *  from the Guided summary in section 4; "Back to <origin>" returns (UX (49) S4 Q1). */
export function openDcLayoutInExpert(origin: string): void {
  withReturn(null, () => {
    openFlowTargetNow({ section: 'loads', panel: null, component: 'Load', entity: 'it_load', field: null })
    scrollToAnchor(DC_LAYOUT_ANCHOR)
  }, false, origin)
}

/** Scroll to a `data-anchor` once its panel has mounted (a few frames at most), as the
 *  assumptions list does for the DC set-up block: the Properties panel takes no section request. */
function scrollToAnchor(anchor: string, tries = 20): void {
  const el = document.querySelector(`[data-anchor="${anchor}"]`)
  if (el) { el.scrollIntoView({ block: 'start' }); return }
  if (tries > 0) requestAnimationFrame(() => scrollToAnchor(anchor, tries - 1))
}

/** Show the N-1 security branch selector (Solver settings › Network): the
 *  section's panel in Expert, in place in Guided (never flips the mode). */
export function openN1BranchSelector(): void {
  const ui = useUIStore.getState()
  ui.requestSolverBlock('sclopf')
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'scenarios', panel: 'simparams', component: null,
      entity: null, field: null })
    return
  }
  withReturn(null, () => openSectionInExpert('scenarios'))
}

/** Show one Results tab from where the user is (the Control tabs' links): the Results panel on
 *  that tab, Back returning to the view it left. Never flips the mode. `section` asks the tab
 *  to scroll to one of its blocks once it is on screen (request-then-scroll); `from` names
 *  the origin on the Back pill when the section label would name another place; `back` names
 *  the Results tab (and block) the link sits in, when it sits in one. */
export function showResultsTab(tab: string, opts: { section?: string; from?: string; back?: { tab: string; section?: string } } = {}): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.setSlidePanel('results')
    ui.requestResultsTab(tab, opts.section)
  }, false, opts.from)
  // `back`: the jump starts in another Results tab, which Back shows again.
  const o = useUIStore.getState().flowReturn
  if (opts.back && o) useUIStore.setState({ flowReturn: { ...o, resultsBack: opts.back } })
}

/** The `resultsSectionRequest` that unfolds the common-cause groups and scrolls to them. */
export const COMMON_CAUSE_SECTION = 'common_cause'

/** The common-cause groups, which only Expert edits: Results' FMEA tab at that box, Back to where the user was. */
export function openCommonCauseGroups(): void {
  withReturnFrom(() => {
    const ui = useUIStore.getState()
    ui.setUiMode('expert')
    ui.setSlidePanel('results')
    ui.requestResultsTab('fmea', COMMON_CAUSE_SECTION)
  })
}

/** Show the Grid readiness scorecard ("Readiness › Grid readiness ›"): Issues
 *  scrolled to its group in Expert; in Guided the Site card, in place, with the
 *  scorecard expanded (never flips the mode). Back returns to the view it left. */
export function showGridReadiness(): void { showGridReadinessFrom() }

/** `showGridReadiness` from a card whose title the Back pill names (`from`), e.g. load
 *  smoothing's "Set the connection ramp limit in Connection ›" (DC 40c, UX 2). */
export function showGridReadinessFrom(from?: string): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    if (ui.uiMode === 'guided') {
      useScorecardOpen.setState(s => ({ open: { ...s.open, 'guided:card': true } }))
      ui.requestGridReadiness()
      openSectionInGuided('connection')
      return
    }
    ui.requestGridReadiness()
    ui.setActiveSection('readiness')
    ui.setSlidePanel('issues')
  }, false, from)
}

/** The fault level's one editor: the Connection limits line in Connection & grid.
 *  Expert opens the section's panel; Guided the field drawer over the card. */
export const FAULT_LEVEL_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: 'eh_sk_mva',
}
export function openFaultLevelEditor(): void {
  if (useUIStore.getState().uiMode === 'expert') openFlowTarget(FAULT_LEVEL_TARGET)
  else openFlowTargetInPlace(FAULT_LEVEL_TARGET)
}

/** The connection limit (template-e2e 02): the import link's capacity, edited on the Connection limits
 *  line like the fault level. Expert opens the section's panel; Guided the field drawer over the card. */
export const CONNECTION_LIMIT_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: 'connection_limit',
}
export function openConnectionLimitEditor(): void {
  if (useUIStore.getState().uiMode === 'expert') openFlowTarget(CONNECTION_LIMIT_TARGET)
  else openFlowTargetInPlace(CONNECTION_LIMIT_TARGET)
}

/** The project's grid code (DC-COH-D3): set in Grid connection, the section's Expert panel. The study
 *  basis's rows the code sets link here; Back says "Back to Study basis". */
export const GRID_CODE_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: 'grid_code',
}
export function openGridCodeFromBasis(): void {
  withReturn(GRID_CODE_TARGET, () => openFlowTargetNow(GRID_CODE_TARGET), false, 'Study basis')
}

/** The background harmonics at the PCC (grid-compliance 29): the measurement's one editor, a line under
 *  Connection limits. Expert opens the section's panel; Guided the field drawer over the Site card. */
export const BACKGROUND_HARMONICS_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: 'background_harmonics',
}
export function openBackgroundHarmonicsEditor(): void {
  if (useUIStore.getState().uiMode === 'expert') openFlowTarget(BACKGROUND_HARMONICS_TARGET)
  else openFlowTargetInPlace(BACKGROUND_HARMONICS_TARGET)
}

/** The TSO contingency list (grid-compliance 37): a line under Connection limits. Expert opens the
 *  section's panel; Guided the field drawer over the Site card. */
export const CONTINGENCY_LIST_TARGET: FlowTarget = {
  section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: 'contingency_list',
}
export function openContingencyListEditor(): void {
  if (useUIStore.getState().uiMode === 'expert') openFlowTarget(CONTINGENCY_LIST_TARGET)
  else openFlowTargetInPlace(CONTINGENCY_LIST_TARGET)
}

/** The site coordinate field (D01; UI contract rule 4): Guided, a drawer over
 *  the Project & site card; Expert, the horizon panel. */
export const SITE_ANCHOR_TARGET: FlowTarget = {
  section: 'project', panel: 'horizon', component: null, entity: null, field: 'site_anchor',
}

/** Open the coordinate field by request-then-scroll; `fromSite3D` makes Back read "Back to Site 3D". */
export function openSiteAnchor(opts: { fromSite3D?: boolean } = {}): void {
  const jump = () => {
    const ui = useUIStore.getState()
    ui.requestSiteAnchor()
    if (ui.uiMode === 'guided') openFlowTargetInPlaceNow(SITE_ANCHOR_TARGET)
    else openFlowTargetNow(SITE_ANCHOR_TARGET)
  }
  withReturn(SITE_ANCHOR_TARGET, jump, !!opts.fromSite3D)
}

/** The PoC X/R field (AS-18): Project info → Settings. Expert, the Project info panel; Guided, a drawer
 *  over the card (the field itself, never the full-screen panel). */
export const POC_XR_TARGET: FlowTarget = {
  section: 'project', panel: 'overview', component: null, entity: null, field: 'poc_xr',
}

/** "Set PoC X/R ›": request-then-scroll to the field; Back returns to the readiness view. */
export function openPocXr(): void {
  withReturn(POC_XR_TARGET, () => {
    const ui = useUIStore.getState()
    ui.requestPocXr()
    if (ui.uiMode === 'guided') openFlowTargetInPlaceNow(POC_XR_TARGET)
    else openFlowTargetNow(POC_XR_TARGET)
  })
}

/** Show the one "Create 3D site" action (rule 2): the Project & site card in
 *  Guided (in place, never Expert), the horizon panel in Expert. */
export function openSiteEntry(opts: { fromSite3D?: boolean } = {}): void {
  withReturn(null, () => {
    const ui = useUIStore.getState()
    ui.requestSiteAnchor()
    if (ui.uiMode === 'guided') { ui.setFieldDrawer(null); openSectionInGuided('project') }
    else openFlowTargetNow({ ...SITE_ANCHOR_TARGET, field: null })
  }, !!opts.fromSite3D)
}

/** "Draw the boundary on the Satellite map ›" from New 3D site: the Satellite
 *  view centred on the site coordinates with its "New site" tool started;
 *  Back reads "Back to Site 3D". */
export function openSiteBoundaryDraw(at: { lat: number; lng: number } | null): void {
  withReturnFromSite3D(() => {
    const ui = useUIStore.getState()
    ui.setCanvasView('satellite')
    ui.requestSiteDraw(at ? [at.lat, at.lng] : null)
  })
}

/** A fix link that names a Link field opens the editable form at that field
 *  (focused, highlighted), not the read-only card at its top. The card takes the
 *  request once it is the selected Link's detail view. */
function requestLinkFieldEdit(target: FlowTarget): void {
  // The recipe card (gap 03) sits above the Link's fields; it names no field to edit.
  if (target.component !== 'Link' || !target.entity || !target.field || target.field === RECIPE_FIELD) return
  useUIStore.getState().requestPropertiesEdit({ type: 'Link', name: target.entity, field: target.field })
}

/** Show one flow item's field in Expert: its panel, or the component's own
 *  Properties. An item with no known field opens its section. */
export function openFlowTarget(target: FlowTarget, backLabel?: string): void {
  withReturn(target, () => openFlowTargetNow(target), false, backLabel)
}

function openFlowTargetNow(target: FlowTarget): void {
  const ui = useUIStore.getState()
  if (target.panel) {
    ui.setActiveSection(target.section)
    ui.setUiMode('expert')
    ui.setSlidePanel(target.panel as SlidePanel)
    return
  }
  if (target.component && target.entity) {
    ui.setUiMode('expert')
    ui.setSelectedComponent({ type: target.component, name: target.entity })
    ui.setHighlightedComponent({ type: target.component, name: target.entity })
    ui.openRightPanel()
    ui.setSlidePanel(null)
    ui.setActiveSection(target.section)
    requestLinkFieldEdit(target)
    return
  }
  openSectionInExpert(target.section)
}

/** The asset classes whose Properties card opens an edit form on request. */
const EDITABLE_CLASSES: readonly PropertiesEditRequest['type'][] =
  ['Bus', 'Line', 'Transformer', 'Link', 'Generator', 'StorageUnit', 'Store', 'Load']

/** The Guided field drawer's "Also in Expert ›": the same field in Expert, only on the
 *  user's click (EXPERT-GUIDED-1); "Back to <field>" reopens the drawer. */
export function openDrawerInExpert(target: FlowTarget): void {
  withReturn(null, () => {
    openFlowTargetNow(target)
    // Land on the field's edit form, whatever the asset class, as the drawer showed it.
    const type = target.component as PropertiesEditRequest['type'] | null
    if (type && EDITABLE_CLASSES.includes(type) && target.entity && target.field && target.field !== RECIPE_FIELD) {
      useUIStore.getState().requestPropertiesEdit({ type, name: target.entity, field: target.field })
      // The edit form is cold in Expert: wait for the field's control, then focus it.
      focusWhenShown(target.field)
    }
  })
}

/** Open one flow item's field in place, in Guided: a drawer over the card with
 *  the component's own editor, or the panel it points at. An item with no known
 *  field opens its section in Expert instead (the one way to reach it). */
export function openFlowTargetInPlace(target: FlowTarget): void {
  withReturn(target, () => openFlowTargetInPlaceNow(target))
}

function openFlowTargetInPlaceNow(target: FlowTarget): void {
  const ui = useUIStore.getState()
  if (target.component && target.entity) {
    ui.setSelectedComponent({ type: target.component, name: target.entity })
    ui.setHighlightedComponent({ type: target.component, name: target.entity })
    ui.openRightPanel()
    ui.setFieldDrawer(target)
    // The item's own section, not the component class's: a Link on the site
    // fence is Connection & grid, not Assets.
    ui.setActiveSection(target.section)
    requestLinkFieldEdit(target)
    return
  }
  if (target.panel) { ui.setFieldDrawer(target); return }
  openSectionInExpert(target.section)
}
