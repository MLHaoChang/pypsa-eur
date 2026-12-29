import { Play, Zap, Search, Loader, PanelRightClose, PanelRightOpen, Undo2, Save, Check, Command, LayoutGrid } from 'lucide-react'
import { useOpenProjectIsStudy, useOpenProjectKindPending } from '../hooks/useOpenProjectKind'
import { useBundleRunActive, BUNDLE_RUN_WORD, BUNDLE_RUN_BLOCKED } from '../api/useBundleRunActive'
import { useQuery, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { useSimulationStore, appLog } from '../store/simulationStore'
import { networkApi } from '../api/network'
import { simulationApi, resultsApi, createLogStream, LIVE_LOG_ENDED } from '../api/simulation'
import { projectsApi } from '../api/projects'
import { downloadProjectBundle, saveProjectQuietly, type BundleSaveResult } from '../utils/projectActions'
import { useSolveQueue, useEnqueueSolve, useAbortJob, activeJobForProject } from '../hooks/useSolveQueue'
import { isActive as isActiveJob } from '../api/solveQueue'
import { useProjectRun } from '../hooks/useProjectRun'
import { useHubStudy } from '../pages/hubDesign/useHubData'
import { STUDY_RUNNING_WORD, finishedStudyLabel } from '../utils/runStatus'
import { RunsIndicator } from '../components/runStatus/RunsIndicator'
import { nk } from '../utils/queryKeys'
import { objectiveFigure, objectiveName } from '../pages/results/costBasis'
import { useStudyAbort, STUDY_ABORT_TITLE } from '../hooks/useStudyAbort'
import { useState, useRef, useEffect, useCallback, useMemo } from 'react'
import { useUIStore, type UiMode } from '../store/uiStore'
import ShareButton from './ShareButton'
import { UI_MODE_TITLES, uiModeToast } from '../utils/uiMode'
import { formatApiDetail } from '../api/client'
import { NOT_SAVED_FOR_RESULTS, StoredResultsDialog, storedResultsQuestion, type StoredResultsQuestion } from '../components/StoredResultsDialog'
import { mismatchSentence } from '../utils/projectMismatch'
import { evaluateMutation, readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../utils/mutationGuard'
import { useAuthMode } from '../auth/AuthModeProvider'
import UserMenu from './UserMenu'
import SettingsButton from './SettingsButton'
import type { Bus, FailureInfo, Generator, Line, Link, Load, StorageUnit } from '../api/types'
import toast from 'react-hot-toast'
import { flushPendingEdgeDeletes } from '../utils/pendingEdgeDeletes'
import DecisionRunWatcher from '../pages/decision/DecisionRunWatcher'
import { flushPendingSitesToServer } from '../site3d/sitesStore'
import { flushPendingMapLayoutToServer } from '../pages/mapLayoutStore'
import { useRunGate } from '../hooks/useRunGate'
import { useVerdictStudyEntry } from '../hooks/useVerdictStudyEntry'
import { useGoalStudy } from '../pages/hubDesign/useGoalStudy'
import { NOT_THE_DESIGN } from '../pages/hubDesign/runWords'
import { RULES_CHANGED_SENTENCE, useOnlyRulesChanged } from '../hooks/useOnlyRulesChanged'
import { staleKindsSentence, uncheckedKindsSentence, useStaleRunKinds, useUncheckedReason, useUncheckedRunKinds } from '../hooks/useStaleRunKinds'
import { openFlowTarget, openSectionInExpert, openThreeFutures } from './flowNavigation'
import { componentLabel } from '../utils/componentLabels'
import { signFirstEuro } from '../utils/format'

// ── Status indicators ──────────────────────────────────────────────────────────
const STATUS_DOT: Record<string, string> = {
  idle: 'bg-muted', running: 'bg-warn animate-pulse',
  completed: 'bg-success', aborted: 'bg-muted', failed: 'bg-danger',
}
const STATUS_LABEL: Record<string, string> = {
  idle: 'Idle', running: 'Running…', completed: 'Optimal', aborted: 'Aborted', failed: 'Failed',
}

/** €1.24 M · €830 k · €12 — the solve toast's objective, compact. */
export function formatObjective(v: number | null | undefined): string | null {
  if (v == null || !Number.isFinite(v)) return null
  const a = Math.abs(v)
  if (a >= 1e9) return signFirstEuro(v, `${(a / 1e9).toFixed(2)} bn`)
  if (a >= 1e6) return signFirstEuro(v, `${(a / 1e6).toFixed(2)} M`)
  if (a >= 1e3) return signFirstEuro(v, `${(a / 1e3).toFixed(0)} k`)
  return signFirstEuro(v, a.toFixed(0))
}

/** The solve toast's figure (template-e2e 18): the status bar's figure in its notation, and in Expert its
 *  name and basis in the status bar's words. The basis is read from the solve's own record once it has been
 *  fetched after this toast opened, never a cached earlier solve's (#1183); until then the bare figure.
 *  Guided shows the bare figure: "LP objective" is an Expert word. */
export function SolvedObjective({ project, objective }: { project: string | null; objective: number | null | undefined }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  const figure = objectiveFigure(objective)
  const [openedAt] = useState(() => Date.now())
  const { data: status, dataUpdatedAt } = useQuery({
    queryKey: nk(project, 'simulationStatus'),
    queryFn: simulationApi.getStatus,
    enabled: !!project && figure != null && expert,
  })
  if (figure == null) return <span>Solved</span>
  const read = expert && status?.objective_basis != null && dataUpdatedAt >= openedAt ? status : null
  if (read == null) return <span>Solved · {figure}</span>
  const discounted = read.objective_discounted_to != null ? ` (discounted to ${read.objective_discounted_to})` : ''
  return <span>Solved · {objectiveName(read)}: {figure}{discounted}</span>
}

/** Open Results after a solve, on its Summary (the answer first; the Summary
 *  hands on to Reports and Export). */
function openResultsAfterSolve() {
  useUIStore.getState().setSlidePanel('results')
}

// ── Search types ───────────────────────────────────────────────────────────────
type ResultType = 'Bus' | 'Line' | 'Generator' | 'StorageUnit' | 'Load' | 'Link'
interface SearchResult { type: ResultType; name: string; busName?: string }

const TAB_FOR_TYPE: Record<ResultType, string> = {
  Bus: 'Buses', Line: 'Lines', Generator: 'Generators',
  StorageUnit: 'Storage', Load: 'Loads', Link: 'Links',
}

function TypeIcon({ type }: { type: ResultType }) {
  const s = 13
  if (type === 'Bus') return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="none">
      <circle cx="10" cy="10" r="7" stroke="currentColor" strokeWidth="2" />
      <circle cx="10" cy="10" r="2.5" fill="currentColor" />
    </svg>
  )
  if (type === 'Line') return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <line x1="2" y1="10" x2="18" y2="10" />
      <line x1="6" y1="7" x2="6" y2="13" />
      <line x1="10" y1="7" x2="10" y2="13" />
      <line x1="14" y1="7" x2="14" y2="13" />
    </svg>
  )
  if (type === 'Generator') return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="currentColor">
      <path d="M10 2L12 8H18L13.5 11.5L15.5 18L10 14.5L4.5 18L6.5 11.5L2 8H8Z" />
    </svg>
  )
  if (type === 'StorageUnit') return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="3" y="6" width="14" height="10" rx="2" />
      <path d="M7 6V4M13 6V4" strokeLinecap="round" />
      <path d="M7 12L9 10L11 12L13 10" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
  if (type === 'Load') return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M10 3L17 14H3Z" strokeLinejoin="round" />
      <line x1="10" y1="14" x2="10" y2="17" strokeLinecap="round" />
    </svg>
  )
  return (
    <svg width={s} height={s} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <circle cx="4" cy="10" r="2.5" />
      <circle cx="16" cy="10" r="2.5" />
      <line x1="6.5" y1="10" x2="13.5" y2="10" strokeDasharray="2 2" />
    </svg>
  )
}

// ── AppHeader ──────────────────────────────────────────────────────────────────
/** What an undo refreshes: the network reads, and the data-centre set-up (PUE, critical share, backup mode,
 *  architecture), which an undo step restores in the project's marker. */
export function invalidateAfterUndo(qc: QueryClient, keys: readonly string[], project: string | null): void {
  keys.forEach(k => qc.invalidateQueries({ queryKey: nk(project, k) }))
  qc.invalidateQueries({ queryKey: nk(project, 'adequacy', 'eh_template') })
}

/** The undo mutation's error copy, or `null` to say nothing.
 *
 * A 409 here is a structured refusal the axios interceptor has already
 * toasted in the words the backend chose — "a sequential-MC study is
 * running", say (whole-branch review, M10). Adding "Nothing to undo" on top
 * of it says something false and says it second. Everything else is the
 * plain empty-stack case, which has no server sentence of its own.
 *
 * Exported as a pure function so the rule is testable without mounting the
 * whole header (IEEE 39-bus review, N-f: M10 shipped without a test).
 */
export function undoErrorMessage(e: unknown): string | null {
  const status = (e as { response?: { status?: number } })?.response?.status
  return status === 409 ? null : 'Nothing to undo'
}

