import { navigationChanged } from '../utils/navigationEpoch'
import { create } from 'zustand'
import type { AccessFields } from '../utils/viewerAccess'
import { effectiveLockState, type LockState, type ReadOnlyReason } from '../utils/lockState'
import { readActiveSite } from '../site3d/activeSite'
import { readActiveSection, writeActiveSection } from './activeSection'
import type { SizingMode } from '../site3d/sizing'
// Floor for the docked comparison rail width — keeps both the rail and the
// live Results pane usable when the splitter is dragged to an extreme. Single
// definition, shared with the rail's own width arithmetic: this store and
// Results.tsx enforcing the same number independently is how they can drift.
import type { FlowSectionId, FlowTarget, SitePart } from '../api/flow'
import type { FlowReturn } from '../layout/flowNavigation'
import type { LibraryItemRef } from '../api/types'
import { PANEL_SECTION, SECTION_OPEN, sectionForComponent } from '../layout/flowSections'
import { RAIL_MIN_W } from '../pages/results/railWidth'
import { useDesignGoalStore } from './designGoalStore'
import { appLog } from './simulationStore'
import type { ProjectMismatch } from '../utils/projectMismatch'

/** AA 33: the view a chat navigation opens Energy flow or Load shape on. */
export interface ResultsViewRequest {
  tab: 'flows' | 'loadshape'
  /** The investment period; null leaves the tab on its first period. */
  period: number | null
  /** Positions inside the period's snapshots; null is the whole period. */
  window: [number, number] | null
  /** Load shape's week index (0 by default, as the tab opens). */
  week: number
}

interface SelectedComponent { type: string; name: string }
// The classes whose Properties card can be asked to open its editor: the
// tagging tour (Bus, Link) and the schematic's asset-node double-click
// (plan 1 A2: Generator, StorageUnit, Store, Load, Link).
export interface PropertiesEditRequest { type: 'Bus' | 'Line' | 'Transformer' | 'Link' | 'Generator' | 'StorageUnit' | 'Store' | 'Load'; name: string; field?: string }
// CreationRequest is set when the user wants to add a new asset to the network.
// Two entry points:
//   • Click in AssetPalette → setCreationItem({id, label}) → renders as
//     side panel (legacy in-place form).
//   • Drag from AssetPalette → drop on canvas → setCreationItem({id, label,
//     dropPosition: {x, y}}) → renders as centred modal popup. The drop
//     coordinates are in React Flow space; the canvas applies them to the
//     created node's layout cache (via pendingNodePosition) once the API
//     call completes.
export interface CreationRequest {
  id: string
  label: string
  dropPosition?: { x: number; y: number }
  // Bus the palette item was released over, from the [data-bus-name]
  // attribute both canvases publish. CreationForm uses it to prefill the
  // asset's terminal field (spec D27). Absent when the drop landed on empty
  // canvas — dropping onto nothing must stay exactly as permissive as it is
  // today, so this is optional and never validated here.
  dropBusName?: string
  // A drop onto the map (plan M4, reverting spec D26): the geographic point
  // under the pointer. CreationForm places a dropped BUS there (x/y seeded),
  // and prefills any other asset's terminal with the nearest placed bus when
  // the drop missed a marker.
  dropLatLng?: { lat: number; lng: number }
  // A drop onto the 3D site view (design D16): which site, and where on its
  // ground (metres east/north of the site origin). CreationForm restricts
  // the terminal bus to the site's members, prefills the primary one, and
  // writes the placement at this point on success.
  dropSite?: { siteId: string; ground: { x: number; y: number } }
}
// pendingNodePosition is a one-shot handoff used by the drag-drop flow.
// CreationForm sets it after a successful create; TopologyCanvas reads it
// when the next set of nodes mounts and applies the position to posCache
// (then clears it). Cannot piggyback on CreationRequest because that gets
// cleared as soon as the form closes — but the canvas needs the value AFTER
// the new component appears in the React Query cache.
export interface PendingNodePosition { name: string; position: { x: number; y: number } }
export type CanvasMode = 'select' | 'connect'
// The panels that can occupy the single slide-panel slot. The assistant is
// deliberately NOT among them: `activeSlidePanel` holds ONE value, so while
// `'chat'` was a member the assistant was mutually exclusive with every view
// it exists to explain. It lives in `assistantDockOpen` below instead.
export type SlidePanel = 'timeseries' | 'simparams' | 'horizon' | 'results' | 'snapshots' | 'issues' | 'overview' | 'scenarios' | 'compare' | 'capacityBounds' | 'solveQueue' | 'workspace' | 'settings' | 'gridspine' | 'hubDesign' | 'reports' | 'campusElectrical' | 'campusStudy' | 'campusResults' | 'decision' | 'economics' | 'profiles' | 'library'
// Command-palette open mode. `null` = closed. `'all'` = full surface (⌘K).
// `'projects'` = focused project switcher (⌘P).
export type PaletteMode = 'all' | 'projects' | null
/** A tab of the Economics panel: section 7's five blocks (K1) and the asset-cost summary. */
export type EconomicsTab = 'prices' | 'contracts' | 'markets' | 'finance' | 'parties' | 'assets'
export type SidebarMode = 'expanded' | 'icon' | 'hidden'
// Four canvas views:
//   blank      — current React Flow grid (full edit, drag-to-move)
//   satellite  — Leaflet + Esri World_Imagery tiles
//   hybrid     — satellite with place / boundary labels overlay
//   site       — 3D site view of one bus (pages/SiteCanvas.tsx; spike, see
//                docs/superpowers/assessments/2026-09-28-3d-site-view-feasibility.md)
export type CanvasView = 'blank' | 'satellite' | 'hybrid' | 'site'
export interface SitePartSelection { kind: 'building' | 'target'; id: string }
export type Theme = 'light' | 'dark'
export type Density = 'comfortable' | 'compact'
// Guided hides the navigation chrome the EH hub-design flow does not need;
// Expert is every panel and tab. See the guided-mode spec §3.
export type UiMode = 'guided' | 'expert'
// What created a new project (informational — logged, never branched on).
export type NewProjectKind = 'blank' | 'template' | 'file' | 'clone' | 'study'

const SIDEBAR_MODE_KEY = 'network-diagram:sidebar-mode'
const PROJECT_NAME_KEY = 'network-diagram:project-name'
const CURRENT_PROJECT_KEY = 'network-diagram:current-project'
const LAST_PROJECT_ID_KEY = 'network-diagram:last-project-id'
const AUTOSAVE_KEY = 'network-diagram:autosave'
const OPEN_TABS_KEY = 'network-diagram:open-tabs'
const CANVAS_VIEW_KEY = 'network-diagram:canvas-view'
const RESULTS_OVERLAY_KEY = 'network-diagram:results-overlay'
const LAST_SAVED_KEY = 'network-diagram:last-saved'
const RECENTS_KEY = 'network-diagram:recents'
const THEME_KEY = 'network-diagram:theme'
// Set <html data-theme> in the same tick as the store change, so canvas hex
// pairs (utils/themeColour.ts) read the NEW theme in the render the change
// triggers; App.tsx's effect still mirrors it (idempotent).
function applyThemeAttr(t: string): void {
  if (typeof document !== 'undefined') document.documentElement.dataset.theme = t
}
// Generation marker for the persisted theme preference. The store predates
// zustand's `persist` middleware (every preference is written to its own
// localStorage key by hand), so there is no `version`/`migrate` pair to bump —
// this is the minimal equivalent. Bump THEME_SCHEMA whenever the SHIPPED
// DEFAULT theme changes: on the next load a stored value from an older
// generation is dropped exactly once, so sessions that were silently sitting
// on the old default pick up the new one instead of being pinned forever.
// Generation 2 = the dark identity that matches the sign-in page (retuned
// from mint to red without changing the DEFAULT, so no bump was needed).
// THEME-LIGHT-1 moved the default to OS-preference-then-light without a bump:
// since generation 2 only setTheme/toggleTheme write THEME_KEY, so a stored
// value is an explicit choice and is kept.
const THEME_SCHEMA_KEY = 'network-diagram:theme-schema'
const THEME_SCHEMA = '2'
const DENSITY_KEY = 'network-diagram:density'
// Browser notifications when a run of mine ends (run progress slice 3).
const BROWSER_NOTIFY_KEY = 'network-diagram:run-browser-notify'
const COMPARE_RAIL_KEY = 'network-diagram:compare-rail'
const COMPARE_RAIL_WIDTH_KEY = 'network-diagram:compare-rail-width'
const ASSISTANT_DOCK_KEY = 'network-diagram:assistant-dock'
const UI_MODE_KEY = 'network-diagram:ui-mode'
// '1' when the user picked the mode themselves; absent otherwise. An explicit
// choice is never overridden (G4), so nothing ever clears this key.
const UI_MODE_EXPLICIT_KEY = 'network-diagram:ui-mode-explicit'

const RECENTS_MAX = 5

// ── First-run detection (guided-mode spec §3.2) ──────────────────────────────
// Import-time call log for uiStore.firstRunOrder.test.ts: records that
// detectFirstRun ran and every storage write made while this module loads, in
// order. Written only at import; nothing reads it at runtime.
export const __firstRunProbe: { events: string[] } = { events: [] }

// A key that only an existing user can have. `theme-schema` is excluded
// because storedTheme() writes it on every first load (see the race note
// below); chat:* and pypsa-gui:map:* cannot exist without a network-diagram:*
// key, so they are not counted.
function isLegacyKey(k: string): boolean {
  return k !== THEME_SCHEMA_KEY
    && (k.startsWith('network-diagram:') || k.startsWith('pypsa-guide-seen:') || k === 'results:active-tab')
}

function detectFirstRun(): boolean {
  __firstRunProbe.events.push('detectFirstRun')
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i)
      if (k != null && isLegacyKey(k)) return false
    }
    return true
  } catch {
    // Unreadable storage: not provably a first-time user → Expert (§3.2).
    return false
  }
}

