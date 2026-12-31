import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  Search, X, FolderOpen, Camera, Save as SaveIcon, Settings2,
  TrendingUp, Clock, Zap, RotateCcw, LayoutDashboard,
  Sun, Moon, Rows2, Rows3, GitBranch, Layers, ListChecks, LayoutGrid, Users,
  SlidersHorizontal, MessageSquare, Compass, Gauge,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { toastBusyStudy } from '../utils/studySwitchToast'
import { Dialog } from './Dialog'
import { ConfirmDialog } from './ConfirmDialog'
import { useUIStore } from '../store/uiStore'
import { uiModeToast } from '../utils/uiMode'
import { networkApi } from '../api/network'
import { projectsApi } from '../api/projects'
import { appLog } from '../store/simulationStore'
import { invalidateNetworkQueries, saveProjectQuietly, formatRelativeTime, switchToProject } from '../utils/projectActions'
import { nk } from '../utils/queryKeys'
import { useLocalSettingsAvailable } from '../hooks/useLocalSettings'
import { useLLMSettingsAvailable } from '../hooks/useLLMSettings'
import { useOpenProjectIsStudy } from '../hooks/useOpenProjectKind'
import { useCatalogue } from '../catalogue/useCatalogue'
import { buildParameterIndex } from '../catalogue/searchIndex'
import { parameterRows, type PaletteAsset } from '../catalogue/parameterRows'
import { openParameter, takePaletteSeed } from '../catalogue/openParameter'
import { openGuide } from '../catalogue/guideStore'
import { newFrame } from '../frame/frameSwitch'
import { keysOf } from '../frame/keys'
import { shiftEnterLabel } from '../utils/platformKeys'
import type { Bus, Generator, Load, Line, Link, StorageUnit, Store, Transformer } from '../api/types'

/** "guided" -> "Guided": store values read as words in the "Currently: ..." subtitles. */
const capitalise = (word: string) => word.charAt(0).toUpperCase() + word.slice(1)

// ── Types ────────────────────────────────────────────────────────────────────

// Command "kinds" determine the row icon + group heading. They also drive
// the ⌘P pre-filter (only kind='project' commands shown).
export type CommandKind = 'action' | 'step' | 'project' | 'snapshot' | 'asset' | 'parameter'

export interface Command {
  id: string                    // stable key for the row
  kind: CommandKind
  title: string                 // primary text (matched against query)
  subtitle?: string             // secondary text (also matched)
  hint?: string                 // right-aligned hint (shortcut, last-saved, etc.)
  icon: React.ReactNode
  run: () => void | Promise<void>
  // Destructive commands declare their confirmation here rather than raising
  // their own dialog. The palette has TWO dispatch paths (Enter at the
  // keyboard handler, click on the row), so a confirm built into a command's
  // `run` would have to be right in one place while the gate that matters is
  // whichever path the user actually took. Declaring it makes `runCommand`
  // the single chokepoint, and makes the next destructive command opt IN by
  // description instead of by remembering.
  confirm?: { title: string; message: string; confirmLabel: string }
  // A row that only informs (a parameter with no asset in the project): muted,
  // aria-disabled, and Enter or a click does nothing.
  disabled?: boolean
  // A Parameters row: Shift+Enter opens its entry in the Parameter guide. A row
  // marked `guideOnly` has no field to open, so Enter opens the guide too.
  guide?: () => void
  guideOnly?: boolean
}

// Open mode — drives the placeholder + result filter. The 'projects' mode is
// the ⌘P "project switcher" surface; the palette stays a single component but
// shows a focused subset of commands.
export type PaletteMode = 'all' | 'projects'

// ── Public API ───────────────────────────────────────────────────────────────