/** What an undo did, and what else went with it (the settings about units that are gone, by name). */
export function announceUndo(data: { remaining: number; notes?: string[] }) {
  toast.success(`Undone · ${data.remaining} step${data.remaining !== 1 ? 's' : ''} left`)
  if (data.notes?.length) toast(data.notes.join(' '), { duration: 12_000 })
}

export default function AppHeader() {
  const { status, setStatus, clearLog, appendLog } = useSimulationStore()
  const uiMode = useUIStore(s => s.uiMode)
  const {
    projectName, setProjectName,
    rightPanelOpen, toggleRightPanel, openRightPanel,
    setSelectedComponent, setHighlightedComponent,
    requestBottomTab,
    currentProject, setCurrentProject, addTab, markProjectSaved,
    renameProject: renameProjectInStore,
    setPaletteMode,
    readOnly,
    readOnlyReason,
  } = useUIStore()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  // Hook, not the raw module flag from auth/config: that export is a plain
  // mutable binding, so reading it during render never re-renders when
  // /api/health flips the mode.
  const { authEnabled } = useAuthMode()

  // Platform-correct modifier label for the command-palette hint chip.
  // App.tsx binds both Ctrl+K and Cmd+K; we just display the right one.
  const cmdKey = useMemo(
    () => (typeof navigator !== 'undefined'
      && /Mac|iPhone|iPad|iPod/.test(navigator.platform) ? '⌘' : 'Ctrl'),
    [],
  )

  // ── Project name editing ───────────────────────────────────────────────────
  const [editingName, setEditingName] = useState(false)
  const [nameInput, setNameInput] = useState(projectName)
  const nameRef = useRef<HTMLInputElement>(null)

  useEffect(() => { document.title = projectName + ' — PyPSA Studio' }, [projectName])

  // commitName has two paths:
  //   • Active project loaded (currentProject is set) → call the rename
  //     endpoint so the on-disk directory is moved, metadata + child
  //     scenarios are reparented, and the in-memory n.name stays in sync.
  //     A failed rename rolls the input back to projectName so the user
  //     doesn't lose context.
  //   • No active project (e.g. fresh workspace, the user is just typing a
  //     draft name to use on the next save) → keep the legacy behaviour and
  //     only update local state. The Save flow at line ~336 will use this
  //     value as the suggested directory name.
  const commitName = useCallback(() => {
    const trimmed = nameInput.trim().slice(0, 64)  // match backend's 64-char limit
    setEditingName(false)
    if (!trimmed || trimmed === projectName) return
    if (currentProject && currentProject === projectName) {
      // Read-only guard — renaming the active project is a mutation. Refuse
      // (and keep the old name) while another user holds the edit lock, or
      // while a queue job is solving this project.
      const verdict = evaluateMutation(readOnly, readOnlyReason)
      if (!verdict.allowed) {
        toast.error(verdict.blockedMessage!)
        setNameInput(projectName)
        return
      }
      // Active project — call backend. Cache invalidation + store sync are
      // handled in the .then/.catch so the UI stays consistent across
      // sidebar / OverviewPanel / Compare scenarios picker.
      projectsApi.rename(currentProject, trimmed)
        .then(() => {
          renameProjectInStore(currentProject, trimmed)
          queryClient.invalidateQueries({ queryKey: ['projects'] })
          queryClient.invalidateQueries({ queryKey: ['compare-state', currentProject] })
          queryClient.invalidateQueries({ queryKey: ['results-summary', currentProject] })
          queryClient.invalidateQueries({ queryKey: nk(currentProject, 'meta') })
          queryClient.invalidateQueries({ queryKey: ['changelog'] })
          toast.success(`Renamed to “${trimmed}”`)
        })
        .catch((e: { response?: { data?: { detail?: unknown } }; message?: string }) => {
          const detail = e.response?.data?.detail
          toast.error(typeof detail === 'string' ? detail : (e.message || 'Rename failed'))
          // Roll the displayed name back so the user can see what was kept.
          setProjectName(projectName)
        })
      // Optimistic UI: render the new name immediately. Rolled back on error.
      setProjectName(trimmed)
    } else {
      // Draft / unsaved — legacy behaviour.
      setProjectName(trimmed)
    }
  }, [nameInput, projectName, currentProject, readOnly, readOnlyReason, setProjectName, renameProjectInStore, queryClient])

  const startEditName = useCallback(() => {
    // Don't open the inline editor for a locked (read-only) project — renaming
    // is a mutation. Silent here (no toast) because this also fires on focus;
    // commitName carries the explanatory toast for the keyboard/Enter path.
    if (readOnly && currentProject && currentProject === projectName) return
    setNameInput(projectName)
    setEditingName(true)
    // The button is about to unmount and the <input> ref is on a not-yet-
    // mounted element, so deferring is necessary. `.select()` alone doesn't
    // put focus on the input — chain `.focus()` first so the rename UX works
    // when triggered from outside (e.g. sidebar's project header card calling
    // .focus() on the button, which then unmounts).
    setTimeout(() => {
      nameRef.current?.focus()
      nameRef.current?.select()
    }, 0)
  }, [projectName, readOnly, currentProject])

  // ── Search ─────────────────────────────────────────────────────────────────
  const [searchVal, setSearchVal] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [selectedIdx, setSelectedIdx] = useState(-1)
  const searchRef = useRef<HTMLInputElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(searchVal), 200)
    return () => clearTimeout(t)
  }, [searchVal])

  useEffect(() => { setSelectedIdx(-1) }, [debouncedSearch])

  const searchActive = debouncedSearch.trim().length >= 2

  const { data: buses = [] }      = useQuery({ queryKey: nk(currentProject, 'buses'),         queryFn: networkApi.getBuses })
  const { data: lines = [] }      = useQuery({ queryKey: nk(currentProject, 'lines'),         queryFn: networkApi.getLines })
  const { data: generators = [] } = useQuery({ queryKey: nk(currentProject, 'generators'),    queryFn: networkApi.getGenerators })
  const { data: sus = [] }        = useQuery({ queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits })
  const { data: loads = [] }      = useQuery({ queryKey: nk(currentProject, 'loads'),         queryFn: networkApi.getLoads })
  const { data: links = [] }      = useQuery({ queryKey: nk(currentProject, 'links'),         queryFn: networkApi.getLinks })
  const { data: meta }            = useQuery({ queryKey: nk(currentProject, 'meta'),          queryFn: networkApi.getMeta, refetchInterval: 30000 })

  const searchResults = useMemo((): SearchResult[] => {
    if (!searchActive) return []
    const q = debouncedSearch.toLowerCase()
    const results: SearchResult[] = []
    ;(buses as Bus[]).filter(b => b.name.toLowerCase().includes(q))
      .forEach(b => results.push({ type: 'Bus', name: b.name }))
    ;(lines as Line[]).filter(l => l.name.toLowerCase().includes(q) || l.bus0?.toLowerCase().includes(q) || l.bus1?.toLowerCase().includes(q))
      .forEach(l => results.push({ type: 'Line', name: l.name, busName: l.bus0 }))
    ;(generators as Generator[]).filter(g => g.name.toLowerCase().includes(q) || g.bus?.toLowerCase().includes(q))
      .forEach(g => results.push({ type: 'Generator', name: g.name, busName: g.bus }))
    ;(sus as StorageUnit[]).filter(s => s.name.toLowerCase().includes(q) || s.bus?.toLowerCase().includes(q))
      .forEach(s => results.push({ type: 'StorageUnit', name: s.name, busName: s.bus }))
    ;(loads as Load[]).filter(l => l.name.toLowerCase().includes(q) || l.bus?.toLowerCase().includes(q))
      .forEach(l => results.push({ type: 'Load', name: l.name, busName: l.bus }))
    ;(links as Link[]).filter(l => l.name.toLowerCase().includes(q) || l.bus0?.toLowerCase().includes(q))
      .forEach(l => results.push({ type: 'Link', name: l.name, busName: l.bus0 }))
    return results.slice(0, 10)
  }, [searchActive, debouncedSearch, buses, lines, generators, sus, loads, links])

  const selectResult = useCallback((result: SearchResult) => {
    setSelectedComponent({ type: result.type, name: result.name })
    setHighlightedComponent({ type: result.type, name: result.name, busName: result.busName })
    requestBottomTab(TAB_FOR_TYPE[result.type])
    openRightPanel()
    setSearchVal('')
    setDebouncedSearch('')
  }, [setSelectedComponent, setHighlightedComponent, requestBottomTab, openRightPanel])

  const handleSearchKey = useCallback((e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setSelectedIdx(i => Math.min(i + 1, searchResults.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setSelectedIdx(i => Math.max(i - 1, 0)) }
    else if (e.key === 'Enter' && selectedIdx >= 0) selectResult(searchResults[selectedIdx])
    else if (e.key === 'Escape') { setSearchVal(''); setSelectedIdx(-1) }
  }, [searchResults, selectedIdx, selectResult])

  useEffect(() => {
    const closeSearch = () => {
      setSearchVal('')
      setDebouncedSearch('')
      setSelectedIdx(-1)
    }
    const onDown = (e: MouseEvent) => {
      // Bail if the click is inside the search input itself — user is still
      // interacting with it.
      if (searchRef.current?.contains(e.target as Node)) return
      // Bail if inside the dropdown — user is about to click a result.
      // The result's onClick clears the search on success.
      // When the dropdown isn't rendered yet (no results), `dropdownRef.current`
      // is null and we fall through to the clear.
      if (dropdownRef.current?.contains(e.target as Node)) return
      // Outside click — clear synchronously so the dropdown unmounts on the
      // same frame as the click (skips the 200 ms debounce window).
      closeSearch()
    }
    // CAPTURE PHASE (`true` as the third arg). The bubble-phase pattern fails
    // when descendant handlers (React Flow's pane, the ProjectTabs strip,
    // Leaflet's panes, etc.) call `e.stopPropagation()` on mousedown — the
    // document-level listener never sees the event. Capture-phase listeners
    // fire FIRST, before any descendant has a chance to stop propagation, so
    // this guarantees the close-on-outside behaviour regardless of who
    // captures the event downstream.
    const onKey = (e: KeyboardEvent) => {
      // Global Escape — works even when focus has moved off the input
      // (e.g. user tabbed away but the dropdown is still on screen because
      // the debounced search hasn't cleared yet, or the focus was stolen
      // by a click on another element that doesn't process Escape).
      //
      // Guarded against editable elements, the same test App.tsx:485 uses.
      // This listener is CAPTURE-phase, so it runs before any descendant and
      // stopPropagation() downstream cannot pre-empt it — the guard has to be
      // here or an Escape meant to discard a grid cell edit also closes the
      // header search (spec D5).
      if (e.key !== 'Escape') return
      const t = e.target as HTMLElement | null
      if (t?.tagName === 'INPUT' || t?.tagName === 'TEXTAREA' || t?.isContentEditable) return
      closeSearch()
    }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [])

  // ── Undo ───────────────────────────────────────────────────────────────────
  // queryClient is declared at the top of the component (next to the
  // useUIStore destructure) so commitName can use it for cache invalidation.
  const { data: undoInfoData } = useQuery({
    queryKey: nk(currentProject, 'undoInfo'),
    queryFn: networkApi.undoInfo,
    refetchInterval: 3000,
    staleTime: 0,
  })
  const undoDepth = undoInfoData?.depth ?? 0

  const ALL_NETWORK_KEYS = ['buses', 'lines', 'links', 'generators', 'loads', 'storage_units',
    'stores', 'transformers', 'meta', 'load_profiles', 'generator_profiles', 'link_profiles',
    'timeseries', 'carriers', 'snapshots', 'undoInfo', 'profile_readiness', 'asset_costs']

  const undoMut = useMutation({
    mutationFn: networkApi.undo,
    onSuccess: (data) => {
      const proj = useUIStore.getState().currentProject
      invalidateAfterUndo(queryClient, ALL_NETWORK_KEYS, proj)
      announceUndo(data)
    },
    // The interceptor already toasts a structured refusal's own sentence
    // (a 409 while an adequacy study runs names the study — whole-branch
    // review, M10); this fixed copy is for the plain "stack is empty" case.
    onError: (e: unknown) => {
      const msg = undoErrorMessage(e)
      if (msg) toast.error(msg)
    },
  })

  const handleUndo = useCallback(() => {
    if (undoDepth === 0 || undoMut.isPending || readOnly) return
    undoMut.mutate()
  }, [undoDepth, undoMut, readOnly])

  // ── Save shortcut ──────────────────────────────────────────────────────────
  // Save = persist current network to the backend project folder AND download
  // the bundle (.pypsaproj.zip) via the OS save-file picker. The backend save
  // clears the undo stack on success (clear_undo defaults to true), making the
  // saved state the new baseline. Mirrors the Sidebar's Save behaviour so
  // Ctrl+S, the header button, and the menu item are all equivalent.
  const [savedFlash, setSavedFlash] = useState(false)
  // Track the savedFlash timer so we can clear it on unmount — otherwise
  // a save that completes just before navigation triggers a 1.5s state-update
  // on an unmounted AppHeader and React 18 logs a warning. The ref persists
  // across re-renders; the cleanup effect catches both unmount and re-saves
  // that override an in-flight flash.
  const savedFlashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (savedFlashTimerRef.current) clearTimeout(savedFlashTimerRef.current)
  }, [])
  const [resultsQuestion, setResultsQuestion] = useState<StoredResultsQuestion | null>(null)
  const saveMut = useMutation({
    mutationFn: async ({ name, replaceResults = false }: { name: string; replaceResults?: boolean }) => {
      // Assert identity when re-saving the ACTIVE project so the backend
      // refuses (409) if its in-memory network was swapped to a different
      // project. A "Save As" (name !== currentProject) omits expect so the
      // write under the new name is allowed. rebind=true because onSuccess
      // promotes the saved name to the active project (first-save / Save-As) —
      // the backend must follow so subsequent saves don't 409 on a stale bind.
      const expect = name === currentProject ? name : undefined
      // Commit any line/link delete still inside its 5 s undo window first —
      // otherwise the backend network still holds an edge the canvas already
      // removed, and the file we write disagrees with what the user sees.
      const drainedDeletes = await flushPendingEdgeDeletes()
      if (drainedDeletes.flushed || drainedDeletes.failed) {
        appLog(drainedDeletes.failed ? 'WARN' : 'INFO',
          `Committed ${drainedDeletes.flushed} pending edge delete(s) before saving “${name}”` +
          (drainedDeletes.failed ? ` · ${drainedDeletes.failed} failed` : ''))
      }
      const result = await (replaceResults
        ? projectsApi.save(name, false, true, expect, true, false, true)
        : projectsApi.save(name, false, true, expect, true))
      // Flush the diagram layout (node positions + edge waypoints) to
      // layout.json AFTER the network save. Order matters: the project
      // directory must exist on disk before PUT /projects/{name}/layout
      // will accept the write (it 404s on missing projects). With this
      // flush the next load reseeds saved positions instead of running
      // the layout algorithm from scratch.
      // Lazy import sidesteps the cycle (TopologyCanvas → projectsApi).
      let layoutHint = ''
      try {
        const { flushPendingLayoutToServer } = await import('../pages/TopologyCanvas')
        const r = await flushPendingLayoutToServer(result.saved)
        if (r.status === 'server') {
          appLog('INFO', `Layout saved · ${r.nodes} node(s) + ${r.edges} edge(s) → layout.json`)
          layoutHint = ` · layout: ${r.nodes}n/${r.edges}e`
        } else if (r.status === 'local') {
          appLog('WARN', `Layout server write failed — kept ${r.nodes} node(s) + ${r.edges} edge(s) in localStorage`)
          layoutHint = ` · ⚠ layout to localStorage only`
        }

      } catch (e) {
        appLog('WARN', `Layout flush failed for '${result.saved}': ${String((e as Error)?.message ?? e)}`)
        layoutHint = ` · ⚠ layout flush failed`
      }
      // The 3D site sidecar flushes beside the layout, same reasons, same
      // debounce: a Save-As re-homes the pending document to the new name.
      try {
        const sr = await flushPendingSitesToServer(result.saved, { previousProject: currentProject })
        if (sr.status === 'local') appLog('WARN', 'Sites server write failed — kept the site document in localStorage')
      } catch (e) {
        appLog('WARN', `Sites flush failed: ${e instanceof Error ? e.message : String(e)}`)
      }
      // The map's sidecar (routes + bubbles) flushes beside the layout, same
      // reasons, same debounce: a Save-As re-homes the pending document to
      // the new name.
      try {
        const mr = await flushPendingMapLayoutToServer(result.saved, { previousProject: currentProject })
        if (mr.status === 'local') appLog('WARN', 'Map layout server write failed — kept the routes in localStorage')
      } catch (e) {
        appLog('WARN', `Map layout flush failed: ${e instanceof Error ? e.message : String(e)}`)
      }
      // Bundle download happens immediately after the backend write so a
      // hardware/network failure during download still leaves a valid project
      // on the server — the user can re-export from Project → Export later.
      // No options → use cache-first behaviour: prompt only on the first save
      // for this project, write directly to the chosen file thereafter.
      let downloadMode: BundleSaveResult = 'cancelled'
      try {
        downloadMode = await downloadProjectBundle(result.saved)
      } catch (e) {
        appLog('WARN', `Bundle download failed (server save still succeeded): ${String((e as Error)?.message ?? e)}`)
      }
      return { ...result, downloadMode, layoutHint }
    },
    onSuccess: (result) => {
      const tsCols = result.ts_columns_saved ?? 0
      appLog('INFO', `Save '${result.saved}': ${result.bus_count} buses, ${tsCols} ts columns`)
      const suffix = result.downloadMode === 'cancelled'
        ? ' (server only)'
        : result.downloadMode === 'download' ? ' — downloaded'
        : result.downloadMode === 'reused' ? ' — updated saved file'
        : '' // 'picker' — first save / location chosen
      if (!result.side_files_warning) toast.success(`Saved · ${result.saved}${suffix}${result.layoutHint}`)
      setSavedFlash(true)
      // Cancel any in-flight flash timer before scheduling a new one so
      // back-to-back saves don't queue multiple deferred resets.
      if (savedFlashTimerRef.current) clearTimeout(savedFlashTimerRef.current)
      savedFlashTimerRef.current = setTimeout(() => {
        setSavedFlash(false)
        savedFlashTimerRef.current = null
      }, 1500)
      // Promote the just-saved project to the active project / open tab when
      // this was the first save (no currentProject yet). Without this, the
      // next Ctrl+S would prompt for a name again instead of overwriting.
      if (currentProject !== result.saved) {
        setCurrentProject(result.saved)
        setProjectName(result.saved)
        addTab(result.saved)
      }
      // Stamp the save time so StatusBar / ProjectSection can render
      // "Saved Xm ago" without polling the backend.
      markProjectSaved(result.saved)
      // Depth counter polls every 3s; force-refresh so the badge clears now.
      // Scope to the just-saved project (which becomes the active project on a
      // first save) so a background project's depth badge isn't disturbed.
      queryClient.invalidateQueries({ queryKey: nk(result.saved, 'undoInfo') })
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      // The compare view caches per-project state keyed ['compare-state', name].
      // A save changes the saved-state the compare endpoint reads from disk —
      // invalidate so an open Compare panel reflects the new numbers instead
      // of waiting out its staleTime.
      queryClient.invalidateQueries({ queryKey: ['compare-state', result.saved] })
    },
    onError: (e: unknown, { name }) => {
      const question = storedResultsQuestion(e, name)
      if (question) {
        useUIStore.getState().noteSaveHeldForResults(name)
        setResultsQuestion(question)
        return
      }
      const status = (e as { response?: { status?: number } })?.response?.status
      if (status === 409) {
        // The backend's own sentence where it gave one (a study in flight, or
        // the network bound to another project); only a bare 409 means empty.
        const raw = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
        const structured = typeof raw === 'object' && raw !== null && !Array.isArray(raw)
        const detail = structured ? formatApiDetail(raw) : String(raw ?? '')
        if (/bound to project/i.test(detail)) {
          const bound = /bound to project '([^']+)', not '([^']+)'/i.exec(detail)
          if (bound && bound[2] === useUIStore.getState().currentProject) {
            useUIStore.getState().setProjectMismatch({ tab: bound[2], backend: bound[1] })
          }
          toast.error(`Can't save “${bound?.[2] ?? 'the project'}”: the backend is on a different project. Reload it to resync.`)
        } else if (structured) {
          toast.error(detail)
        } else {
          toast.error('Cannot save: network is empty. Load the project first.')
        }
        return
      }
      toast.error('Save failed')
      appLog('ERROR', `Save failed: ${String((e as Error)?.message ?? e)}`)
    },
  })

  const handleQuickSave = useCallback(() => {
    // A2: while this tab and the backend disagree about the open project, a
    // save would write the backend's network under this tab's name.
    const mismatch = useUIStore.getState().projectMismatch
    if (mismatch) {
      toast.error(mismatchSentence(mismatch))
      return
    }
    // Read-only guard — the keyboard shortcut (Ctrl+S) bypasses the disabled
    // button, so block here too while another user holds the edit lock, or a
    // queue job is solving this project. Routed through evaluateMutation (not
    // a hand-rolled check) so the message names the real reason.
    const verdict = evaluateMutation(readOnly, readOnlyReason)
    if (!verdict.allowed) {
      toast.error(verdict.blockedMessage!)
      return
    }
    // No active project yet ⇒ prompt for a name and save under that. Avoids
    // dead-ending the user with a "create a project first" instruction —
    // they already have a network in memory and just want to save it.
    let name = currentProject
    if (!name) {
      // Default name comes from the header's editable project name (which
      // the user may have already changed) — slugify-light so the path is
      // safe. Empty input cancels the save.
      const suggestion = (projectName || 'untitled').trim().replace(/\s+/g, '_')
      const answer = window.prompt('Name this project to save it:', suggestion)
      if (answer === null) return  // user clicked Cancel
      name = answer.trim()
      if (!name) {
        toast.error('Save cancelled — name is required.')
        return
      }
    }
    saveMut.mutate({ name })
  }, [currentProject, projectName, saveMut, readOnly, readOnlyReason])

  // Global Ctrl+S / Cmd+S shortcut for save
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's' && !e.shiftKey) {
        const tag = (e.target as HTMLElement)?.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return
        e.preventDefault()
        handleQuickSave()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [handleQuickSave])

  // Global Ctrl+Z / Cmd+Z shortcut
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'z' && !e.shiftKey) {
        // Don't intercept when user is typing in an input/textarea
        const tag = (e.target as HTMLElement)?.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return
        e.preventDefault()
        handleUndo()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [handleUndo])

  // ── Simulation actions ─────────────────────────────────────────────────────
  const isRunning = status === 'running'

  // The solver_config.mode tells us what "Run" actually does — LOPF (full
  // optimisation) or PF (AC Newton-Raphson power flow). The button
  // label reflects this so the user always knows what the next click triggers.
  // Polled at 4 s so a change made in Solver Settings shows up promptly without
  // hammering the backend.
  const { data: solverCfg } = useQuery({
    queryKey: nk(currentProject, 'solverConfig'),
    queryFn: simulationApi.getSolverConfig,
    refetchInterval: 4000,
  })
  const mode = (solverCfg?.mode ?? 'lopf').toLowerCase()
  const MODE_LABEL: Record<string, string> = {
    lopf: 'LOPF',         // linear optimal power flow (capacity exp + UC + dispatch)
    lpf:  'Load Flow',    // DC linear power flow
    pf:   'AC Power Flow',// non-linear Newton-Raphson
  }
  // Plain-language description of what the current Run mode actually does, so a
  // non-expert hovering the button understands LOPF vs power-flow without
  // opening Solver Settings.
  const MODE_DESC: Record<string, string> = {
    lopf: 'optimise capacity expansion, unit commitment & dispatch to minimise cost',
    lpf:  'solve a linear (DC) power flow on the current dispatch',
    pf:   'solve a non-linear (AC) Newton-Raphson power flow on the current dispatch',
  }
  const modeWord = MODE_LABEL[mode] ?? mode.toUpperCase()
  const runLabel = `Run ${modeWord}`
  // One Run (TE2E-17-RUN-1): where the project has a verdict study, Expert's
  // header Run starts it (gated by every requested kind, as Guided's) rather
  // than the bare optimisation.
  const studyEntry = useVerdictStudyEntry()
  const goalStudy = useGoalStudy(studyEntry.hasStudy)
  const verdictRun = uiMode === 'expert' && studyEntry.hasStudy
  // DC 37c: a bundle stage runs outside the solver; Run waits for it, as it waits for a solve.
  const bundleRunning = useBundleRunActive(currentProject)
  const runGate = useRunGate(verdictRun ? 'all' : 'optimisation')
  const isStudy = useOpenProjectIsStudy()
  // Held until the kind is known, so a study's header never flashes Run LOPF.
  const kindPending = useOpenProjectKindPending()
  const staleKinds = useStaleRunKinds()
  const rulesOnly = useOnlyRulesChanged() && !staleKinds.includes('Study')
  const uncheckedKinds = useUncheckedRunKinds()
  const uncheckedReason = useUncheckedReason()
  // "Out of date" and "unchecked" are separate words: an unchecked kind is never read as current (PG-04b).
  const staleText = [
    staleKinds.length ? (rulesOnly ? RULES_CHANGED_SENTENCE : staleKindsSentence(staleKinds)) : '',
    uncheckedKinds.length ? uncheckedKindsSentence(uncheckedKinds, uncheckedReason) : '',
  ].filter(Boolean).join(' ')

  // SSE cleanup ref — close the stream on Abort / unmount so a long-lived
  // EventSource doesn't leak across re-renders.
  const esCleanupRef = useRef<(() => void) | null>(null)
  // Bounded retry for the rare "auto-attached the SSE a hair before the
  // dispatcher set the active ctx's log_queue" race (job.status flips to
  // 'running' in the queue a few statements before ctx_state_update sets
  // log_queue, so a 1.5s poll can land in that microsecond gap). On an early
  // stream error we reset the attach guard so the next poll re-attaches —
  // bounded so a genuinely dead stream still surfaces as 'failed'.
  const attachRetryRef = useRef<{ id: string | null; tries: number }>({ id: null, tries: 0 })
  // Latch covering the idle-click enqueue path (pre-save await + enqueue), so a
  // fast double-click can't stack two jobs before enqueue.isPending flips.
  const enqueuingRef = useRef(false)
  const qcRef = useQueryClient()
  // The queue job whose `done` event has arrived. The queue poll can still
  // report it 'running' for up to one poll after that, which used to show
  // Abort beside an Optimal pill (UX assessment D-4 / Q6). Run state is
  // derived from both: a job that has said `done` is not running.
  const [finishedJobId, setFinishedJobId] = useState<string | null>(null)

  // ── Solve queue wiring ───────────────────────────────────────────────────
  // Run now ENQUEUES the foreground project: the FIFO dispatcher solves it
  // immediately if the slot is free, or queues it behind a running solve.
  const { data: solveQueue } = useSolveQueue()
  const enqueue = useEnqueueSolve()
  const abort = useAbortJob()
  // The current project's active (queued|running) queue job, if any. Drives
  // the smart Run/Queued/Abort button + the status pill.
  const myJob = currentProject ? activeJobForProject(solveQueue, currentProject) : undefined
  // Tracks the job id we've already opened the SSE for, so the auto-attach
  // effect opens the stream EXACTLY once per run (not on every 1.5s poll).
  const attachedJobRef = useRef<string | null>(null)

  // The single SSE-open closure, shared by the auto-attach effect (and kept
  // identical to the historical direct-/run done/err logic). `runLabel` is
  // read via the ref-captured closure value at attach time. On `done` we also
  // invalidate ['solveQueue'] so the queue UI reflects the finished job.
  const openLogStream = useCallback((label: string, jobId?: string, kind?: string) => {
    esCleanupRef.current?.()
    esCleanupRef.current = createLogStream(
      (line) => {
        // First real line confirms the stream is live — reset the retry budget
        // for this job so a LATE blip doesn't consume a re-attach.
        if (jobId != null && attachRetryRef.current.id === jobId) {
          attachRetryRef.current.tries = 0
        }
        appendLog(line)
      },
      (data) => {
        const d = data as {
          status?: string; objective?: number | null; solve_time?: number | null
          condition?: string | null; failure?: FailureInfo | null
        }
        const finalStatus = d.status === 'completed' ? 'completed'
          : d.status === 'aborted' ? 'aborted'
          : 'failed'
        // A study job (campus electrical, planning → dynamics) is not a solve: it
        // leaves the network's results alone, so it neither reports an optimum nor
        // opens Results; it says which study finished and where its results are.
        if (kind != null && kind !== 'solve') {
          const what = kind === 'campus' ? 'Grid study' : 'Planning → dynamics study'
          setStatus(finalStatus === 'completed' ? 'idle' : finalStatus)
          if (jobId != null) setFinishedJobId(jobId)
          if (finalStatus === 'completed') {
            appLog('INFO', `${what} finished`)
            if (kind === 'campus') {
              toast.success(t => (
                <span>
                  Grid study finished.{' '}
                  <button type="button" className="underline"
                    onClick={() => { toast.dismiss(t.id); useUIStore.getState().setSlidePanel('campusResults') }}>
                    Open the results →
                  </button>
                </span>
              ), { duration: 8000 })
            } else {
              toast.success(`${what} finished`, { duration: 6000 })
            }
          } else {
            appLog(finalStatus === 'aborted' ? 'WARN' : 'ERROR', `${what} ${finalStatus}`)
          }
          qcRef.invalidateQueries({ queryKey: ['campusElectrical'] })
          qcRef.invalidateQueries({ queryKey: ['solveQueue'] })
          esCleanupRef.current = null
          return
        }
        setStatus(finalStatus)
        if (jobId != null) setFinishedJobId(jobId)
        if (finalStatus === 'completed') {
          appLog('INFO',
            `${label} completed: objective=${d.objective ?? 'n/a'}, solve_time=${d.solve_time ?? 'n/a'} s`,
          )
          // Invalidate every result query so the Results panel and any open
          // result charts re-fetch the freshly populated DataFrames. Read the
          // live active project via getState() — this done handler fires
          // asynchronously, long after the closure was created.
          const proj = useUIStore.getState().currentProject
          qcRef.invalidateQueries({ queryKey: nk(proj, 'results') })
          qcRef.invalidateQueries({ queryKey: nk(proj, 'simulationStatus') })
          // The header's "(n out of date)" reads the flow's freshness; a solve makes it fresh (pg 13).
          qcRef.invalidateQueries({ queryKey: nk(proj, 'flow') })
          qcRef.invalidateQueries({ queryKey: nk(proj, 'study-chain') })
          // Say it finished and where the answer is (UX assessment Q6). Open
          // Results only when nothing else is showing — the same rule the
          // failure branch uses, so a deliberately opened panel stays put.
          toast.success((t) => (
            <span className="flex items-center gap-2" data-testid="solve-done-toast">
              <SolvedObjective project={proj} objective={d.objective} />
              <button
                type="button"
                className="underline font-medium"
                onClick={() => { toast.dismiss(t.id); openResultsAfterSolve() }}
              >Open Results</button>
            </span>
          ), { duration: 6000 })
          if (useUIStore.getState().activeSlidePanel == null) openResultsAfterSolve()
        } else if (finalStatus === 'failed') {
          // Surface the actionable failure card from the backend taxonomy:
          // store it (drives the IssuesPanel banner), auto-open the Issues
          // panel, and toast the headline. getState() — same async-closure
          // reasoning as the completed branch above.
          const fail = d.failure ?? null
          appLog('ERROR', fail ? `${label} failed — ${fail.title}: ${fail.hint}` : `${label} failed`)
          useSimulationStore.getState().setLastFailure(fail)
          if (fail) {
            // Don't yank the user out of a panel they deliberately opened mid-
            // solve; only auto-open Issues when nothing (or Issues) is showing.
            const ui = useUIStore.getState()
            if (ui.activeSlidePanel == null || ui.activeSlidePanel === 'issues') {
              ui.setSlidePanel('issues')
            }
            toast.error(`Solve failed — ${fail.title}. See the Issues panel.`, { duration: 6000 })
          }
        }
        qcRef.invalidateQueries({ queryKey: ['solveQueue'] })
        esCleanupRef.current = null
      },
      // SSE error recovery: if the stream dies before `done` (browser sleep,
      // backend crash, network blip past the auto-retry window), surface
      // the failure and unlock the UI so the user can Run again instead of
      // being stuck in the "Abort" state forever.
      (reason) => {
        esCleanupRef.current = null
        // Self-heal the attach-before-log_queue race: if this stream died early
        // (no `done`) while THIS job is still the running one, reset the attach
        // guard so the next poll re-opens it — by then log_queue is set. Bounded
        // to 3 tries; past that, a genuinely dead stream surfaces as 'failed'.
        if (jobId != null && attachRetryRef.current.id === jobId
            && attachRetryRef.current.tries < 3) {
          attachRetryRef.current.tries += 1
          attachedJobRef.current = null  // allow the effect to re-attach
          appLog('WARN', `${label}: log stream not ready yet — retrying (${attachRetryRef.current.tries}/3)…`)
          return
        }
        setStatus('failed')
        appLog('ERROR', `${label}: ${reason}`)
        qcRef.invalidateQueries({ queryKey: ['solveQueue'] })
      },
      // The server ended the stream itself, without an outcome to report.
      () => {
        esCleanupRef.current = null
        appLog('WARN', LIVE_LOG_ENDED)
        setStatus('idle')
        qcRef.invalidateQueries({ queryKey: ['solveQueue'] })
      },
    )
  }, [appendLog, setStatus, appLog, qcRef])

  // Auto-attach the SSE log the moment the CURRENT project's queue job starts
  // running. `/log_stream` captures _state["log_queue"] at open, so we MUST
  // gate on status 'running' (the dispatcher sets log_queue on the active ctx
  // only then) — opening while 'queued' would capture a stale/None queue. The
  // history-replay buffer backfills any lines emitted in the ≤1.5s before the
  // poll catches the transition. The ref guard makes this fire once per run.
  useEffect(() => {
    if (!myJob) {
      // No active job for this project — clear the guard so the NEXT run of
      // this project (a new job id) attaches afresh.
      attachedJobRef.current = null
      return
    }
    if (myJob.status === 'running' && attachedJobRef.current !== myJob.id) {
      attachedJobRef.current = myJob.id
      // Seed the retry budget for this job on the first attach (a re-attach
      // after an early-error keeps the same id and decrements the budget).
      if (attachRetryRef.current.id !== myJob.id) {
        attachRetryRef.current = { id: myJob.id, tries: 0 }
      }
      if (status !== 'running') {
        clearLog()
        setStatus('running')
      }
      requestBottomTab('Log')
      openLogStream(runLabel, myJob.id, myJob.kind)
    }
  }, [myJob, status, runLabel, openLogStream, clearLog, setStatus, requestBottomTab])

  // The queue is the truth for "this job is over" (pio/10). A study job has no
  // solver log queue on the shared state, so `/log_stream` answers "No simulation
  // running" and closes; the browser re-opens it every ~3 s and a `done` never
  // arrives, which left the header on Abort and the footer counting. When the
  // job we attached is terminal in the queue listing, close that stream and
  // settle the status here, once; the `done` handler stays the path for a stream
  // that does deliver it.
  const attachedId = attachRetryRef.current.id
  const endedJob = attachedId == null ? undefined
    : solveQueue?.jobs.find(j => j.id === attachedId && !isActiveJob(j))
  useEffect(() => {
    if (!endedJob || status !== 'running' || finishedJobId === endedJob.id) return
    esCleanupRef.current?.()
    esCleanupRef.current = null
    attachedJobRef.current = endedJob.id
    setFinishedJobId(endedJob.id)
    const final = endedJob.status === 'completed' ? 'completed'
      : endedJob.status === 'aborted' ? 'aborted' : 'failed'
    setStatus(final === 'completed' && (endedJob.kind ?? 'solve') !== 'solve' ? 'idle' : final)
    qcRef.invalidateQueries({ queryKey: ['solveQueue'] })
  }, [endedJob, status, finishedJobId, setStatus, qcRef])

  // The current project is actively solving (its job runs, or a legacy direct
  // /run set status='running'). Drives the Abort affordance.
  const jobRunning = myJob?.status === 'running' && myJob.id !== finishedJobId
  const jobQueued = myJob?.status === 'queued'
  const busy = jobRunning || jobQueued || isRunning
  // The project's run, queue job or Guided goal study: the pill says
  // "Running…" for a study too, which read "Idle" before (walkthrough J4/J5).
  // The run strip under the header carries the details.
  const projectRun = useProjectRun()
  // The finished Guided study, named once it ends (template-e2e 46).
  const finishedRun = finishedStudyLabel(useHubStudy().study)
  // A Guided goal study is running (not a queue job): Expert shows it as a run
  // too — read-only, Run disabled, Abort offered (template-e2e 25).
  const studyRunning = projectRun != null && projectRun.jobId == null && !projectRun.queued
  const { abort: abortStudy, aborting: studyAborting } = useStudyAbort(currentProject, studyRunning)

  // R11 — the project on screen is READ-ONLY while its queue job solves it.
  // The backend already refuses the writes (main.py's solver-in-flight gate
  // covers /api/network/* and /api/io/* on the caller's context, which IS the
  // solving context once activate resolves to it); this makes the UI say so
  // instead of letting the user fill in a form whose save will 409.
  const setSolvingReadOnly = useUIStore(s => s.setSolvingReadOnly)
  useEffect(() => {
    setSolvingReadOnly(jobRunning || studyRunning)
    // Clear on unmount so a header that unmounts mid-solve cannot strand the
    // whole workbench read-only.
    return () => setSolvingReadOnly(false)
  }, [jobRunning, studyRunning, setSolvingReadOnly])

  // `dispatch`: run this project's dispatch solve even where the header's Run is the study (template-e2e 18:
  // the Summary's and the out-of-date banner's "Run the solve" mean the LOPF whose figures they show).
  // `project`: the project's one run (DC coherence 04, DC-STUDY-RUN-1): in Guided on a project with a
  // study, the study, whose run the investment case and the grid checks read; otherwise the dispatch solve.
  const runClickedAt = useRef(0)
  const handleRunButton = async (opts?: { dispatch?: boolean; project?: boolean }) => {
    if (studyRunning && !jobRunning && !isRunning) {
      if (!studyAborting) abortStudy.mutate()
      return
    }
    // 1. RUNNING (queue job or legacy /run) → abort.
    if (jobRunning || isRunning) {
      if (myJob) {
        await abort.mutateAsync(myJob.id)
      } else {
        // Legacy path: a solve started via direct /run before this change.
        await simulationApi.abort()
      }
      esCleanupRef.current?.()
      esCleanupRef.current = null
      attachedJobRef.current = null
      setStatus('aborted')
      appLog('WARN', 'Simulation aborted by user')
      return
    }
    // 2. QUEUED (waiting behind another solve) → cancel the queued job.
    if (jobQueued && myJob) {
      await abort.mutateAsync(myJob.id)
      appLog('WARN', `Cancelled queued solve of '${currentProject}'`)
      return
    }
    // 3. IDLE / slot may be free → ENQUEUE the current project.
    if (readOnly) {
      toast.error(evaluateMutation(readOnly, readOnlyReason).blockedMessage ?? READ_ONLY_MUTATION_MESSAGE)
      return
    }
    if (opts?.project && uiMode === 'guided' && studyEntry.hasStudy) {
      if (goalStudy.built.body === null) {
        toast.error(goalStudy.built.error ?? 'The study cannot start yet: see Readiness and run.')
        return
      }
      goalStudy.run.mutate()
      return
    }
    if (verdictRun && !opts?.dispatch && !opts?.project) {
      goalStudy.run.mutate()
      return
    }
    if (!currentProject) {
      toast.error('Save the project before running it.')
      return
    }
    // Guard the pre-save→enqueue window against a fast double-click (the await
    // on saveProjectQuietly precedes enqueue.isPending flipping to true). The
    // latch is released in the finally so every exit path clears it.
    if (enqueuingRef.current) return
    enqueuingRef.current = true
    try {
      clearLog()
      // Pre-run snapshot: enqueue REQUIRES a saved network.nc on disk (the
      // dispatcher solves the resident foreground ctx in place, but the enqueue
      // endpoint validates the file exists). This also serialises the CURRENT
      // (clean) network as the "last known good" state before the LP mutates it.
      appLog('INFO', `Pre-run snapshot: saving '${currentProject}' before queuing the solve…`)
      const ok = await saveProjectQuietly(currentProject)
      if (!ok) {
        appLog('ERROR', `Pre-run snapshot of '${currentProject}' failed — cannot queue the solve.`)
        toast.error(useUIStore.getState().saveHeldForResults ? NOT_SAVED_FOR_RESULTS : 'Save failed — cannot queue the solve.')
        return
      }
      // Pop the bottom panel open on the Log tab so the stream is visible the
      // instant the auto-attach effect opens it (when the job goes running).
      requestBottomTab('Log')
      const job = await enqueue.mutateAsync(currentProject)
      appLog('INFO', job.status === 'running'
        ? `${runLabel} started`
        : `${runLabel} queued (#${job.position ?? '?'})`)
      // DO NOT open the SSE here — the auto-attach effect opens it once the
      // job transitions to 'running' (immediately if the slot was free, or
      // after the preceding solve finishes). Gating on 'running' guarantees
      // the backend's log_queue is set before /log_stream captures it.
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      // The queue's typed refusal (422 site_location_missing) is a dict, not a
      // string: say its message (the shared site_location.MESSAGE), never "unknown error".
      const typed = detail && typeof detail === 'object'
        ? (detail as { code?: string; message?: string }) : null
      const text = typeof detail === 'string' ? detail
        : typed?.message ?? null
      appLog('ERROR', `${runLabel} failed to queue: ${text ?? 'unknown error'}`)
      toast.error(text ?? 'Failed to queue the solve.', { duration: text ? 6000 : undefined })
    } finally {
      enqueuingRef.current = false
    }
  }

  // Close the SSE stream if the component unmounts mid-run (e.g. user
  // navigates away). Without this, the EventSource keeps reconnecting.
  useEffect(() => () => { esCleanupRef.current?.() }, [])

  // A "Run the solve" from elsewhere (a result tab's empty state, UX template
  // audit H2) runs THIS path: same pre-save, enqueue and log attach. Only an
  // idle request starts a run; it never aborts or cancels one. The mount value
  // is remembered so opening the header does not replay an old request.
  const runSolveRequest = useUIStore(s => s.runSolveRequest)
  const seenRunRequest = useRef(runSolveRequest)
  const runHandlerRef = useRef(handleRunButton)
  runHandlerRef.current = handleRunButton
  useEffect(() => {
    if (runSolveRequest === seenRunRequest.current) return
    seenRunRequest.current = runSolveRequest
    // A request while any run is going starts nothing and stops nothing: the handler's first branch aborts
    // a running study, so a running study is checked here too (GK B3 on #2140).
    if (jobRunning || isRunning || jobQueued || studyRunning) return
    // A study has no network to solve; say where its run is (pio/08).
    if (isStudy) {
      toast('A Study runs from Run study, in its Planning → dynamics panel.')
      return
    }
    const { runSolveDispatch, runSolveProject } = useUIStore.getState()
    void runHandlerRef.current({ dispatch: runSolveDispatch, project: runSolveProject })
  }, [runSolveRequest, jobRunning, isRunning, jobQueued, studyRunning, isStudy])

  // Run simulation — smart Run/Queue/Cancel/Abort button. Clicking Run
  // ENQUEUES the foreground project; the FIFO dispatcher solves it now if
  // the slot is free, or queues it behind a running solve. Three states:
  // • idle           → red "Run LOPF/…", click enqueues
  // • queued behind  → amber "Queued #N", click cancels the queued job
  // • running        → amber "Abort", click aborts the solve
  // Label's run mode tracks solver_config.mode (Solver Settings).
  const run = (() => {
    // amber for both queued + running; brand red only at idle.
    const amber = jobQueued || jobRunning || isRunning || studyRunning
    // Guided (P24-FE gate decision): the hub design has its own Run, so
    // the idle solve button is hidden; a queued / running solve still
    // shows here so it can be cancelled or aborted.
    // A Guided study has its own Abort in the hub: no second one here.
    if (uiMode === 'guided' && !(jobQueued || jobRunning || isRunning)) return null
    // A planning → dynamics study has no network to solve: its run is the
    // study panel's Run study (pio/08).
    if ((isStudy || kindPending) && !amber) return null
    // Disabled exactly when the server would refuse (design §3.3), saying
    // why by section; display-only gaps ride beside an enabled Run.
    // A study whose own inputs are not ready is blocked too, with its
    // reason in the same place (as Guided's section 9 shows it).
    const studyBlocked = verdictRun && (goalStudy.built.body === null || goalStudy.vollMissing)
    const studyReason = goalStudy.problem
      ?? (goalStudy.vollMissing ? 'Set a value of lost load to run the study.' : 'The study inputs are still being read.')
    const gated = (runGate.blocked || studyBlocked || bundleRunning) && !amber
    const gateReason = bundleRunning ? BUNDLE_RUN_BLOCKED : runGate.blocked ? runGate.reason : studyReason
    const queuedLabel = `Queued${myJob?.position != null ? ` #${myJob.position}` : ''}`
    return { reason: (<>
      {gated && (
        // The reason gives way before the status does; keyboard focus shows it in full, as hover does.
        <div className={`relative min-w-[6rem] shrink-[1000] ${bundleRunning ? 'max-w-[22rem]' : 'max-w-[18rem]'}`}>
          <button type="button" data-testid="run-blocker"
            onClick={() => bundleRunning ? openThreeFutures() : runGate.blocker && runGate.blocked ? openFlowTarget(runGate.blocker.target) : openSectionInExpert('readiness')}
            title={`${gateReason ?? ""} ${bundleRunning ? 'Open Three futures' : 'Show the field to fix'}`}
            className={`peer block w-full text-[11px] text-warn underline-offset-2 hover:underline ${bundleRunning ? 'leading-tight text-left' : 'truncate'}`}>
            {gateReason}
          </button>
          <span aria-hidden className="hidden peer-focus-visible:block absolute top-full right-0 mt-1 z-50 w-72 rounded border border-border bg-bg p-2 text-[11px] text-text shadow-lg">
            {gateReason}
          </span>
        </div>
      )}
      {runGate.checking && !amber && (
        <span data-testid="run-checking" className="text-[11px] text-muted">
          Checking whether the project is ready…
        </span>
      )}
      {!gated && !amber && runGate.notes.length > 0 && (
        <button type="button" data-testid="run-notes"
          onClick={() => openFlowTarget(runGate.notes[0].target)}
          title={runGate.notes.map(n => n.message).join('\n')}
          className="shrink-0 whitespace-nowrap text-[11px] text-muted underline-offset-2 hover:underline">
          {runGate.notes.length === 1 ? '1 note' : `${runGate.notes.length} notes`}
        </button>
      )}
    </>), button: (
      <button data-testid="run-button"
        onClick={() => {
          // A double click on Run must not abort what its first click started.
          if (amber && Date.now() - runClickedAt.current < 1000) return
          if (!amber) runClickedAt.current = Date.now()
          void handleRunButton()
        }}
        disabled={abort.isPending || studyAborting || enqueue.isPending || goalStudy.run.isPending || (readOnly && !amber) || gated}
        title={readOnly && !amber
          ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE)
          : gated
          ? `Cannot run yet.${gateReason ? ` ${gateReason}` : ''}`
          : studyRunning && !jobRunning && !isRunning
          ? STUDY_ABORT_TITLE
          : jobRunning || isRunning
          ? 'Abort the running simulation'
          : jobQueued
            ? 'Cancel this queued solve'
            : verdictRun
            ? `Run study: the reliability study for the goal set on this project. ${NOT_THE_DESIGN}`
            : `${runLabel}: ${MODE_DESC[mode] ?? ''} — queues the solve; runs now if the queue is free.${staleText ? ` ${staleText}` : ''} ${NOT_THE_DESIGN}`}
        className="flex shrink-0 items-center gap-1.5 whitespace-nowrap px-3.5 h-8 rounded-lg text-[11px] font-semibold transition-all select-none hover:brightness-110 active:translate-y-px disabled:opacity-60 disabled:cursor-wait"
        style={{
          // Primary CTA: the accent token, white (dark: ink) on it via
          // --color-on-accent. Queued/running turns amber (--color-warn with
          // --color-on-status), so the state change stays a HUE change.
          background: amber ? 'var(--color-warn)' : 'var(--color-accent)',
          color: amber ? 'var(--color-on-status)' : 'var(--color-on-accent)',
          boxShadow: 'var(--shadow-sm)',
        }}
      >
        {jobRunning || isRunning || studyRunning
          ? <><Loader size={11} className="animate-spin" /> {studyAborting ? 'Aborting…' : 'Abort'}</>
          : jobQueued
            ? <><Loader size={11} className="animate-spin" /> {queuedLabel}</>
            : <>
                {mode === 'lopf' && !verdictRun ? <Zap size={11} /> : <Play size={11} />}
                {verdictRun ? 'Run study' : runLabel}
                {(staleKinds.length > 0 || uncheckedKinds.length > 0) && (
                  // Below 1400 px the words fold to the counts, so the search field keeps its
                  // width; the full text stays in the title and the accessible name.
                  <span data-testid="run-stale" title={staleText} className="font-normal opacity-90">
                    ({staleKinds.length > 0 && <>{staleKinds.length}<span className="max-[1399px]:sr-only"> out of date</span></>}
                    {staleKinds.length > 0 && uncheckedKinds.length > 0 && ' · '}
                    {uncheckedKinds.length > 0 && <span data-testid="run-unchecked" className="opacity-75">{uncheckedKinds.length}<span className="max-[1399px]:sr-only"> unchecked</span></span>})
                  </span>
                )}
              </>}
      </button>
    ) }
  })()

  // Status indicator — bordered pill with a glowing LED (design system).
  // A queued (not-yet-running) job shows "Queued #N" instead of "Idle"
  // without disturbing the simulationStore `status` semantics; a running
  // Guided goal study shows "Running…". The run strip has the details.
  const statusPill = (() => {
    const queued = jobQueued
    const bundling = !queued && status !== 'running' && bundleRunning
    const studying = !queued && !bundling && status !== 'running' && projectRun != null && projectRun.jobId == null
    const dot = queued || studying || bundling ? STATUS_DOT.running : (STATUS_DOT[status] ?? STATUS_DOT.idle)
    const label = queued
      ? `Queued${myJob?.position != null ? ` #${myJob.position}` : ''}`
      // The pill names the run in the words of the button that started it:
      // "Run study" (Guided) or the Run button's mode word (Expert).
      : bundling ? `Running ${BUNDLE_RUN_WORD}…`
      : studying ? STUDY_RUNNING_WORD
      : status === 'running' && (myJob == null || (myJob.kind ?? 'solve') === 'solve') ? `Running ${modeWord}…`
      : (STATUS_LABEL[status] ?? 'Idle')
    return (
      <div data-testid="run-status" title={label} className="flex items-center gap-1.5 min-w-0 h-7 px-2.5 rounded-md border border-border bg-bg-2">
        <div className={`w-1.5 h-1.5 rounded-full shrink-0 ${dot}`} />
        <span className="min-w-0 truncate text-[10px] text-muted font-mono">{label}</span>
        {/* The study is the run being read only while the user's own LOPF solve has left no status (TE2E-30-2). */}
        {finishedRun && !queued && !studying && status === 'idle' && (
          <span className="min-w-0 truncate text-[10px] text-muted font-mono" data-testid="header-run">· {finishedRun}</span>
        )}
      </div>
    )
  })()

  return (
    <header data-no-panel-close className="h-11 max-xl:h-auto max-xl:min-h-11 max-xl:flex-wrap max-xl:gap-y-1 max-xl:py-1 flex items-center gap-2 px-3 border-b border-border shrink-0 z-10" style={{ background: 'var(--band-gradient)' }}>
      {/* S8: when a watched decision-study run ends, open its verdict and toast
          the class. Renders nothing; polls the run status route only. */}
      <DecisionRunWatcher />
      <StoredResultsDialog
        question={resultsQuestion}
        onConfirm={name => { setResultsQuestion(null); saveMut.mutate({ name, replaceResults: true }) }}
        onCancel={() => setResultsQuestion(null)}
        onSaveAs={name => { setResultsQuestion(null); saveMut.mutate({ name }) }}
      />

      {/* Breadcrumb back to the workspace. The workbench used to be a dead end
          — the only route out was the browser Back button — which is why
          create / import / duplicate had to be duplicated into the sidebar.
          Those live on the projects home now, so the way back is chrome. */}
      <button
        onClick={() => navigate('/projects')}
        title="Projects home — every project you can access"
        className="flex items-center gap-1.5 shrink-0 px-1.5 py-1 -ml-1 rounded text-[11px] font-medium text-muted hover:text-accent hover:bg-accent/8 transition-colors"
      >
        <LayoutGrid size={13} />
        <span className="hidden sm:inline">Projects</span>
      </button>
      <span aria-hidden="true" className="text-border-3 shrink-0 text-[11px]">/</span>

      {/* Project name — click to edit inline */}
      <div className="flex items-center gap-1.5 shrink-0">
        {editingName ? (
          <input
            ref={nameRef}
            type="text"
            value={nameInput}
            maxLength={80}
            onChange={e => setNameInput(e.target.value)}
            onBlur={commitName}
            onKeyDown={e => {
              if (e.key === 'Enter') commitName()
              else if (e.key === 'Escape') { setEditingName(false); setNameInput(projectName) }
            }}
            className="text-[11px] font-semibold text-text bg-bg border border-accent rounded px-1.5 py-0.5 w-44 focus:outline-none focus:ring-1 focus:ring-accent/40"
          />
        ) : (
          <button
            data-project-name-editor
            onClick={startEditName}
            onFocus={startEditName}
            title={readOnly && currentProject && currentProject === projectName
              ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE)
              : 'Click to rename project'}
            className="text-[11px] font-semibold text-text truncate max-w-[180px] hover:text-accent transition-colors cursor-text"
          >
            {projectName}
          </button>
        )}
      </div>

      {/* Mini stat chips — buses · lines · assets (design system). Rounded
          bg-2 container with 1px dividers; coloured LED per metric. Expert
          chrome: not in Guided (UX M7, U3), nor the component search below.
          A Study has no network canvas, so neither shows there, nor while the
          project kind is still loading (pio/12). */}
      {uiMode !== 'guided' && !isStudy && !kindPending && <>
      {/* On one narrow row (1280-1399 px) the reason the Run is blocked needs this place. */}
      <div className="inline-flex xl:max-[1399px]:hidden items-center bg-bg-2 border border-border rounded-lg p-0.5 shrink-0">
        {([
          ['buses',  buses.length,                                      'var(--color-v-red)'],
          ['lines',  lines.length,                                      'var(--color-v-blue)'],
          ['assets', generators.length + sus.length + loads.length,     'var(--color-cat-renew)'],
        ] as const).map(([label, n, dot], i) => (
          <span key={label} className="inline-flex items-center">
            {i > 0 && <span className="w-px h-3.5 bg-border" />}
            <span className="inline-flex items-center gap-1.5 h-6 px-2 rounded-md text-[10.5px] font-mono text-ink-600">
              <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: dot }} />
              <b className="text-text font-semibold">{n}</b> {label}
            </span>
          </span>
        ))}
      </div>

      {/* Search — multi-type, debounced, keyboard navigable */}
      <div className="relative mx-2" style={{ flex: '0 1 220px', minWidth: 150 }}>
        <Search size={11} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
        <input
          ref={searchRef}
          type="text"
          value={searchVal}
          onChange={e => setSearchVal(e.target.value)}
          onKeyDown={handleSearchKey}
          placeholder="Search components…"
          className="w-full pl-7 pr-2.5 py-1 text-[11px] bg-panel border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20"
        />
        {searchResults.length > 0 && (
          <div
            ref={dropdownRef}
            className="absolute top-full left-0 mt-1 w-full bg-bg border border-border rounded shadow-lg z-50 py-0.5"
          >
            {searchResults.map((r, idx) => (
              <button
                key={`${r.type}-${r.name}`}
                className={`w-full flex items-center gap-2 px-2.5 py-1.5 text-left transition-colors
                  ${idx === selectedIdx ? 'bg-accent/10' : 'hover:bg-accent/5'}`}
                onMouseEnter={() => setSelectedIdx(idx)}
                onClick={() => selectResult(r)}
              >
                <span className="text-muted shrink-0"><TypeIcon type={r.type} /></span>
                <span className="flex-1 min-w-0">
                  <span className="text-[12px] font-semibold text-text block truncate">{r.name}</span>
                  <span className="text-[10px] text-muted">
                    {componentLabel(r.type)}{r.busName ? ` · → ${r.busName}` : ''}
                  </span>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
      </>}

      {/* Command palette launcher — the palette (project switch, jump to any
          panel/asset, theme/density) was previously keyboard-only (Ctrl/Cmd+K),
          so non-power-users never found it. This visible affordance teaches the
          shortcut via the kbd chip. */}
      <button
        onClick={() => setPaletteMode('all')}
        title={`Command palette — switch projects, open panels, jump to assets (${cmdKey}+K)`}
        className="flex items-center gap-1.5 px-2 py-1.5 rounded text-[11px] font-medium border border-border text-muted hover:text-text hover:bg-border/30 transition-colors shrink-0"
      >
        <Command size={12} />
        <kbd className="text-[9px] font-mono bg-bg-2 border border-border rounded px-1 py-px leading-none">{cmdKey} K</kbd>
      </button>

      {/* Undo */}
      <button aria-label="Undo"
        onClick={handleUndo}
        disabled={undoDepth === 0 || undoMut.isPending || busy || readOnly}
        title={readOnly ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE) : undoDepth > 0 ? `Undo last action (Ctrl+Z) · ${undoDepth} step${undoDepth !== 1 ? 's' : ''} available` : 'Nothing to undo'}
        className="flex items-center gap-1 px-2 py-1.5 rounded text-[11px] font-medium border border-border text-text hover:bg-border/30 transition-colors disabled:opacity-35 disabled:cursor-not-allowed"
      >
        {undoMut.isPending
          ? <Loader size={12} className="animate-spin" />
          : <Undo2 size={12} />}
        {undoDepth > 0 && (
          <span className="text-[9px] font-bold text-accent bg-accent/10 rounded-full px-1 min-w-[14px] text-center leading-none py-0.5">
            {undoDepth}
          </span>
        )}
      </button>

      {/* Save shortcut — checkpoints the project and clears the undo stack.
          When no project exists yet (currentProject is null), the button
          prompts for a name on click instead of being disabled — same path
          Ctrl+S already takes. Only disable for in-flight save / running solve. */}
      <button aria-label="Save project"
        onClick={handleQuickSave}
        disabled={saveMut.isPending || busy || readOnly}
        title={readOnly
          ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE)
          : currentProject
          ? `Save “${currentProject}” (Ctrl+S) — overwrites the saved project & clears revert history`
          : 'Save (Ctrl+S) — you will be prompted to name the project'}
        className="flex items-center gap-1 px-2 py-1.5 rounded text-[11px] font-medium border border-border text-text hover:bg-border/30 transition-colors disabled:opacity-35 disabled:cursor-not-allowed"
      >
        {saveMut.isPending
          ? <Loader size={12} className="animate-spin" />
          : savedFlash
            ? <Check size={12} className="text-success" />
            : <Save size={12} />}
      </button>

      {/* Guided's one entry to sharing; Expert has it in the Workspace panel. */}
      {uiMode === 'guided' && currentProject && <ShareButton projectId={currentProject} className="shrink-0" />}

      <div className="flex-1 max-xl:h-8" />

      {/* One group, held at the right edge. On a narrow window it has its own row from
          the start, so that parts which load later do not push it there. */}
      <div className={`flex items-center gap-2 min-w-0 min-h-8 max-xl:flex-wrap max-xl:gap-y-1 ${uiMode === 'guided' ? 'max-md:w-full' : 'max-xl:w-full'} justify-end`}>
      {run?.reason}
      <RunsIndicator />
      {statusPill}

      {/* Run, the switch and what follows never shrink or part. Only fixed-width controls
          stand to the right of Run, so its right edge never moves. */}
      <div className="flex items-center gap-2 shrink-0">
      {run?.button}
      <UiModeSwitch />

      {/* Right panel toggle */}
      <button aria-label={rightPanelOpen ? 'Hide properties panel' : 'Show properties panel'}
        onClick={toggleRightPanel}
        className="ml-1 p-1.5 text-muted hover:text-text border border-transparent hover:border-border rounded transition-colors"
        title={rightPanelOpen ? 'Hide properties panel' : 'Show properties panel'}
      >
        {rightPanelOpen ? <PanelRightClose size={14} /> : <PanelRightOpen size={14} />}
      </button>

      <SettingsButton />

      {/* User menu — identity + assign members / back to projects / sign out.
          Auth mode only; the legacy single-user workbench has no account. */}
      {authEnabled && <UserMenu />}
      </div>
      </div>
    </header>
  )
}