// The race: storedTheme() WRITES theme-schema while create() evaluates the
// initial state, so the first-time check must run before create(). This
// constant is declared above create(...) for exactly that reason — do not
// move it into the initialiser.
const FIRST_RUN = detectFirstRun()

function readUiMode(): UiMode | null {
  try {
    const v = localStorage.getItem(UI_MODE_KEY)
    if (v === 'guided' || v === 'expert') return v
  } catch { /* noop */ }
  return null
}

function readUiModeExplicit(): boolean {
  try { return localStorage.getItem(UI_MODE_EXPLICIT_KEY) === '1' } catch { return false }
}

// §3.2 truth table. A stored mode wins (explicit or not); otherwise a
// first-time user gets Guided and an existing one Expert. The first-time
// branch PERSISTS its answer (implicit): without it, the first legacy key
// written later would turn this user into an "existing user" and flip them
// to Expert on the next load.
function initialUiMode(firstRun: boolean): { mode: UiMode; explicit: boolean } {
  const stored = readUiMode()
  if (stored) return { mode: stored, explicit: readUiModeExplicit() }
  if (firstRun) {
    try {
      __firstRunProbe.events.push(`setItem:${UI_MODE_KEY}`)
      localStorage.setItem(UI_MODE_KEY, 'guided')
    } catch { /* noop */ }
    return { mode: 'guided', explicit: false }
  }
  return { mode: 'expert', explicit: false }
}

const INITIAL_UI_MODE = initialUiMode(FIRST_RUN)

function storedSidebarMode(): SidebarMode {
  try {
    const v = localStorage.getItem(SIDEBAR_MODE_KEY)
    if (v === 'expanded' || v === 'icon' || v === 'hidden') return v
  } catch { /* noop */ }
  return 'expanded'
}

function storedProjectName(): string {
  // An open project is shown by its own name, whatever an older session left in the name key.
  try { return storedCurrentProject() || localStorage.getItem(PROJECT_NAME_KEY) || 'Unnamed Network' } catch { return 'Unnamed Network' }
}

function storedCurrentProject(): string | null {
  try { return localStorage.getItem(CURRENT_PROJECT_KEY) || null } catch { return null }
}

function storedLastProjectId(): string | null {
  try { return localStorage.getItem(LAST_PROJECT_ID_KEY) || storedCurrentProject() || null } catch { return storedCurrentProject() }
}

// UX M7 (U3): autosave is on by default in Guided. A choice the user made
// (the key is written) wins in both modes; with none, the mode decides.
function autosaveChosen(): boolean {
  try { return localStorage.getItem(AUTOSAVE_KEY) !== null } catch { return false }
}
function storedAutosave(mode: UiMode): boolean {
  try {
    const v = localStorage.getItem(AUTOSAVE_KEY)
    return v === null ? mode === 'guided' : v === 'true'
  } catch { return mode === 'guided' }
}

// An open project tab. `lastInteractedAt` is an LRU signal (B9 eviction) —
// epoch-ms of the last time the user switched TO this tab; 0 when unknown
// (e.g. migrated from the legacy `string[]` shape). In-memory consumers read
// `.name`; the timestamp is persisted so LRU survives reloads.
export interface OpenTab { name: string; lastInteractedAt: number }

function storedOpenTabs(): OpenTab[] {
  try {
    const raw = localStorage.getItem(OPEN_TABS_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    // Migrate BOTH shapes so existing users' localStorage doesn't break:
    //   * legacy `string[]`  → wrap each as {name, lastInteractedAt: 0}
    //   * current `OpenTab[]` → validate name + coerce a finite timestamp
    const out: OpenTab[] = []
    for (const entry of parsed) {
      if (typeof entry === 'string') {
        out.push({ name: entry, lastInteractedAt: 0 })
      } else if (entry && typeof entry === 'object' && typeof (entry as { name?: unknown }).name === 'string') {
        const t = (entry as { lastInteractedAt?: unknown }).lastInteractedAt
        out.push({ name: (entry as { name: string }).name, lastInteractedAt: typeof t === 'number' && Number.isFinite(t) ? t : 0 })
      }
    }
    return out
  } catch { return [] }
}

function storedCanvasView(): CanvasView {
  try {
    const v = localStorage.getItem(CANVAS_VIEW_KEY)
    if (v === 'blank' || v === 'satellite' || v === 'hybrid' || v === 'site') return v
  } catch { /* noop */ }
  return 'blank'
}

function storedResultsOverlay(): boolean {
  try { return localStorage.getItem(RESULTS_OVERLAY_KEY) === 'true' } catch { return false }
}

function storedTheme(): Theme {
  try {
    if (localStorage.getItem(THEME_SCHEMA_KEY) !== THEME_SCHEMA) {
      localStorage.removeItem(THEME_KEY)
      __firstRunProbe.events.push(`setItem:${THEME_SCHEMA_KEY}`)
      localStorage.setItem(THEME_SCHEMA_KEY, THEME_SCHEMA)
    }
    const v = localStorage.getItem(THEME_KEY)
    if (v === 'light' || v === 'dark') return v
  } catch { /* noop */ }
  // No explicit choice (THEME_KEY is only written by setTheme/toggleTheme):
  // follow the OS, else light (THEME-LIGHT-1). The boot scripts in spa.html
  // and index.html make the same decision before first paint;
  // uiStore.theme.test.ts runs all three against the same cases.
  try {
    if (window.matchMedia?.('(prefers-color-scheme: dark)').matches) return 'dark'
  } catch { /* noop */ }
  return 'light'
}

function storedBrowserNotify(): boolean {
  try { return localStorage.getItem(BROWSER_NOTIFY_KEY) === 'true' } catch { return false }
}

function storedDensity(): Density {
  try {
    const v = localStorage.getItem(DENSITY_KEY)
    if (v === 'comfortable' || v === 'compact') return v
  } catch { /* noop */ }
  return 'comfortable'
}

function storedCompareRailOpen(): boolean {
  try { return localStorage.getItem(COMPARE_RAIL_KEY) === 'true' } catch { return false }
}

function storedCompareRailWidth(): number {
  try {
    const v = Number(localStorage.getItem(COMPARE_RAIL_WIDTH_KEY))
    if (Number.isFinite(v) && v >= RAIL_MIN_W) return v
  } catch { /* noop */ }
  return 560
}

// Default OPEN. The spec's headline is an assistant "present when the tool
// launches"; when closed the floating companion overlay carries that presence
// while the dock column takes no width. Only an explicit 'closed' collapses
// it, so a user who asked for the width back keeps it; re-opening on every
// launch is how a feature gets switched off for good.
const ASSISTANT_DOCK_WIDTH_KEY = 'network-diagram:assistant-dock-width'
export const DOCK_MIN_W = 320
export const DOCK_DEFAULT_W = 420

function storedAssistantDockOpen(): boolean {
  try {
    return localStorage.getItem(ASSISTANT_DOCK_KEY) !== 'closed'
  } catch { /* noop */ }
  return true
}

const ASSISTANT_DOCK_PIN_KEY = 'network-diagram:assistant-dock-pinned'

function storedAssistantDockPinned(): boolean {
  try {
    return localStorage.getItem(ASSISTANT_DOCK_PIN_KEY) === 'pinned'
  } catch { /* noop */ }
  return false
}

function storedAssistantDockWidth(): number {
  try {
    const v = Number(localStorage.getItem(ASSISTANT_DOCK_WIDTH_KEY))
    if (Number.isFinite(v) && v >= DOCK_MIN_W) return v
  } catch { /* noop */ }
  return DOCK_DEFAULT_W
}

function persistAssistantDockOpen(open: boolean) {
  try { localStorage.setItem(ASSISTANT_DOCK_KEY, open ? 'open' : 'closed') } catch { /* noop */ }
}

// Whether the assistant may answer a DICTATED turn out loud. Default on: the
// spoken mode is chosen by the act of using the microphone, so a user who
// never dictates never hears it, and one who does expects an answer back —
// defaulting it off would mean nobody discovers reciprocity exists. Persisted
// because "does this machine talk out loud" is a preference people set once.
const ASSISTANT_SPEAK_KEY = 'network-diagram:assistant-speak'

function storedAssistantSpeak(): boolean {
  try {
    return localStorage.getItem(ASSISTANT_SPEAK_KEY) !== 'off'
  } catch { /* noop */ }
  return true
}

function persistOpenTabs(tabs: OpenTab[]) {
  try { localStorage.setItem(OPEN_TABS_KEY, JSON.stringify(tabs)) } catch { /* noop */ }
}

// Map of project-name → ISO timestamp of the last successful save. Kept in
// localStorage so reloading the browser still shows "Saved Xm ago" for known
// projects. Capped to the recents list size so it can't grow unbounded.
type LastSavedMap = Record<string, string>

function storedLastSaved(): LastSavedMap {
  try {
    const raw = localStorage.getItem(LAST_SAVED_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const out: LastSavedMap = {}
      for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
        if (typeof k === 'string' && typeof v === 'string') out[k] = v
      }
      return out
    }
  } catch { /* noop */ }
  return {}
}

function persistLastSaved(map: LastSavedMap) {
  try { localStorage.setItem(LAST_SAVED_KEY, JSON.stringify(map)) } catch { /* noop */ }
}

function storedRecents(): string[] {
  try {
    const raw = localStorage.getItem(RECENTS_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed)
      ? parsed.filter((s: unknown): s is string => typeof s === 'string').slice(0, RECENTS_MAX)
      : []
  } catch { return [] }
}

function persistRecents(list: string[]) {
  try { localStorage.setItem(RECENTS_KEY, JSON.stringify(list.slice(0, RECENTS_MAX))) } catch { /* noop */ }
}

export interface HighlightedComponent { type: string; name: string; busName?: string }