// Mounted once at the app root. The store owns open/mode state so any
// component (e.g. AppHeader, Sidebar) can trigger the palette without prop
// drilling. Keyboard shortcuts ⌘K / ⌘P live in a separate effect on App.tsx
// — this component just renders when openMode is non-null.
export default function CommandPalette() {
  const openMode = useUIStore(s => s.paletteMode)
  const setOpenMode = useUIStore(s => s.setPaletteMode)
  // Pending confirmation lives HERE, not in PaletteShell: confirming closes
  // the palette (a destructive prompt should not sit on top of a live search
  // list), and PaletteShell unmounts with it. Held one level up, the dialog
  // survives that close.
  const [pending, setPending] = useState<Command | null>(null)

  if (openMode === null && pending === null) return null
  return (
    <>
      {openMode !== null && (
        <PaletteShell
          mode={openMode}
          onClose={() => setOpenMode(null)}
          onRequestConfirm={cmd => { setPending(cmd); setOpenMode(null) }}
        />
      )}
      {pending?.confirm && (
        <ConfirmDialog
          open
          title={pending.confirm.title}
          message={pending.confirm.message}
          confirmLabel={pending.confirm.confirmLabel}
          danger
          onConfirm={() => { const cmd = pending; setPending(null); void cmd.run() }}
          onCancel={() => setPending(null)}
        />
      )}
    </>
  )
}

// ── Shell ────────────────────────────────────────────────────────────────────