// Guided / Expert segmented control (guided-mode spec §3.3). Rendered in both
// modes so the user can always switch back; a click is an explicit choice,
// which the new-project rule never overrides.
function UiModeSwitch() {
  const uiMode = useUIStore(s => s.uiMode)
  const setUiMode = useUIStore(s => s.setUiMode)
  const pick = (m: UiMode) => {
    setUiMode(m, { explicit: true })
    toast.success(uiModeToast(m))
  }
  return (
    <div
      data-testid="ui-mode-switch"
      role="group"
      aria-label="Interface mode"
      // Anchor absolute sr-only descriptions locally. Their static positions
      // otherwise escape the clipped workbench and widen the document.
      className="relative flex items-center h-7 p-0.5 rounded-md border border-border bg-bg-2"
    >
      {(['guided', 'expert'] as const).map(m => {
        const on = uiMode === m
        return (
          <button
            key={m}
            type="button"
            data-testid={`ui-mode-${m}`}
            aria-pressed={on}
            aria-describedby={`ui-mode-${m}-desc`}
            title={UI_MODE_TITLES[m]}
            onClick={() => pick(m)}
            className={`h-full px-2 rounded text-[10px] font-semibold transition-colors ${
              on ? 'bg-accent text-on-accent' : 'text-muted hover:text-text'
            }`}
          >
            {m === 'guided' ? 'Guided' : 'Expert'}
          </button>
        )
      })}
      {/* P30 (B9): the hover title as a sentence screen readers announce. */}
      {(['guided', 'expert'] as const).map(m => (
        <span key={m} id={`ui-mode-${m}-desc`} className="sr-only">{UI_MODE_TITLES[m]}</span>
      ))}
    </div>
  )
}