// Deep-link request into the Asset Detail results tab (Task 13). Four entry
// points funnel through the single `requestAssetDetail` action below so the
// panel, the tab and the selection always move together — see the action's
// own comment for why that matters.
export interface AssetDetailRequest {
  componentClass: string
  name: string
  category?: string
  metrics?: string[]
  mode?: 'chronological' | 'duration' | 'monthly'
  chart?: boolean
}

/** Time Series opened on one component: its tab, the field's slot when
 *  given (e.g. marginal_cost), and that field's editor when asked. */
export interface TimeSeriesFocus {
  type: string
  name: string
  field?: string
  openEditor?: boolean
}

/** One-shot: a Library contract the Contracts editor adds as an unsaved copy
 *  ("Use as a starting point", SCU06 S2b). */
export interface ContractStart {
  ref: LibraryItemRef
  payload: Record<string, unknown>
}

/** The Commercial library item to open once: its kind, id and the version a gap names. */
export interface LibraryFocus {
  kind: string
  id: string
  version: number
}

// Issue 06 — discussed historical run selected in Results chrome. Sticky
// until cleared or the project switches; does not restore run inputs.

export interface RunResultRequest {
  runId: string
  status?: string
  resultsTab?: string
  section?: string
  baselineRunId?: string
  mode?: string
  fingerprint?: string
  evidenceAvailable?: boolean
}