function PaletteShell({ mode, onClose, onRequestConfirm }: {
  mode: PaletteMode
  onClose: () => void
  onRequestConfirm: (cmd: Command) => void
}) {
  // A jump that needs the user to pick an asset opens the palette on its query.
  const [query, setQuery] = useState(() => takePaletteSeed())
  const [selectedIdx, setSelectedIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  // Auto-focus the search input on mount. PaletteShell is a child of Dialog,
  // so this passive effect commits before Dialog's own initial-focus effect
  // (children-before-parents); Dialog then sees the panel already contains
  // document.activeElement and skips its own "focus first focusable" step.
  // Real focus trap, backdrop dismissal, and Escape are now Dialog's job.
  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  // Build commands. useCommands hook pulls from the various caches and
  // returns a flat, already-grouped list. We then fuzzy-filter on the query.
  const all = useCommands(mode)
  const parameters = useParameterCommands(mode, query)
  const filtered = useMemo(() => [...fuzzyFilter(all, query), ...parameters], [all, query, parameters])

  // Group results by kind for visual separation. Order is fixed to match
  // user expectations: actions first, then projects, then snapshots, then
  // assets (which tend to be numerous).
  const groups = useMemo(() => {
    const order: CommandKind[] = mode === 'projects'
      ? ['project']
      : ['action', 'project', 'snapshot', 'asset', 'parameter']
    const out: Array<{ kind: CommandKind; rows: Command[] }> = []
    for (const k of order) {
      const rows = filtered.filter(c => c.kind === k)
      if (rows.length) out.push({ kind: k, rows })
    }
    return out
  }, [filtered, mode])
  // The rows in the order they render: the selection index and Enter both read this.
  const ordered = useMemo(() => groups.flatMap(g => g.rows), [groups])

  // Selection starts on the first row that can run: a disabled "None in this project"
  // row never starts selected. Typing or a mode change resets it there; rows arriving
  // later move it only off a row that is gone or disabled, so an arrow-key choice stays.
  const firstEnabled = (rows: Command[]) => Math.max(0, rows.findIndex(c => !c.disabled))
  const orderedRef = useRef(ordered)
  orderedRef.current = ordered
  useEffect(() => { setSelectedIdx(firstEnabled(orderedRef.current)) }, [query, mode])
  useEffect(() => {
    setSelectedIdx(i => (ordered[i] && !ordered[i].disabled ? i : firstEnabled(ordered)))
  }, [ordered])

  // Single dispatch chokepoint for BOTH the Enter path and the click path.
  // A destructive command is refused here or nowhere.
  const runCommand = useCallback((cmd: Command) => {
    if (cmd.disabled) return
    if (cmd.confirm) { onRequestConfirm(cmd); return }
    void cmd.run()
    onClose()
  }, [onRequestConfirm, onClose])

  const listId = useId()
  const optionId = (idx: number) => `${listId}-opt-${idx}`

  const onKey = useCallback((e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setSelectedIdx(i => Math.min(ordered.length - 1, i + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setSelectedIdx(i => Math.max(0, i - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const cmd = ordered[selectedIdx]
      if (cmd && e.shiftKey && cmd.guide) { cmd.guide(); onClose(); return }
      if (cmd) runCommand(cmd)
    }
  }, [ordered, selectedIdx, runCommand, onClose])

  return (
    <Dialog
      open
      onClose={onClose}
      aria-label={mode === 'projects' ? 'Switch project' : 'Command palette'}
      z={500}
      data-no-panel-close
      className="fixed inset-0 flex items-start justify-center pt-[12vh]"
      panelClassName="bg-bg rounded-lg shadow-2xl w-[640px] max-w-[92vw] max-h-[70vh] flex flex-col overflow-hidden border border-border"
    >
      {/* Search input row */}
      <div className="flex items-center gap-2 px-3 py-2.5 border-b border-border">
        <Search size={14} className="text-muted shrink-0" />
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={onKey}
          role="combobox"
          aria-expanded
          aria-haspopup="listbox"
          aria-autocomplete="list"
          aria-controls={listId}
          aria-activedescendant={ordered[selectedIdx] ? optionId(selectedIdx) : undefined}
          aria-label={mode === 'projects' ? 'Switch project' : 'Search commands'}
          placeholder={mode === 'projects'
            ? 'Switch project…'
            : 'Type a command, project, snapshot, or asset name…'}
          className="flex-1 bg-transparent text-sm focus:outline-none placeholder:text-muted/60"
        />
        <button
          onClick={onClose}
          className="text-muted hover:text-text transition-colors shrink-0"
          title="Close (Esc)"
        >
          <X size={14} />
        </button>
      </div>

      {/* Results body */}
      <div id={listId} role="listbox" aria-label={mode === 'projects' ? 'Projects' : 'Commands'} className="flex-1 min-h-0 overflow-y-auto">
        {filtered.length === 0 && (
          <div className="text-xs text-muted text-center py-8 px-6">
            No matches. Try a different query.
          </div>
        )}
        {(() => {
          // Pre-compute a flat array index so the keyboard selection across
          // groups maps to the right row in the rendered list.
          let runningIdx = 0
          return groups.map(g => (
            <div key={g.kind} role="group" aria-label={GROUP_LABELS[g.kind]}>
              <div aria-hidden="true" className="text-[9px] font-semibold uppercase tracking-wide text-muted/70 px-3 pt-2 pb-1">
                {GROUP_LABELS[g.kind]}
              </div>
              {g.rows.map(cmd => {
                const idx = runningIdx++
                const active = idx === selectedIdx
                return (
                  <button
                    key={cmd.id}
                    id={optionId(idx)}
                    role="option"
                    aria-selected={active}
                    tabIndex={-1}
                    onClick={() => runCommand(cmd)}
                    onMouseEnter={() => { if (!cmd.disabled) setSelectedIdx(idx) }}
                    aria-disabled={cmd.disabled || undefined}
                    className={`w-full flex items-center gap-2.5 px-3 py-1.5 text-left transition-colors ${
                      active ? 'bg-accent/10' : cmd.disabled ? '' : 'hover:bg-panel'
                    }${cmd.disabled ? ' opacity-60 cursor-default' : ''}`}
                  >
                    <span className={`shrink-0 ${active ? 'text-accent' : 'text-muted'}`}>
                      {cmd.icon}
                    </span>
                    <span className="flex-1 min-w-0">
                      <span className="block text-[12px] text-text truncate">{cmd.title}</span>
                      {cmd.subtitle && (
                        <span className="block text-[10px] text-muted truncate">{cmd.subtitle}</span>
                      )}
                    </span>
                    {cmd.hint && (
                      <span className="text-[10px] text-muted/70 font-mono shrink-0 ml-2">
                        {cmd.hint}
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          ))
        })()}
      </div>

      {/* Footer hint */}
      <div className="flex items-center gap-3 px-3 py-1.5 border-t border-border text-[10px] text-muted/70 font-mono shrink-0">
        <span>↑↓ navigate</span>
        {ordered[selectedIdx]?.guideOnly
          ? <span>⏎ open guide</span>
          : !ordered[selectedIdx]?.disabled && <span>⏎ select</span>}
        {ordered[selectedIdx]?.guide && !ordered[selectedIdx]?.guideOnly && <span>{shiftEnterLabel()} guide</span>}
        <span>esc close</span>
        <span className="ml-auto">{filtered.length} result{filtered.length === 1 ? '' : 's'}</span>
      </div>
    </Dialog>
  )
}

const GROUP_LABELS: Record<CommandKind, string> = {
  action: 'Actions',
  step: 'Pages', // only in the new frame's search (layout/NewSearch.tsx)
  project: 'Projects',
  snapshot: 'Snapshots',
  asset: 'Assets',
  parameter: 'Parameters',
}

// Asset queries — only fetched when user opens palette in 'all' mode so
// first-load isn't paying for them. Each component class is a separate
// query so they hit the React Query cache shared with the asset tables.
// The asset rows and the Parameters rows read the same lists.
function usePaletteAssets(mode: PaletteMode, currentProject: string | null) {
  const enableAssets = mode === 'all'
  const { data: buses = [] }        = useQuery({ queryKey: nk(currentProject, 'buses'),         queryFn: networkApi.getBuses,         enabled: enableAssets, staleTime: 30_000 })
  const { data: generators = [] }   = useQuery({ queryKey: nk(currentProject, 'generators'),    queryFn: networkApi.getGenerators,    enabled: enableAssets, staleTime: 30_000 })
  const { data: loads = [] }        = useQuery({ queryKey: nk(currentProject, 'loads'),         queryFn: networkApi.getLoads,         enabled: enableAssets, staleTime: 30_000 })
  const { data: lines = [] }        = useQuery({ queryKey: nk(currentProject, 'lines'),         queryFn: networkApi.getLines,         enabled: enableAssets, staleTime: 30_000 })
  const { data: links = [] }        = useQuery({ queryKey: nk(currentProject, 'links'),         queryFn: networkApi.getLinks,         enabled: enableAssets, staleTime: 30_000 })
  const { data: storageUnits = [] } = useQuery({ queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits,  enabled: enableAssets, staleTime: 30_000 })
  const { data: stores = [] }       = useQuery({ queryKey: nk(currentProject, 'stores'),        queryFn: networkApi.getStores,        enabled: enableAssets, staleTime: 30_000 })
  const { data: transformers = [] } = useQuery({ queryKey: nk(currentProject, 'transformers'),  queryFn: networkApi.getTransformers,  enabled: enableAssets, staleTime: 30_000 })
  return { buses, generators, loads, lines, links, storageUnits, stores, transformers }
}

// The "Parameters" source (expert-catalogue §4.3): catalogue entries ranked by
// `searchIndex`, not the fuzzy scorer, each shown on the project's assets of its
// class. Only for a typed query; Enter opens the field in either mode, Shift+Enter
// the entry in the Parameter guide.
export function useParameterCommands(mode: PaletteMode, query: string): Command[] {
  const currentProject = useUIStore(s => s.currentProject)
  const { buses, generators, loads, lines, links, storageUnits, stores, transformers } = usePaletteAssets(mode, currentProject)
  const catalogue = useCatalogue(mode === 'all')
  const index = useMemo(() => (catalogue ? buildParameterIndex(catalogue.entries) : null), [catalogue])
  const rows = useMemo(() => {
    if (mode !== 'all' || !catalogue || !index || !query.trim()) return []
    const byClass: Record<string, readonly PaletteAsset[]> = {
      Bus: buses, Generator: generators, Load: loads, Line: lines, Link: links,
      StorageUnit: storageUnits, Store: stores, Transformer: transformers,
    } as unknown as Record<string, readonly PaletteAsset[]>
    return parameterRows(query, index, catalogue, byClass)
  }, [mode, catalogue, index, query, buses, generators, loads, lines, links, storageUnits, stores, transformers])
  // Shift+Enter records the row's field as where the guide came from (its "Open on" hides over it).
  const fieldOf = useMemo(() => new Map((catalogue?.entries ?? []).map(e => [e.id, e.model_name])), [catalogue])
  return useMemo(() => rows.map(r => ({
      id: r.id,
      kind: 'parameter' as const,
      title: r.title,
      subtitle: r.subtitle,
      hint: r.hint,
      icon: <Gauge size={12} />,
      disabled: !r.target && !r.guideOnly,
      guideOnly: r.guideOnly,
      guide: () => openGuide(r.entryId, null, fieldOf.get(r.entryId)),
      run: () => { if (r.target) openParameter(r.target); else if (r.guideOnly) openGuide(r.entryId) },
    })), [rows, fieldOf])
}

// ── Command sources ──────────────────────────────────────────────────────────

// Aggregates commands from various places — store actions, network queries,
// project/snapshot queries. Each `useQuery` is keyed exactly like the
// consumers in the rest of the app so we hit cached results when the user
// opens the palette during normal browsing.
export function useCommands(mode: PaletteMode): Command[] {
  const qc = useQueryClient()
  const navigate = useNavigate()
  // Per-field zustand selectors instead of `useUIStore()` for the whole store.
  // The bare hook subscribes the component to *every* slice — meaning unrelated
  // updates (canvasMode, sidebarMode, resultsSnapshotIdx, …) re-render the
  // palette and rebuild the entire command list (N asset rows). With selectors
  // we only re-render on the slices we actually read.
  const currentProject       = useUIStore(s => s.currentProject)
  const setCurrentProject    = useUIStore(s => s.setCurrentProject)
  const setProjectName       = useUIStore(s => s.setProjectName)
  const setSelectedComponent = useUIStore(s => s.setSelectedComponent)
  const setHighlightedComponent = useUIStore(s => s.setHighlightedComponent)
  const openRightPanel       = useUIStore(s => s.openRightPanel)
  const setSlidePanel        = useUIStore(s => s.setSlidePanel)
  const setCompareRailOpen   = useUIStore(s => s.setCompareRailOpen)
  const markProjectSaved     = useUIStore(s => s.markProjectSaved)
  const setProjectSwitchInProgress = useUIStore(s => s.setProjectSwitchInProgress)
  const theme                = useUIStore(s => s.theme)
  const density              = useUIStore(s => s.density)
  const toggleTheme          = useUIStore(s => s.toggleTheme)
  const toggleDensity        = useUIStore(s => s.toggleDensity)
  const uiMode               = useUIStore(s => s.uiMode)
  const setUiMode            = useUIStore(s => s.setUiMode)
  // Same gate the Sidebar row uses (Task 15: EITHER surface reachable) —
  // shares each hook's own cached query, so this costs no extra request.
  const localSettingsAvailable = useLocalSettingsAvailable()
  const llmSettingsAvailable   = useLLMSettingsAvailable()
  const settingsAvailable    = newFrame() || localSettingsAvailable || llmSettingsAvailable

  // Project list — shared cache with App.tsx + Sidebar.
  const { data: projects = [] } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
    staleTime: 10_000,
  })

  // Snapshots for the active project — empty list while no project is open.
  const { data: snapshots = [] } = useQuery({
    queryKey: ['snapshots-list', currentProject],
    queryFn: () => currentProject
      ? projectsApi.listSnapshots(currentProject)
      : Promise.resolve([]),
    enabled: !!currentProject,
    staleTime: 5_000,
  })

  const { buses, generators, loads, lines, links, storageUnits, stores, transformers } = usePaletteAssets(mode, currentProject)
  const isStudy = useOpenProjectIsStudy()

  return useMemo(() => {
    const cmds: Command[] = []

    // ── Actions ──────────────────────────────────────────────────────────
    if (mode === 'all') {
      cmds.push(
        {
          id: 'act-save',
          kind: 'action',
          title: 'Save project',
          subtitle: currentProject ?? 'Will prompt for a name',
          hint: keysOf('save').join(' '),
          icon: <SaveIcon size={14} />,
          run: async () => {
            if (!currentProject) {
              toast('Use header Save button — it prompts for a name')
              return
            }
            if (!(await saveProjectQuietly(currentProject, true))) {
              toast.error(`Could not save “${currentProject}”. The Save button in the header says why.`)
              return
            }
            qc.invalidateQueries({ queryKey: nk(currentProject, 'undoInfo') })
            qc.invalidateQueries({ queryKey: ['projects'] })
            toast.success(`Saved · ${currentProject}`)
          },
        },
        {
          // The assistant was reachable only by mouse, from one sidebar
          // button — for the feature whose spec is about being present.
          id: 'act-assistant',
          kind: 'action',
          title: 'Toggle the assistant',
          subtitle: 'Ask about the open network, drive tools, get taken to the view',
          hint: keysOf('assistant').join(' '),
          icon: <MessageSquare size={14} />,
          run: () => {
            const ui = useUIStore.getState()
            ui.setAssistantDockOpen(!ui.assistantDockOpen)
          },
        },
        {
          id: 'act-overview',
          kind: 'action',
          title: 'Open project overview',
          subtitle: 'KPI summary, recent activity, issues count',
          icon: <LayoutDashboard size={14} />,
          run: () => setSlidePanel('overview'),
        },
        {
          id: 'act-scenarios',
          kind: 'action',
          title: 'Open scenarios panel',
          subtitle: 'Branch / switch between scenario variants of this project',
          icon: <GitBranch size={14} />,
          run: () => setSlidePanel('scenarios'),
        },
        {
          id: 'act-compare',
          kind: 'action',
          title: 'Compare scenarios',
          subtitle: 'Side-by-side KPI / dispatch / objective diff',
          icon: <Layers size={14} />,
          run: () => { setSlidePanel('results'); setCompareRailOpen(true) },
        },
        {
          id: 'act-snapshots',
          kind: 'action',
          title: 'Open snapshots panel',
          icon: <Camera size={14} />,
          run: () => setSlidePanel('snapshots'),
        },
        {
          id: 'act-results',
          kind: 'action',
          title: 'Open results panel',
          icon: <TrendingUp size={14} />,
          run: () => setSlidePanel('results'),
        },
        // A Study has no network: these four act on one (pio/12).
        ...(isStudy ? [] : [
        {
          id: 'act-solvequeue',
          kind: 'action',
          title: 'Open solve queue',
          subtitle: 'Queue saved projects to solve sequentially in the background',
          icon: <ListChecks size={14} />,
          run: () => setSlidePanel('solveQueue'),
        },
        {
          id: 'act-solver',
          kind: 'action',
          title: 'Open solver settings',
          icon: <Settings2 size={14} />,
          run: () => setSlidePanel('simparams'),
        },
        {
          id: 'act-horizon',
          kind: 'action',
          title: 'Open model horizon',
          icon: <Clock size={14} />,
          run: () => setSlidePanel('horizon'),
        },
        {
          id: 'act-issues',
          kind: 'action',
          title: 'Open issues panel',
          subtitle: 'Validate the current network without solving',
          icon: <Zap size={14} />,
          run: () => setSlidePanel('issues'),
        },
        ] as Command[]),
        {
          id: 'act-projects-home',
          kind: 'action',
          title: 'Projects home',
          // The one entry point for a new project (its create wizard lives
          // there). The palette never resets the open network itself: a
          // "New project" row here once did, with no confirmation (UX-flow
          // audit finding 12). The subtitle is matched, so "new project" finds it.
          subtitle: 'Create a new project, or browse, import or duplicate one',
          icon: <LayoutGrid size={14} />,
          run: () => navigate('/projects'),
        },
        {
          id: 'act-workspace-panel',
          kind: 'action',
          title: 'Open workspace panel',
          subtitle: 'Ownership, edit lock, scenario tree and members',
          icon: <Users size={14} />,
          run: () => setSlidePanel('workspace'),
        },
        {
          id: 'act-toggle-theme',
          kind: 'action',
          // Title describes the NEXT state so the user understands what
          // pressing Enter will do, not just what's currently selected.
          title: theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme',
          subtitle: `Currently: ${capitalise(theme)}`,
          icon: theme === 'light' ? <Moon size={14} /> : <Sun size={14} />,
          run: () => {
            toggleTheme()
            toast.success(`${theme === 'light' ? 'Dark' : 'Light'} theme on`)
          },
        },
        {
          id: 'act-toggle-density',
          kind: 'action',
          title: density === 'comfortable' ? 'Switch to compact density' : 'Switch to comfortable density',
          subtitle: `Currently: ${capitalise(density)}`,
          icon: density === 'comfortable' ? <Rows3 size={14} /> : <Rows2 size={14} />,
          run: () => {
            toggleDensity()
            toast.success(`${density === 'comfortable' ? 'Compact' : 'Comfortable'} density on`)
          },
        },
        {
          // Guided-mode spec §3.3 — same action as the header switch: an
          // explicit choice. Titled by the next state, like the theme entry.
          id: 'act-ui-mode',
          kind: 'action',
          title: uiMode === 'guided' ? 'Switch to Expert mode' : 'Switch to Guided mode',
          subtitle: `Currently: ${capitalise(uiMode)}`,
          icon: uiMode === 'guided' ? <SlidersHorizontal size={14} /> : <Compass size={14} />,
          run: () => {
            const next = uiMode === 'guided' ? 'expert' : 'guided'
            setUiMode(next, { explicit: true })
            toast.success(uiModeToast(next))
          },
        },
      )
      // Desktop-only: its routes 404 on a web deployment, and setSlidePanel
      // would still open a half-width panel whose body renders null (the
      // pane itself hides on the same condition). Gate here too, or ⌘K is a
      // second door into the blank-panel state the Sidebar row already guards
      // against. Shares useLocalSettings' cached query — no extra request.
      if (settingsAvailable) {
        cmds.push({
          id: 'act-settings',
          kind: 'action',
          title: 'Open settings',
          icon: <SlidersHorizontal size={14} />,
          run: () => setSlidePanel('settings'),
        })
      }
    }

    // ── Projects ─────────────────────────────────────────────────────────
    // All known projects on disk, plus the active one if missing (defensive).
    for (const p of projects) {
      const isCurrent = p.name === currentProject
      cmds.push({
        id: `proj-${p.name}`,
        kind: 'project',
        title: p.name,
        subtitle: isCurrent ? 'Currently open' : 'Switch to this project',
        hint: formatRelativeTime(p.created_at) ?? undefined,
        icon: <FolderOpen size={14} className={isCurrent ? 'text-accent' : ''} />,
        run: async function openProject() {
          if (isCurrent) {
            toast('Already on this project', { icon: '·' })
            return
          }
          // B8 instant switch: activate (pointer swap) + re-key reactive
          // queries to the target's RETAINED cache — no component-table
          // refetch. switchToProject owns the abort + outgoing-save + swap.
          const tId = toast.loading(`Opening “${p.name}”…`)
          setProjectSwitchInProgress(true)
          try {
            const r = await switchToProject(p.name, qc)
            switch (r.status) {
              case 'switched':
                appLog('INFO', `Opened '${p.name}' via command palette`)
                toast.success(`Opened “${p.name}”`, { id: tId })
                break
              case 'noop':
              case 'stayed':
                toast.dismiss(tId)
                break
              case 'abort-failed':
                toast.error('Could not abort the running simulation. Try again in a moment.', { id: tId })
                break
              case 'busy-solve':
                toast.error(`Finish or abort the running solve on “${currentProject}” first.`, { id: tId })
                break
              case 'busy-study':
                toastBusyStudy(r, openProject, tId)
                break
              case 'not-found':
                toast.error(`“${p.name}” no longer exists`, { id: tId })
                break
              case 'error':
                toast.error(`Could not open “${p.name}”`, { id: tId })
                appLog('ERROR', `Palette open '${p.name}': ${r.message}`)
                break
            }
          } finally {
            setProjectSwitchInProgress(false)
          }
        },
      })
    }

    if (mode === 'projects') return cmds

    // ── Snapshots (active project only) ──────────────────────────────────
    for (const s of snapshots) {
      cmds.push({
        id: `snap-${s.id}`,
        kind: 'snapshot',
        title: s.label || s.id,
        subtitle: `${s.bus_count} buses · ${s.snapshot_count} snapshots${s.has_results ? ' · solved' : ''}`,
        hint: formatRelativeTime(s.created_at) ?? undefined,
        icon: <RotateCcw size={14} />,
        confirm: {
          title: 'Restore snapshot?',
          message: `“${s.label || s.id}” will REPLACE the current network. `
            + 'Any unsaved changes are lost.',
          confirmLabel: 'Restore',
        },
        run: async () => {
          if (!currentProject) return
          const tId = toast.loading(`Restoring “${s.label || s.id}”…`)
          try {
            await projectsApi.restoreSnapshot(currentProject, s.id)
            invalidateNetworkQueries(qc, currentProject)
            qc.invalidateQueries({ queryKey: ['snapshots-list', currentProject] })
            markProjectSaved(currentProject)
            toast.success(`Restored “${s.label || s.id}”`, { id: tId })
          } catch (e) {
            toast.error('Restore failed', { id: tId })
            appLog('ERROR', `Palette restore: ${String((e as Error).message ?? e)}`)
          }
        },
      })
    }

    // ── Assets ───────────────────────────────────────────────────────────
    // Aggregate everything into typed rows. We capture the type + name so
    // selecting an asset row navigates the existing UI (right-panel
    // selection + the relevant bottom-tab).
    const pushAsset = (type: string, name: string, sub: string) => {
      cmds.push({
        id: `asset-${type}-${name}`,
        kind: 'asset',
        title: name,
        subtitle: `${type} · ${sub}`,
        icon: <span className="text-[10px] font-mono">{type[0]}</span>,
        run: () => {
          setSelectedComponent({ type, name })
          openRightPanel()
          setHighlightedComponent({ type, name })
        },
      })
    }
    for (const b of buses as Bus[]) {
      pushAsset('Bus', b.name, `${b.v_nom ?? '?'} kV${b.carrier && b.carrier !== 'AC' ? ` · ${b.carrier}` : ''}`)
    }
    for (const g of generators as Generator[]) {
      pushAsset('Generator', g.name, `${g.carrier ?? '?'} · ${g.p_nom ?? 0} MW @ ${g.bus}`)
    }
    for (const l of loads as Load[]) {
      pushAsset('Load', l.name, `${l.p_set ?? 0} MW @ ${l.bus}`)
    }
    for (const ln of lines as Line[]) {
      pushAsset('Line', ln.name, `${ln.bus0} → ${ln.bus1}`)
    }
    for (const k of links as Link[]) {
      pushAsset('Link', k.name, `${k.bus0} → ${k.bus1}${k.carrier ? ` · ${k.carrier}` : ''}`)
    }
    for (const su of storageUnits as StorageUnit[]) {
      pushAsset('Storage', su.name, `${su.p_nom ?? 0} MW · ${su.max_hours ?? '?'} h @ ${su.bus}`)
    }
    for (const st of stores as Store[]) {
      pushAsset('Store', st.name, `${st.e_nom ?? 0} MWh @ ${st.bus}`)
    }
    for (const t of transformers as Transformer[]) {
      pushAsset('Transformer', t.name, `${t.bus0} → ${t.bus1}`)
    }

    return cmds
  }, [
    mode, projects, snapshots,
    buses, generators, loads, lines, links, storageUnits, stores, transformers,
    qc, currentProject, navigate,
    // Setters are stable references from zustand so they don't trigger
    // re-runs in practice, but listing them documents the closure's surface.
    setCurrentProject, setProjectName, setSelectedComponent,
    setHighlightedComponent, openRightPanel, setSlidePanel, setCompareRailOpen, markProjectSaved,
    setProjectSwitchInProgress,
    theme, density, toggleTheme, toggleDensity,
    uiMode, setUiMode,
    settingsAvailable, isStudy,
  ])
}

// ── Fuzzy filter ─────────────────────────────────────────────────────────────

// Lightweight subsequence-with-bonus scorer. Avoids pulling in a fuse.js-class
// dependency for a feature this small — we already match VS Code-style well
// enough on the typical 50-200-row command set. Score 0 = no match.
function score(needle: string, hay: string): number {
  if (!needle) return 1
  const n = needle.toLowerCase()
  const h = hay.toLowerCase()
  // Substring is the cheapest strong signal.
  const idx = h.indexOf(n)
  if (idx !== -1) {
    // Earlier matches and word-boundary matches score higher.
    const wordStart = idx === 0 || /[\s_-]/.test(h[idx - 1] ?? '')
    return 1000 - idx + (wordStart ? 500 : 0) + (n.length * 5)
  }
  // Fallback: subsequence match. Each character contributes a smaller
  // score; consecutive matches get a bonus.
  let s = 0
  let hi = 0
  let lastHit = -2
  for (let ni = 0; ni < n.length; ni++) {
    while (hi < h.length && h[hi] !== n[ni]) hi++
    if (hi === h.length) return 0
    s += hi - lastHit === 1 ? 8 : 2
    lastHit = hi
    hi++
  }
  return s
}

/** The most hits `fuzzyFilter` keeps, unless asked for more. */
export const HIT_LIMIT = 50

export function fuzzyFilter(cmds: Command[], query: string, limit = HIT_LIMIT): Command[] {
  if (!query.trim()) {
    // No query: keep the original order — actions first, then projects, etc.
    // (Final grouping in the renderer handles section ordering anyway.)
    return cmds
  }
  return cmds
    .map(c => ({ c, s: Math.max(score(query, c.title), score(query, c.subtitle ?? '') * 0.6) }))
    .filter(x => x.s > 0)
    .sort((a, b) => b.s - a.s)
    .slice(0, limit)
    .map(x => x.c)
}