interface UIStore {
  sidebarExpanded: boolean
  sidebarMode: SidebarMode
  rightPanelOpen: boolean
  selectedComponent: SelectedComponent | null
  highlightedComponent: HighlightedComponent | null
  projectName: string
  bottomPanelHeight: number
  resultsOverlayEnabled: boolean
  // Which result set to read from /results/* — flipped by the AC PF toggle
  // in TopologyCanvas / LoadFlow when Stage 2 is available. Always 'lopf'
  // when no AC PF has been run (the toggle UI is hidden in that case).
  // PER-PROJECT (B8): this top-level field always reflects the CURRENT
  // project's choice; `setCurrentProject` reloads it from
  // `resultSourceByProject` so an instant switch restores the right source.
  // Consumers read this field unchanged.
  resultSource: 'lopf' | 'ac_pf'
  // Per-project store of the result-source choice. In-memory only (resets on
  // reload — a fresh session always defaults to 'lopf' per project). Written by
  // setResultSource alongside the top-level mirror; read by setCurrentProject.
  resultSourceByProject: Record<string, 'lopf' | 'ac_pf'>
  // Which physical quantity the canvas edge overlay shows when results are
  // active. 'p' is the LP and AC-PF default (active power, MW). 'q' is
  // populated only by AC PF (reactive power, MVAr); the toggle UI is hidden
  // when no AC PF run has happened.
  flowOverlayKind: 'p' | 'q'
  // Snapshot index used by the canvas results overlay. Bound to the
  // SnapshotPicker component above the canvas. Persisted in-memory only —
  // resets to 0 on reload, intentional so a fresh session always starts at t=0.
  resultsSnapshotIdx: number
  creationItem: CreationRequest | null
  pendingNodePosition: PendingNodePosition | null
  canvasMode: CanvasMode
  canvasView: CanvasView
  activeSlidePanel: SlidePanel | null
  // The flow section the user is working in, shared by Guided and Expert
  // (workspace-reconciliation §7). Moved by opening a section's panel, by
  // selecting a component, or by picking a section on the Guided rail; the
  // mode switch keeps it. Null until one is chosen.
  // Guided: the field a section item opened in place, in a drawer over the
  // card, so the user finishes it without leaving Guided (design §3.5).
  fieldDrawer: FlowTarget | null
  // The view the last fix link left; "Back to …" restores it (flowNavigation).
  flowReturn: FlowReturn | null
  setFieldDrawer: (t: FlowTarget | null) => void
  activeSection: FlowSectionId | null
  setActiveSection: (s: FlowSectionId | null) => void
  // The assistant is NOT a SlidePanel. It has its own open/closed state so it
  // can stay on screen while it navigates you somewhere — see Task 3's
  // regression test and the 2026-08-05 presence spec.
  assistantDockOpen: boolean
  assistantDockWidth: number
  // UX overhaul S5 (Q5a): a pinned dock never collapses by itself
  // (layout/dockAutoCollapse.ts). Persisted.
  assistantDockPinned: boolean
  assistantEntry: 'compose' | 'speak' | 'profiles' | null
  // True while a project switch/load is mid-flight (between the moment the
  // backend starts swapping the in-memory network and the moment
  // currentProject is updated to the new project). Autosave checks this and
  // skips, so a periodic tick landing in that window can't serialise the
  // newly-loaded network under the OLD project's name (silent cross-project
  // overwrite). In-memory only; defaults false.
  projectSwitchInProgress: boolean
  // How many switches are in flight (P27b gate note 8): overlapping switches
  // must not drop the fence when the first one finishes. The boolean above
  // mirrors `projectSwitchDepth > 0` and is what every reader uses.
  projectSwitchDepth: number
  // A2 (deferred spec §2.1): the tab's `currentProject` and the backend's
  // binding (`/network/meta.loaded_project`) disagree — after a backend
  // restart another tab's project was resumed, or an external client swapped
  // it. While set, the axios interceptor refuses the tab's writes, autosave
  // is suspended, chat Send is gated and ProjectMismatchBanner offers Reload
  // or Switch. In-memory only; cleared by an agreeing sample or a switch.
  projectMismatch: ProjectMismatch | null
  // Docked comparison rail (lives inside the Results view). Independent of
  // activeSlidePanel so the A-vs-B CompareView can coexist with the live
  // Results tabs and persist across result-tab switches until explicitly
  // closed. Both flags are localStorage-backed so the rail survives reloads.
  compareRailOpen: boolean
  compareRailWidth: number
  bottomTabRequest: string | null
  // Chat / agent navigation: Results sub-tab id (capex, dispatch, …).
  resultsTabRequest: string | null
  /** The Guided stepper asked for the Control chapter; the chapter scrolls to itself once mounted. */
  controlChapterRequest: boolean
  requestControlChapter: (on: boolean) => void
  /** A section within the requested Results tab (the Investment tab's
   *  `SECTIONS` ids, e.g. 'case'); consumed and cleared by that tab. */
  resultsSectionRequest: string | null
  /** One-shot: the Results Horizon filter opens on this window (a checked chart's
   *  "Open in Results"), as snapshot labels. Consumed and cleared by the Results shell. */
  resultsWindowRequest: { start: string; end: string } | { fromIndex: number; toIndex: number } | null
  /** AA 33: one-shot, Energy flow or Load shape opens on this period, window
   *  (positions inside the period) and week. Consumed and cleared by that tab. */
  resultsViewRequest: ResultsViewRequest | null
  /** Live-voice 07: the branch the assistant pointed at in Load flow's Branch
   *  loading table. Cleared by the next navigation, a tab, source or project
   *  change, or a row click in that table. */
  resultsHighlight: { component: string; name: string } | null
  /** LC-17: the scenario rows (project ids) the assistant pointed at, e.g. a
   *  sweep's new cases. Cleared by the next navigation, a project change or the
   *  user's next click in the Scenarios panel. */
  scenariosHighlight: string[] | null
  // Economics opens on this tab once (the commercial library's "Open Prices & tariffs").
  economicsTabRequest: EconomicsTab | null
  // Solver Settings opens on this block once (the lifetime and CO₂ links in Assets and Economics).
  solverBlockRequest: 'economic' | 'sclopf' | 'goal' | 'co2' | 'reliability' | 'design_goal' | 'voll' | 'strategy' | 'offgrid' | 'island' | 'reserve' | 'cfe' | 'scuc' | 'basis' | null
  /** Request-then-scroll to the Grid codes section of the Grid connection part (AS-10). */
  gridCodeScrollRequest: boolean
  /** "Terminal value ›" asks the finance inputs to scroll to the terminal-value field. */
  terminalValueScrollRequest: boolean
  requestTerminalValueScroll: () => void
  clearTerminalValueScrollRequest: () => void
  requestGridCodeScroll: () => void
  clearGridCodeScrollRequest: () => void
  /** "Go to Readiness and run ›" asks section 9 to scroll to its Run block (UX 35 on te2e 27). */
  runBlockScrollRequest: boolean
  requestRunBlockScroll: () => void
  clearRunBlockScrollRequest: () => void
  /** Set by showGridReadiness: Issues scrolls to the Grid readiness group once it is mounted. */
  gridReadinessRequest: boolean
  /** One-shot: Time Series opens on this component's tab with it selected
   *  ("give it a time series", UX-flow #24). */
  timeSeriesFocus: TimeSeriesFocus | null
  /** One-shot: the Commercial library opens this item at this version ("Update it there ›"). */
  libraryFocus: LibraryFocus | null
  /** One-shot: the Contracts editor appends a copy of this Library contract. */
  contractStart: ContractStart | null
  /** One-shot: bumped by a "Run the solve" outside the header (a result tab's
   *  empty state, UX template audit H2). The header runs its own run path when
   *  it changes, so there is one way to queue a solve. */
  runSolveRequest: number
  requestRunSolve: () => void
  /** Whether the latest request asks for the dispatch solve itself, even where the header's Run is the
   *  study (template-e2e 18: the Summary's and the out-of-date banner's "Run the solve" mean the LOPF). */
  runSolveDispatch: boolean
  requestDispatchSolve: () => void
  /** Whether the latest request asks for the project's one run (DC coherence 04, owner decision
   *  DC-STUDY-RUN-1): in Guided on a project with a study, the study, whose run the investment case
   *  and the grid checks read; otherwise the dispatch solve. */
  runSolveProject: boolean
  requestProjectRun: () => void
  // Deep-link into a Settings section (e.g. 'assistant-model'). The
  // settings SlidePanel subtree remounts on every panel switch, so this
  // anchor has to live outside it — a set(SlidePanel) parameter cannot
  // survive that remount. Consumed then cleared by the section itself.
  settingsSectionRequest: string | null
  /** LC-14: scroll a panel to one named section (chat's ui_open_panel panel_section); the panel clears it. */
  panelSectionRequest: { panel: SlidePanel; section: string } | null
  requestPanelSection: (panel: SlidePanel, section: string) => void
  clearPanelSectionRequest: () => void
  // WP7b: "generation pre-armed" — the Adequacy tab's Reports button opens
  // the Reports panel WITH the Generate dialog. Same shape as the settings
  // deep link: the panel subtree remounts on every switch, so the flag lives
  // here and ReportsPanel consumes then clears it.
  reportGenerateRequest: boolean
  // Ask the Properties panel's Bus / Link card to open its Edit form (the EH
  // tagging tour's targets only render in Edit). Consumed then cleared by the
  // card showing exactly that component (P30 B10); a selection change to any
  // other component clears it, so a request never replays on a later card.
  propertiesEditRequest: PropertiesEditRequest | null
  // Ask the Energy Hub reference-design panel (Results → Adequacy) to open
  // and bring its report into view — the hub-design Results card's "Open
  // full report" (guided-mode P24). Consumed then cleared by the panel.
  ehReportRequest: boolean
  // Deep-link into the Asset Detail tab (Task 13). Consumed then cleared by
  // AssetDetail.tsx's effect. Set only via `requestAssetDetail`.
  assetDetailRequest: AssetDetailRequest | null
  // Issue 06 — discussed run shown in Results chrome. Sticky (not consumed);
  // cleared by clearDiscussedRun or project switch.
  discussedRun: RunResultRequest | null
  // Chat / agent: seed CompareView A/B + tab (consumed then cleared).
  compareNavRequest: { a?: string; b?: string; tab?: string } | null
  // Chat / agent: open Import/Export modal ('import' | 'export').
  ioModalRequest: 'import' | 'export' | null
  // The export format to preselect with that request (the discussed-run
  // row's Export… picks the results workbook); consumed with it.
  ioModalFormat: 'workbook' | null
  // The Excel input workbook import dialog (one per page): open, with the file
  // to preview when the caller already has it. Cleared when the dialog closes.
  workbookImportRequest: { file: File | null; id: number } | null
  /** A model file (or files) waiting in the model-import preview dialog. */
  modelImportRequest: { files: File[]; id: number } | null
  /** project-io 05 S3: the sha of the model-import preview the assistant is asked
   *  about, while that dialog is open; it rides in ui_context and raises the dock. */
  modelImportAskSha: string | null
  /** A raw .nc/.xlsx/.m import replaced the loaded network and it belongs to no saved project yet: its file name. */
  unsavedNetwork: string | null
  // Multi-user edit lock (Task 14). `readOnly` is true when another user holds
  // the active project's lock (or acquisition failed) — every destructive /
  // mutating affordance is gated on it. `lockHolderEmail` names the current
  // holder for the read-only banner. In-memory only (a session concept); auth
  // is required for either to ever be non-default, so the legacy single-user
  // workbench is always writable.
  readOnly: boolean
  lockHolderEmail: string | null
  // Why `readOnly` is set. 'writable' whenever it is false.
  readOnlyReason: ReadOnlyReason
  // The two independent inputs `readOnly` is folded from. Kept separately
  // because they clear independently — releasing the edit lock must not make a
  // solving project editable, and vice versa.
  lockReadOnly: boolean
  solvingReadOnly: boolean
  // The caller's access to the active project (viewer role): a viewer is
  // read-only whatever the lock says. `canManageMembers` shows Share.
  viewerReadOnly: boolean
  ownerEmail: string | null
  canManageMembers: boolean
  // Name/id of the project a switch is in flight for (null = none). Drives the
  // "Opening …" progress bar; a cold open can take a minute on a big template.
  openingProject: string | null
  setOpeningProject: (target: string | null) => void
  // A deep-link open that failed: the target and why, shown with a Retry.
  // `study`: the running study's label when a study refused the switch, so
  // the strip offers "Abort and switch" (template-e2e 59 item 3).
  openFailure: { target: string; message: string; study?: string } | null
  setOpenFailure: (f: { target: string; message: string; study?: string } | null) => void
  currentProject: string | null
  // Resume target for auth / projects-home flows. Prefer a stable UUID when a
  // caller knows it, but keep the project name as a compatible fallback so
  // single-user mode and older persisted sessions still resume cleanly.
  lastProjectId: string | null
  /** A successful rename of the open project, for in-memory view bindings. */
  projectRename: { from: string; to: string } | null
  autosaveEnabled: boolean
  openTabs: OpenTab[]
  // ISO timestamp of the last save for each known project. UI consumers
  // (StatusBar, ProjectSection) derive "Saved Xm ago" from the active
  // project's entry. Updated by saveMut.onSuccess and project load.
  lastSavedByProject: Record<string, string>
  // The last save of the open project was refused because it would remove stored
  // results (409 `stored_results_replaced`). Until a save, a load or a switch.
  saveHeldForResults: boolean
  // Last ~5 recently-opened project names, most-recent-first. Pushed by
  // setCurrentProject; deletions are removed implicitly when missing from
  // the backend list.
  recents: string[]
  // Command palette open mode. Set via the global Ctrl/Cmd+K / Ctrl/Cmd+P
  // handler in App.tsx, plus an explicit "Open palette" entry in the menus.
  // In-memory only — every session starts with the palette closed.
  paletteMode: PaletteMode
  shortcutsOpen: boolean
  // Theme + density preferences. Persisted; applied to `<html>` via the
  // useEffect in App.tsx that mirrors these into `data-theme` / `data-density`
  // attributes which the CSS-var overrides in index.css key off.
  theme: Theme
  density: Density
  /** Browser notifications when a run of mine ends while the tab is hidden; off until chosen. */
  browserNotify: boolean
  // Guided / Expert (spec §3.1). `uiModeExplicit` is true once the user chose
  // a mode themselves; the new-project rule never overrides that choice.
  uiMode: UiMode
  uiModeExplicit: boolean
  setUiMode: (mode: UiMode, opts?: { explicit?: boolean }) => void
  // Called by every project-creation success handler (G4): an implicit mode
  // becomes Guided; an explicit choice is left alone.
  noteNewProjectCreated: (kind: NewProjectKind) => void
  readStoredUiMode: () => UiMode | null
  // Guided tours in flight (a prepare step running, or a tour on screen).
  // While > 0, Guided never auto-opens hubDesign — the tour always wins
  // (guided-mode spec §10 addendum, gate P23 B2). In-memory only.
  guidedTourHolds: number
  holdGuidedTour: () => void
  releaseGuidedTour: () => void
  setTheme: (t: Theme) => void
  setDensity: (d: Density) => void
  setBrowserNotify: (on: boolean) => void
  toggleTheme: () => void
  toggleDensity: () => void
  toggleSidebar: () => void
  setSidebarMode: (mode: SidebarMode) => void
  toggleRightPanel: () => void
  openRightPanel: () => void
  setSelectedComponent: (c: SelectedComponent | null) => void
  setHighlightedComponent: (c: HighlightedComponent | null) => void
  setProjectName: (name: string) => void
  setBottomPanelHeight: (h: number) => void
  setResultsOverlay: (v: boolean) => void
  setResultSource: (s: 'lopf' | 'ac_pf') => void
  setFlowOverlayKind: (k: 'p' | 'q') => void
  setResultsSnapshotIdx: (i: number) => void
  setCreationItem: (item: CreationRequest | null) => void
  setPendingNodePosition: (p: PendingNodePosition | null) => void
  setCanvasMode: (mode: CanvasMode) => void
  setCanvasView: (view: CanvasView) => void
  // 3D site view (WP2): drawing a boundary on the map, and the active site.
  siteDrawMode: 'idle' | 'drawing'
  siteDraft: Array<[number, number]>
  setSiteDrawMode: (m: 'idle' | 'drawing') => void
  setSiteDraft: (d: Array<[number, number]>) => void
  activeSiteId: string | null
  setActiveSiteId: (id: string | null) => void
  /** SC-01b: the Site 3D part shown (not a stepper; UI contract rule 5). */
  sitePart: SitePart
  setSitePart: (p: SitePart) => void
  /** The selected building or target inside Site 3D, by stable id. */
  sitePartSelection: SitePartSelection | null
  setSitePartSelection: (s: SitePartSelection | null) => void
  /** Request-then-scroll to the site coordinate field; its home clears it once shown. */
  siteAnchorRequest: boolean
  /** AS-18: a link asked for the PoC X/R field in Project info → Settings; the field focuses and scrolls itself. */
  pocXrRequest: boolean
  requestPocXr: () => void
  clearPocXrRequest: () => void
  requestSiteAnchor: () => void
  clearSiteAnchorRequest: () => void
  /** Start the Satellite map's "New site" boundary tool; the map clears it once started. */
  siteDrawRequest: boolean
  /** Where the map centres for that tool ([lat, lng], the site coordinates); the map clears it once applied. */
  siteDrawCenter: [number, number] | null
  requestSiteDraw: (center: [number, number] | null) => void
  clearSiteDrawRequest: () => void
  clearSiteDrawCenter: () => void
  // 3D site view (Phase 2 E6): draw extendable assets at their installed
  // size or at the optimum. Takes effect only while dispatch is fresh
  // (site3d/sizing.ts effectiveSizing). A view setting, not a mutation.
  siteSizing: SizingMode
  setSiteSizing: (m: SizingMode) => void
  /** The 3D site's period slider: show what is built by this year (0 = existing); null = every period. A view setting. */
  sitePeriod: number | null
  setSitePeriod: (y: number | null) => void
  setSlidePanel: (p: SlidePanel | null) => void
  setAssistantDockOpen: (open: boolean) => void
  // Open/close WITHOUT persisting — the auto-collapse must not overwrite the
  // user's stored choice (layout/dockAutoCollapse.ts).
  setAssistantDockOpenTransient: (open: boolean) => void
  setAssistantDockPinned: (pinned: boolean) => void
  setAssistantEntry: (entry: 'compose' | 'speak' | 'profiles' | null) => void
  toggleAssistantDock: () => void
  setAssistantDockWidth: (px: number) => void
  assistantSpeakEnabled: boolean
  toggleAssistantSpeak: () => void
  constrainDockWidth: (desired: number, available: number) => number
  readStoredDockOpen: () => boolean
  setProjectSwitchInProgress: (v: boolean) => void
  setProjectMismatch: (v: ProjectMismatch | null) => void
  setCompareRailOpen: (v: boolean) => void
  toggleCompareRail: () => void
  setCompareRailWidth: (px: number) => void
  requestBottomTab: (tab: string) => void
  clearBottomTabRequest: () => void
  requestResultsTab: (tab: string, section?: string) => void
  clearResultsTabRequest: () => void
  clearResultsSectionRequest: () => void
  requestResultsWindow: (window: { start: string; end: string } | { fromIndex: number; toIndex: number }) => void
  setResultsHighlight: (highlight: { component: string; name: string } | null) => void
  setScenariosHighlight: (ids: string[] | null) => void
  clearResultsWindowRequest: () => void
  requestResultsView: (request: ResultsViewRequest) => void
  clearResultsViewRequest: () => void
  requestEconomicsTab: (tab: EconomicsTab) => void
  clearEconomicsTabRequest: () => void
  requestSolverBlock: (block: 'economic' | 'sclopf' | 'goal' | 'co2' | 'reliability' | 'design_goal' | 'voll' | 'strategy' | 'offgrid' | 'island' | 'reserve' | 'cfe' | 'scuc' | 'basis') => void
  clearSolverBlockRequest: () => void
  requestGridReadiness: () => void
  clearGridReadinessRequest: () => void
  focusTimeSeries: (type: string, name: string, opts?: { field?: string; openEditor?: boolean }) => void
  clearTimeSeriesFocus: () => void
  focusLibraryItem: (focus: LibraryFocus) => void
  clearLibraryFocus: () => void
  startContractFrom: (start: ContractStart) => void
  clearContractStart: () => void
  requestSettingsSection: (section: string) => void
  clearSettingsSectionRequest: () => void
  requestReportGenerate: () => void
  clearReportGenerateRequest: () => void
  requestPropertiesEdit: (c: PropertiesEditRequest) => void
  clearPropertiesEditRequest: () => void
  requestEhReport: () => void
  clearEhReportRequest: () => void
  // ONE path for all four entry points (Properties, bottom table, map,
  // chatbot). Each of them only has to call this — the panel, the tab and
  // the selection all move together, so none of them can drift out of step.
  requestAssetDetail: (req: AssetDetailRequest) => void
  clearAssetDetailRequest: () => void
  // Issue 06 — open Results on a discussed historical run (identifiers only).
  requestRunResult: (req: RunResultRequest) => void
  clearDiscussedRun: () => void
  requestCompareNav: (nav: { a?: string; b?: string; tab?: string }) => void
  clearCompareNavRequest: () => void
  requestIoModal: (tab: 'import' | 'export', format?: 'workbook') => void
  clearIoModalRequest: () => void
  requestWorkbookImport: (file?: File) => void
  requestModelImport: (files: File[]) => void
  setUnsavedNetwork: (name: string | null) => void
  clearModelImportRequest: () => void
  setModelImportAskSha: (sha: string | null) => void
  clearWorkbookImportRequest: () => void
  // Apply a derived lock state (from utils/lockState.lockStateFromAcquire).
  setLockState: (s: LockState) => void
  setProjectAccess: (a: AccessFields) => void
  // A queue job is (or is no longer) solving the project the user is viewing.
  setSolvingReadOnly: (solving: boolean) => void
  setCurrentProject: (name: string | null, preferredId?: string | null) => void
  setLastProjectId: (id: string | null) => void
  setAutosaveEnabled: (v: boolean) => void
  addTab: (name: string) => void
  closeTab: (name: string) => void
  renameTab: (oldName: string, newName: string) => void
  // Stamp `lastInteractedAt = Date.now()` on the named tab (B9 LRU signal).
  // Called by the switch flow when a project becomes active. No-op if the
  // tab isn't open (defensive).
  touchTab: (name: string) => void
  // Single atomic update for after a successful backend rename: rewrites
  // currentProject (if it was the renamed one), openTabs, recents, and the
  // lastSavedByProject map's key. Saves one render vs. four separate setter
  // calls — and avoids the intermediate state where currentProject points
  // to oldName but openTabs already carries newName.
  renameProject: (oldName: string, newName: string) => void
  markProjectSaved: (name: string, iso?: string) => void
  noteSaveHeldForResults: (name: string) => void
  pruneRecents: (validNames: readonly string[]) => void
  setPaletteMode: (m: PaletteMode) => void
  setShortcutsOpen: (open: boolean) => void
}

export const useUIStore = create<UIStore>((set, get) => ({
  sidebarExpanded: storedSidebarMode() !== 'hidden',
  sidebarMode: storedSidebarMode(),
  rightPanelOpen: true,
  selectedComponent: null,
  highlightedComponent: null,
  projectName: storedProjectName(),
  bottomPanelHeight: 200,
  resultsOverlayEnabled: storedResultsOverlay(),
  resultSource: 'lopf',
  resultSourceByProject: {},
  flowOverlayKind: 'p',
  resultsSnapshotIdx: 0,
  creationItem: null,
  pendingNodePosition: null,
  canvasMode: 'select',
  canvasView: storedCanvasView(),
  siteDrawMode: 'idle',
  siteDraft: [],
  activeSiteId: readActiveSite(storedCurrentProject()),
  siteSizing: 'installed',
  sitePeriod: null,
  activeSlidePanel: null,
  fieldDrawer: null,
  flowReturn: null,
  setFieldDrawer: (fieldDrawer) => set({ fieldDrawer }),
  activeSection: readActiveSection(storedCurrentProject()),
  setActiveSection: (activeSection) => set({ activeSection }),
  assistantDockOpen: storedAssistantDockOpen(),
  assistantDockPinned: storedAssistantDockPinned(),
  assistantDockWidth: storedAssistantDockWidth(),
  assistantEntry: null,
  assistantSpeakEnabled: storedAssistantSpeak(),
  projectSwitchInProgress: false,
  projectSwitchDepth: 0,
  projectMismatch: null,
  compareRailOpen: storedCompareRailOpen(),
  compareRailWidth: storedCompareRailWidth(),
  bottomTabRequest: null,
  resultsTabRequest: null,
  controlChapterRequest: false,
  requestControlChapter: on => set({ controlChapterRequest: on }),
  resultsSectionRequest: null,
  resultsWindowRequest: null,
  resultsViewRequest: null,
  resultsHighlight: null,
  scenariosHighlight: null,
  economicsTabRequest: null,
  solverBlockRequest: null,
  gridCodeScrollRequest: false,
  runBlockScrollRequest: false,
  terminalValueScrollRequest: false,
  gridReadinessRequest: false,
  timeSeriesFocus: null,
  libraryFocus: null,
  contractStart: null,
  runSolveRequest: 0,
  runSolveDispatch: false,
  runSolveProject: false,
  settingsSectionRequest: null,
  panelSectionRequest: null,
  reportGenerateRequest: false,
  propertiesEditRequest: null,
  ehReportRequest: false,
  assetDetailRequest: null,
  discussedRun: null,
  compareNavRequest: null,
  ioModalRequest: null,
  ioModalFormat: null,
  workbookImportRequest: null,
  modelImportRequest: null,
  modelImportAskSha: null,
  unsavedNetwork: null,
  readOnly: false,
  lockHolderEmail: null,
  readOnlyReason: 'writable',
  lockReadOnly: false,
  solvingReadOnly: false,
  viewerReadOnly: false,
  ownerEmail: null,
  canManageMembers: false,
  openingProject: null,
  setOpeningProject: (target) => set({ openingProject: target }),
  openFailure: null,
  setOpenFailure: (f) => set({ openFailure: f }),
  currentProject: storedCurrentProject(),
  lastProjectId: storedLastProjectId(),
  projectRename: null,
  autosaveEnabled: storedAutosave(INITIAL_UI_MODE.mode),
  openTabs: (() => {
    const tabs = storedOpenTabs()
    const cur = storedCurrentProject()
    if (cur && !tabs.some(t => t.name === cur)) tabs.push({ name: cur, lastInteractedAt: Date.now() })
    return tabs
  })(),
  lastSavedByProject: storedLastSaved(),
  saveHeldForResults: false,
  recents: (() => {
    const list = storedRecents()
    const cur = storedCurrentProject()
    // The current project should always be in recents — pin it to the front
    // on first load (covers the case where it was opened via a flow that
    // didn't go through setCurrentProject's recents update path).
    if (cur && !list.includes(cur)) list.unshift(cur)
    return list.slice(0, RECENTS_MAX)
  })(),
  paletteMode: null,
  shortcutsOpen: false,
  theme: storedTheme(),
  density: storedDensity(),
  browserNotify: storedBrowserNotify(),
  uiMode: INITIAL_UI_MODE.mode,
  uiModeExplicit: INITIAL_UI_MODE.explicit,
  setUiMode: (mode, opts) => {
    navigationChanged()
    const explicit = opts?.explicit === true
    try {
      localStorage.setItem(UI_MODE_KEY, mode)
      if (explicit) localStorage.setItem(UI_MODE_EXPLICIT_KEY, '1')
    } catch { /* noop */ }
    set(s => {
      const patch: Partial<UIStore> = { uiMode: mode, uiModeExplicit: s.uiModeExplicit || explicit, fieldDrawer: null }
      // UX review W5: switching mode keeps the autosave state, so the footer
      // reads the same for one project in Guided and in Expert. The mode only
      // seeds the default at load (storedAutosave).
      // §3.7: a slide panel Guided has no navigation for is swapped for the
      // hub-design flow (or closed when there is no project). Results stays —
      // Guided keeps two of its tabs. Switching to Expert closes the Guided
      // hub design panel (UX review W4) and nothing else.
      // U3: the decision study is a Guided surface too (the Start card opens it).
      // §7: the switch keeps the section. Guided → Expert opens the section the
      // user was in (its first panel, or its table), with every field shown;
      // with no section yet it closes the hub design as before. Expert → Guided
      // lands on the card of the section the panel or selection belongs to,
      // which `activeSection` already follows.
      if (mode === 'expert' && s.activeSlidePanel === 'hubDesign') {
        const open = s.activeSection ? SECTION_OPEN[s.activeSection] : undefined
        patch.activeSlidePanel = open?.panel ?? null
        if (open?.table) patch.bottomTabRequest = open.table
      }
      if (mode === 'guided' && s.activeSlidePanel != null
          && s.activeSlidePanel !== 'hubDesign' && s.activeSlidePanel !== 'results'
          && s.activeSlidePanel !== 'decision') {
        patch.activeSlidePanel = s.currentProject ? 'hubDesign' : null
      }
      // Expert with no panel but a selection from a flow item (the Run's
      // reason, a field link) lands on that section's card, not the bare
      // canvas. A plain canvas with nothing selected stays as it is.
      if (mode === 'guided' && s.activeSlidePanel == null && s.currentProject
          && s.selectedComponent && s.activeSection) {
        patch.activeSlidePanel = 'hubDesign'
      }
      return patch
    })
  },
  noteNewProjectCreated: (kind) => {
    const { uiMode, setUiMode } = useUIStore.getState()
    // Re-read the flag from storage, not only memory: another browser tab may
    // have made the explicit choice after this one loaded (spec §10 addendum).
    // Adopt that choice here rather than override it.
    if (!useUIStore.getState().uiModeExplicit && readUiModeExplicit()) {
      setUiMode(readUiMode() ?? uiMode, { explicit: true })
    }
    if (useUIStore.getState().uiModeExplicit) {
      appLog('INFO', `New ${kind} project — keeping the chosen ${useUIStore.getState().uiMode} mode`)
      return
    }
    appLog('INFO', `New ${kind} project — starting in Guided mode`)
    setUiMode('guided')
  },
  readStoredUiMode: () => readUiMode(),
  guidedTourHolds: 0,
  holdGuidedTour: () => set(s => ({ guidedTourHolds: s.guidedTourHolds + 1 })),
  releaseGuidedTour: () => set(s => ({ guidedTourHolds: Math.max(0, s.guidedTourHolds - 1) })),
  setTheme: (t) => {
    try { localStorage.setItem(THEME_KEY, t) } catch { /* noop */ }
    applyThemeAttr(t)
    set({ theme: t })
  },
  setBrowserNotify: (on) => {
    try { localStorage.setItem(BROWSER_NOTIFY_KEY, String(on)) } catch { /* noop */ }
    set({ browserNotify: on })
  },
  setDensity: (d) => {
    try { localStorage.setItem(DENSITY_KEY, d) } catch { /* noop */ }
    set({ density: d })
  },
  toggleTheme: () => set(s => {
    const next: Theme = s.theme === 'light' ? 'dark' : 'light'
    try { localStorage.setItem(THEME_KEY, next) } catch { /* noop */ }
    applyThemeAttr(next)
    return { theme: next }
  }),
  toggleDensity: () => set(s => {
    const next: Density = s.density === 'comfortable' ? 'compact' : 'comfortable'
    try { localStorage.setItem(DENSITY_KEY, next) } catch { /* noop */ }
    return { density: next }
  }),
  toggleSidebar: () => set(s => {
    // [ key: cycle icon ↔ hidden; if currently expanded go to icon first
    const next: SidebarMode = s.sidebarMode === 'hidden' ? 'icon' : s.sidebarMode === 'icon' ? 'hidden' : 'icon'
    try { localStorage.setItem(SIDEBAR_MODE_KEY, next) } catch { /* noop */ }
    return { sidebarMode: next, sidebarExpanded: next !== 'hidden' }
  }),
  setSidebarMode: (mode) => {
    try { localStorage.setItem(SIDEBAR_MODE_KEY, mode) } catch { /* noop */ }
    set({ sidebarMode: mode, sidebarExpanded: mode !== 'hidden' })
  },
  toggleRightPanel: () => set(s => ({ rightPanelOpen: !s.rightPanelOpen })),
  openRightPanel: () => set({ rightPanelOpen: true }),
  setSelectedComponent: (c) => { navigationChanged(); set(s => ({
    selectedComponent: c,
    activeSection: sectionForComponent(c?.type) ?? s.activeSection,
    // P30 (B10): an edit request belongs to one component; moving the
    // selection anywhere else drops it.
    propertiesEditRequest: s.propertiesEditRequest && c
      && c.type === s.propertiesEditRequest.type && c.name === s.propertiesEditRequest.name
      ? s.propertiesEditRequest : null,
  })) },
  setHighlightedComponent: (c) => set({ highlightedComponent: c }),
  setProjectName: (name) => {
    try { localStorage.setItem(PROJECT_NAME_KEY, name) } catch { /* noop */ }
    document.title = name + ' — GridSpine'
    set({ projectName: name })
  },
  setBottomPanelHeight: (h) => set({ bottomPanelHeight: h }),
  setResultsOverlay: (v) => {
    try { localStorage.setItem(RESULTS_OVERLAY_KEY, v ? 'true' : 'false') } catch { /* noop */ }
    set({ resultsOverlayEnabled: v })
  },
  setResultSource: (s) => { navigationChanged(); set(state => {
    const v: 'lopf' | 'ac_pf' = s === 'ac_pf' ? 'ac_pf' : 'lopf'
    // Per-project (B8): write the active project's entry alongside the
    // top-level mirror so a later instant switch restores the right source.
    const byProject = state.currentProject
      ? { ...state.resultSourceByProject, [state.currentProject]: v }
      : state.resultSourceByProject
    return { resultSource: v, resultSourceByProject: byProject, resultsHighlight: null }
  }) },
  setFlowOverlayKind: (k) => set({ flowOverlayKind: k === 'q' ? 'q' : 'p' }),
  setResultsSnapshotIdx: (i) => set({ resultsSnapshotIdx: Math.max(0, Math.floor(i)) }),
  setCreationItem: (item) => set({ creationItem: item }),
  setPendingNodePosition: (p) => set({ pendingNodePosition: p }),
  setCanvasMode: (mode) => set({ canvasMode: mode }),
  setCanvasView: (view) => {
    navigationChanged()
    try { localStorage.setItem(CANVAS_VIEW_KEY, view) } catch { /* noop */ }
    set({ canvasView: view })
  },
  setSiteDrawMode: (m) => set({ siteDrawMode: m }),
  setSiteDraft: (d) => set({ siteDraft: d }),
  setActiveSiteId: (id) => set({ activeSiteId: id }),
  sitePart: 'map',
  setSitePart: (p) => set({ sitePart: p }),
  sitePartSelection: null,
  setSitePartSelection: (sel) => set({ sitePartSelection: sel }),
  siteAnchorRequest: false,
  pocXrRequest: false,
  requestPocXr: () => set({ pocXrRequest: true }),
  clearPocXrRequest: () => set({ pocXrRequest: false }),
  requestSiteAnchor: () => set({ siteAnchorRequest: true }),
  clearSiteAnchorRequest: () => set({ siteAnchorRequest: false }),
  siteDrawRequest: false,
  siteDrawCenter: null,
  requestSiteDraw: (center) => set({ siteDrawRequest: true, siteDrawCenter: center }),
  clearSiteDrawRequest: () => set({ siteDrawRequest: false }),
  clearSiteDrawCenter: () => set({ siteDrawCenter: null }),
  setSiteSizing: (m) => set({ siteSizing: m }),
  setSitePeriod: (y) => set({ sitePeriod: y }),
  setSlidePanel: (requested) => {
    navigationChanged()
    // Profile Studio is Expert-only (RP-Q4). Guided has no full-screen Time
    // Series: a request for the panel opens the section's Time Series drawer on
    // the hub design, the same place `openTimeSeriesFor` opens in Guided.
    if (requested === 'profiles' && get().uiMode !== 'expert') {
      set({ activeSlidePanel: 'hubDesign', activeSection: 'profiles',
        fieldDrawer: { section: 'profiles', panel: 'timeseries', component: null, entity: null, field: null } })
      return
    }
    // Reports live in Results › Hand-off › Reports (R6): there is no separate Reports panel.
    if (requested === 'reports') {
      set({ activeSlidePanel: 'results', activeSection: PANEL_SECTION.results, resultsTabRequest: 'reports', resultsSectionRequest: null })
      return
    }
    const p = requested
    const section = p ? PANEL_SECTION[p] : undefined
    set(section ? { activeSlidePanel: p, activeSection: section } : { activeSlidePanel: p })
  },
  setAssistantDockOpen: (open) => {
    persistAssistantDockOpen(open)
    set({ assistantDockOpen: open })
  },
  setAssistantDockOpenTransient: (open) => set({ assistantDockOpen: open }),
  setAssistantDockPinned: (pinned) => {
    try { localStorage.setItem(ASSISTANT_DOCK_PIN_KEY, pinned ? 'pinned' : 'unpinned') } catch { /* noop */ }
    set({ assistantDockPinned: pinned })
  },
  setAssistantEntry: (entry) => set({ assistantEntry: entry }),
  toggleAssistantDock: () => set(s => {
    const next = !s.assistantDockOpen
    persistAssistantDockOpen(next)
    return { assistantDockOpen: next }
  }),
  setProjectSwitchInProgress: (v) => set(s => {
    // A counter under the boolean (gate note 8). A test or caller that set
    // the boolean directly (depth 0) still gets `false` from a finish.
    const depth = Math.max(0, (s.projectSwitchDepth ?? 0) + (v ? 1 : -1))
    return { projectSwitchDepth: depth, projectSwitchInProgress: depth > 0 }
  }),
  setProjectMismatch: (v) => set({ projectMismatch: v }),
  setCompareRailOpen: (v) => {
    try { localStorage.setItem(COMPARE_RAIL_KEY, v ? 'true' : 'false') } catch { /* noop */ }
    set({ compareRailOpen: v })
  },
  // The store holds the width the user ASKED for, written by exactly one
  // thing — a real drag on the dock's handle — and persisted. Nothing else
  // may touch it. What renders is that width constrained to what currently
  // fits, recomputed from a measurement and never stored: writing the
  // constraint back is what silently rewrote the compare rail's 700px
  // preference to 461 the first time a panel opened beside it.
  setAssistantDockWidth: (px: number) => {
    const w = Math.max(DOCK_MIN_W, Math.round(px))
    try { localStorage.setItem(ASSISTANT_DOCK_WIDTH_KEY, String(w)) } catch { /* noop */ }
    set({ assistantDockWidth: w })
  },
  constrainDockWidth: (desired: number, available: number) =>
    Math.max(DOCK_MIN_W, Math.min(desired, available - DOCK_MIN_W)),
  readStoredDockOpen: () => storedAssistantDockOpen(),
  toggleAssistantSpeak: () => set(s => {
    const next = !s.assistantSpeakEnabled
    try { localStorage.setItem(ASSISTANT_SPEAK_KEY, next ? 'on' : 'off') } catch { /* noop */ }
    return { assistantSpeakEnabled: next }
  }),
  toggleCompareRail: () => set(s => {
    const next = !s.compareRailOpen
    try { localStorage.setItem(COMPARE_RAIL_KEY, next ? 'true' : 'false') } catch { /* noop */ }
    return { compareRailOpen: next }
  }),
  setCompareRailWidth: (px) => {
    const w = Math.max(RAIL_MIN_W, Math.round(px))
    try { localStorage.setItem(COMPARE_RAIL_WIDTH_KEY, String(w)) } catch { /* noop */ }
    set({ compareRailWidth: w })
  },
  requestBottomTab: (tab) => set({ bottomTabRequest: tab }),
  clearBottomTabRequest: () => set({ bottomTabRequest: null }),
  // A request without a section drops any section still pending, so an
  // older section never applies to a later tab.
  requestResultsTab: (tab, section) => {
    navigationChanged(); set({ resultsTabRequest: tab, resultsSectionRequest: section ?? null })
  },
  clearResultsTabRequest: () => set({ resultsTabRequest: null }),
  clearResultsSectionRequest: () => set({ resultsSectionRequest: null }),
  requestResultsWindow: (window) => set({ resultsWindowRequest: window }),
  clearResultsWindowRequest: () => set({ resultsWindowRequest: null }),
  requestResultsView: (request) => set({ resultsViewRequest: request }),
  clearResultsViewRequest: () => set({ resultsViewRequest: null }),
  setResultsHighlight: (highlight) => set({ resultsHighlight: highlight }),
  setScenariosHighlight: (ids) => set({ scenariosHighlight: ids }),
  requestEconomicsTab: (tab) => set({ economicsTabRequest: tab }),
  clearEconomicsTabRequest: () => set({ economicsTabRequest: null }),
  requestSolverBlock: (block) => set({ solverBlockRequest: block }),
  clearSolverBlockRequest: () => set({ solverBlockRequest: null }),
  requestGridCodeScroll: () => set({ gridCodeScrollRequest: true }),
  requestTerminalValueScroll: () => set({ terminalValueScrollRequest: true }),
  clearTerminalValueScrollRequest: () => set({ terminalValueScrollRequest: false }),
  clearGridCodeScrollRequest: () => set({ gridCodeScrollRequest: false }),
  requestRunBlockScroll: () => set({ runBlockScrollRequest: true }),
  clearRunBlockScrollRequest: () => set({ runBlockScrollRequest: false }),
  requestGridReadiness: () => set({ gridReadinessRequest: true }),
  clearGridReadinessRequest: () => set({ gridReadinessRequest: false }),
  focusTimeSeries: (type, name, opts) => set({
    timeSeriesFocus: { type, name, ...opts }, activeSlidePanel: 'timeseries', activeSection: 'profiles',
  }),
  clearTimeSeriesFocus: () => set({ timeSeriesFocus: null }),
  focusLibraryItem: (focus) => set({ libraryFocus: focus }),
  clearLibraryFocus: () => set({ libraryFocus: null }),
  startContractFrom: (start) => set({ contractStart: start }),
  clearContractStart: () => set({ contractStart: null }),
  requestRunSolve: () => set(s => ({ runSolveRequest: s.runSolveRequest + 1, runSolveDispatch: false, runSolveProject: false })),
  requestDispatchSolve: () => set(s => ({ runSolveRequest: s.runSolveRequest + 1, runSolveDispatch: true, runSolveProject: false })),
  requestProjectRun: () => set(s => ({ runSolveRequest: s.runSolveRequest + 1, runSolveDispatch: false, runSolveProject: true })),
  requestSettingsSection: (section) => set({ settingsSectionRequest: section }),
  clearSettingsSectionRequest: () => set({ settingsSectionRequest: null }),
  requestPanelSection: (panel, section) => set({ panelSectionRequest: { panel, section } }),
  clearPanelSectionRequest: () => set({ panelSectionRequest: null }),
  requestReportGenerate: () => set({ reportGenerateRequest: true }),
  clearReportGenerateRequest: () => set({ reportGenerateRequest: false }),
  requestPropertiesEdit: (c) => set({ propertiesEditRequest: c }),
  clearPropertiesEditRequest: () => set({ propertiesEditRequest: null }),
  requestEhReport: () => set({ ehReportRequest: true }),
  clearEhReportRequest: () => set({ ehReportRequest: false }),
  requestAssetDetail: (req) => { navigationChanged(); set({
    assetDetailRequest: req,
    selectedComponent: { type: req.componentClass, name: req.name },
    // P30 gate S-2: the selection moved, so a pending edit request goes.
    propertiesEditRequest: null,
    activeSlidePanel: 'results',
    resultsTabRequest: 'asset',
  }) },
  clearAssetDetailRequest: () => set({ assetDetailRequest: null }),
  requestRunResult: (req) => { navigationChanged(); set({
    discussedRun: req,
    // AA 33: a pending Energy flow / Load shape view belongs to the old run.
    resultsViewRequest: null,
    activeSlidePanel: 'results',
    ...(req.resultsTab ? { resultsTabRequest: req.resultsTab } : {}),
  }) },
  clearDiscussedRun: () => { navigationChanged(); set({ discussedRun: null, resultsViewRequest: null }) },
  requestCompareNav: (nav) => { navigationChanged(); set({ compareNavRequest: nav }) },
  clearCompareNavRequest: () => set({ compareNavRequest: null }),
  requestIoModal: (tab, format) => set({ ioModalRequest: tab, ioModalFormat: format ?? null }),
  clearIoModalRequest: () => set({ ioModalRequest: null, ioModalFormat: null }),
  requestWorkbookImport: (file) => set(s => ({ workbookImportRequest: { file: file ?? null, id: (s.workbookImportRequest?.id ?? 0) + 1 } })),
  clearWorkbookImportRequest: () => set({ workbookImportRequest: null }),
  requestModelImport: (files) => set(s => ({ modelImportRequest: { files, id: (s.modelImportRequest?.id ?? 0) + 1 } })),
  clearModelImportRequest: () => set({ modelImportRequest: null, modelImportAskSha: null }),
  setModelImportAskSha: (sha) => set({ modelImportAskSha: sha }),
  setUnsavedNetwork: (name) => set({ unsavedNetwork: name }),
  setLockState: (s) => set((state) => {
    const { readOnly, reason } = effectiveLockState(s.readOnly, state.solvingReadOnly, state.viewerReadOnly)
    return {
      lockReadOnly: s.readOnly,
      lockHolderEmail: s.holderEmail,
      readOnly,
      readOnlyReason: reason,
    }
  }),
  setProjectAccess: (a) => set((state) => {
    const viewer = a.my_access === 'view'
    const { readOnly, reason } = effectiveLockState(state.lockReadOnly, state.solvingReadOnly, viewer)
    return {
      viewerReadOnly: viewer,
      ownerEmail: a.owner_email ?? null,
      canManageMembers: a.can_manage_members === true,
      readOnly,
      readOnlyReason: reason,
    }
  }),
  setSolvingReadOnly: (solving) => set((state) => {
    const { readOnly, reason } = effectiveLockState(state.lockReadOnly, solving, state.viewerReadOnly)
    return { solvingReadOnly: solving, readOnly, readOnlyReason: reason }
  }),
  setCurrentProject: (name, preferredId) => {
    navigationChanged()
    // The header, tab title and export file names follow the open project. A closed
    // project's name never stays; a caller with a name of its own sets it after this.
    const shown = name ?? (get().currentProject ? 'Untitled' : null)
    if (shown) get().setProjectName(shown)
    try {
      if (name) {
        localStorage.setItem(CURRENT_PROJECT_KEY, name)
        localStorage.setItem(LAST_PROJECT_ID_KEY, preferredId ?? name)
      } else {
        localStorage.removeItem(CURRENT_PROJECT_KEY)
      }
    } catch { /* noop */ }
    set(s => {
      // Clear selection on every project switch — the previous project's
      // selected/highlighted component names mean nothing in project B
      // (they may not exist, or worse, may resolve to a DIFFERENT asset
      // that happens to share the name). The PropertiesPanel auto-opens
      // when `selectedComponent` is set; surviving across switches would
      // surface a stale slide-out for an asset the user didn't pick.
      // assetDetailRequest is structurally the same hazard (componentClass +
      // name, resolved against whichever project's asset list happens to be
      // loaded when AssetDetail's effect consumes it) — clear it alongside
      // the other two so a request left pending across a project switch
      // can't silently apply project A's category/mode/metrics to a
      // same-named asset in project B.
      const patch: Partial<UIStore> = {
        currentProject: name,
        saveHeldForResults: false,
        // A project is open: the imported network was saved into one, or replaced by it.
        ...(name ? { unsavedNetwork: null } : {}),
        // The section this project was left in (design §7), else none.
        activeSection: readActiveSection(name),
        fieldDrawer: null,
        selectedComponent: null,
        highlightedComponent: null,
        assetDetailRequest: null,
        // Issue 06 — discussed run ids are project-scoped; drop on switch.
        discussedRun: null,
        // AA 33: a pending Energy flow / Load shape view is the old project's.
        resultsViewRequest: null,
        resultsHighlight: null,
        scenariosHighlight: null,
        // P30 gate S-2: the same hazard for a pending Edit request — it must
        // not open project B's same-named bus in Edit.
        propertiesEditRequest: null,
        // Per-project result-source (B8): restore the new project's choice so
        // an instant switch lands on the source the user last picked there.
        // Defaults to 'lopf' for a never-visited / fresh project.
        resultSource: name ? (s.resultSourceByProject[name] ?? 'lopf') : 'lopf',
        // The 3D site view is per project too: restore the new project's
        // remembered site and drop any boundary being drawn for the old
        // one (a draft panel left open would otherwise create A's site in B).
        activeSiteId: readActiveSite(name),
        siteDrawMode: 'idle',
        siteDraft: [],
        // Optimised sizes are opted into per project, not carried over.
        siteSizing: 'installed',
        sitePeriod: null,
      }
      if (name) patch.lastProjectId = preferredId ?? name
      if (name && !s.openTabs.some(t => t.name === name)) {
        const nextTabs = [...s.openTabs, { name, lastInteractedAt: Date.now() }]
        persistOpenTabs(nextTabs)
        patch.openTabs = nextTabs
      }
      if (name) {
        // Move-to-front recents update. Dedupe by stripping any existing
        // entry first so the active project is always at index 0.
        const nextRecents = [name, ...s.recents.filter(r => r !== name)].slice(0, RECENTS_MAX)
        persistRecents(nextRecents)
        patch.recents = nextRecents
      }
      return patch
    })
  },
  setLastProjectId: (id) => {
    try {
      if (id) localStorage.setItem(LAST_PROJECT_ID_KEY, id)
      else localStorage.removeItem(LAST_PROJECT_ID_KEY)
    } catch { /* noop */ }
    set({ lastProjectId: id })
  },
  setAutosaveEnabled: (v) => {
    try { localStorage.setItem(AUTOSAVE_KEY, String(v)) } catch { /* noop */ }
    set({ autosaveEnabled: v })
  },
  addTab: (name) => set(s => {
    if (s.openTabs.some(t => t.name === name)) return s
    const next = [...s.openTabs, { name, lastInteractedAt: Date.now() }]
    persistOpenTabs(next)
    return { openTabs: next }
  }),
  closeTab: (name) => set(s => {
    const next = s.openTabs.filter(t => t.name !== name)
    persistOpenTabs(next)
    return { openTabs: next }
  }),
  renameTab: (oldName, newName) => set(s => {
    const next = s.openTabs.map(t => t.name === oldName ? { ...t, name: newName } : t)
    persistOpenTabs(next)
    return { openTabs: next }
  }),
  touchTab: (name) => set(s => {
    let changed = false
    const next = s.openTabs.map(t => {
      if (t.name === name) { changed = true; return { ...t, lastInteractedAt: Date.now() } }
      return t
    })
    if (!changed) return s
    persistOpenTabs(next)
    return { openTabs: next }
  }),
  renameProject: (oldName, newName) => { useDesignGoalStore.getState().rename(oldName, newName); set(s => {
    const wasCurrent = s.currentProject === oldName
    const nextLastProjectId = s.lastProjectId === oldName ? newName : s.lastProjectId
    // openTabs / recents — substitute the name in-place to preserve order
    // (and the tab's LRU timestamp).
    const nextTabs = s.openTabs.map(t => t.name === oldName ? { ...t, name: newName } : t)
    const nextRecents = s.recents.map(r => r === oldName ? newName : r)
    // lastSavedByProject — move the timestamp from old key to new key.
    const nextLastSaved: LastSavedMap = {}
    for (const [k, v] of Object.entries(s.lastSavedByProject)) {
      nextLastSaved[k === oldName ? newName : k] = v
    }
    // resultSourceByProject (B8) — re-key the per-project result source too so
    // the renamed project keeps its lopf/ac_pf choice (in-memory only).
    const nextResultSource: Record<string, 'lopf' | 'ac_pf'> = {}
    for (const [k, v] of Object.entries(s.resultSourceByProject)) {
      nextResultSource[k === oldName ? newName : k] = v
    }
    // Persist whichever sub-stores actually changed. Skip a localStorage
    // write if the entry was already absent (saves a no-op write).
    if (wasCurrent) {
      try { localStorage.setItem(CURRENT_PROJECT_KEY, newName) } catch { /* noop */ }
    }
    if (nextLastProjectId !== s.lastProjectId) {
      try {
        if (nextLastProjectId) localStorage.setItem(LAST_PROJECT_ID_KEY, nextLastProjectId)
        else localStorage.removeItem(LAST_PROJECT_ID_KEY)
      } catch { /* noop */ }
    }
    persistOpenTabs(nextTabs)
    persistRecents(nextRecents)
    persistLastSaved(nextLastSaved)
    return {
      currentProject: wasCurrent ? newName : s.currentProject,
      lastProjectId: nextLastProjectId,
      ...(wasCurrent ? { projectRename: { from: oldName, to: newName } } : {}),
      openTabs: nextTabs,
      recents: nextRecents,
      lastSavedByProject: nextLastSaved,
      resultSourceByProject: nextResultSource,
      // Window title is driven by `projectName` (separate from currentProject);
      // refresh it too so the document title updates immediately.
      projectName: wasCurrent ? newName : s.projectName,
    }
  }) },
  markProjectSaved: (name, iso) => set(s => {
    const stamp = iso ?? new Date().toISOString()
    // Don't overwrite a newer in-memory stamp with an older backend value —
    // seeding from the projects list must never roll back a fresh save.
    const existing = s.lastSavedByProject[name]
    if (iso && existing && Date.parse(existing) > Date.parse(iso)) return s
    const nextMap = { ...s.lastSavedByProject, [name]: stamp }
    // Trim to recents so we don't accumulate timestamps for forever-deleted
    // projects. The active project is included automatically because it's
    // pinned to recents[0] by setCurrentProject.
    const allowed = new Set([...s.recents, name])
    const trimmed: LastSavedMap = {}
    for (const k of Object.keys(nextMap)) {
      if (allowed.has(k)) trimmed[k] = nextMap[k]
    }
    persistLastSaved(trimmed)
    // An ISO stamp only seeds the time from the projects list; it is no save.
    return { lastSavedByProject: trimmed, ...(!iso && name === s.currentProject ? { saveHeldForResults: false } : {}) }
  }),
  noteSaveHeldForResults: (name) => set(s => name === s.currentProject ? { saveHeldForResults: true } : {}),
  pruneRecents: (validNames) => set(s => {
    const valid = new Set(validNames)
    const next = s.recents.filter(r => valid.has(r))
    if (next.length === s.recents.length) return s
    persistRecents(next)
    return { recents: next }
  }),
  setPaletteMode: (m) => set({ paletteMode: m }),
  setShortcutsOpen: (open) => set({ shortcutsOpen: open }),
}))

// ── P28 C10 (deferred spec 2026-09-28 §3.3): multi-tab mode choice ──────────
// A `storage` event carries another tab's write (never this tab's own). When
// the other tab's user CHOSE a mode (the explicit flag is set in storage) and
// this tab has made no choice of its own, adopt it — explicitly, through
// setUiMode, so §3.7 pruning applies as for any switch. An implicit change
// elsewhere (a G4 flip, a first-run default) is ignored: it is that tab's
// default, not the user's choice. An explicit choice made here is kept.
function onUiModeStorage(e: StorageEvent): void {
  if (e.key !== UI_MODE_KEY && e.key !== UI_MODE_EXPLICIT_KEY) return
  const s = useUIStore.getState()
  if (s.uiModeExplicit || !readUiModeExplicit()) return
  const stored = readUiMode()
  if (stored) s.setUiMode(stored, { explicit: true })
}
if (typeof window !== 'undefined') {
  // One listener per window: a module re-evaluated by HMR (or a test's
  // `vi.resetModules()`) replaces the previous one instead of stacking.
  const w = window as unknown as { __uiModeStorageListener?: (e: StorageEvent) => void }
  if (w.__uiModeStorageListener) window.removeEventListener('storage', w.__uiModeStorageListener)
  w.__uiModeStorageListener = onUiModeStorage
  window.addEventListener('storage', onUiModeStorage)
}

// Remember the section per project (design §7). A project switch restores the
// new project's own section in the same update, so this writes it back
// unchanged; a rename carries the section to the new name.
useUIStore.subscribe((s, prev) => {
  if (s.activeSection === prev.activeSection && s.currentProject === prev.currentProject) return
  writeActiveSection(s.currentProject, s.activeSection)
})
