import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { networkApi } from '../api/network'
import { simulationApi } from '../api/simulation'
import { useSimulationStore } from '../store/simulationStore'
import { solveProgressLabel } from '../utils/solveProgress'
import { useUIStore } from '../store/uiStore'
import { RELOAD_NEEDED } from '../utils/projectReplaced'
import { nk } from '../utils/queryKeys'
import { formatRelativeTime } from '../utils/projectActions'
import { useBundleRunActive, BUNDLE_RUN_WORD } from '../api/useBundleRunActive'
import { useProjectRun } from '../hooks/useProjectRun'
import { STUDY_RUNNING_WORD } from '../utils/runStatus'
import { objectiveBasis, objectiveFigure, objectiveName } from '../pages/results/costBasis'

/** The dot's title when the project is unsaved with no undoable edit (finance-2 walkthrough 04). */
export const UNSAVED_UNCOUNTED = 'Changes not yet saved, including ones the app made itself, such as a solve'

const STATUS_COLORS: Record<string, string> = {
  idle: 'text-muted', running: 'text-warn', completed: 'text-success',
  failed: 'text-danger', aborted: 'text-muted',
}

function fmtElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const mm = Math.floor(total / 60)
  const ss = total % 60
  return `${mm}:${ss.toString().padStart(2, '0')}`
}

export default function StatusBar() {
  const { status, objective, solveTime, runStartedAt, logLines } = useSimulationStore()
  const clearResults = useSimulationStore(s => s.clearResults)
  const projectName = useUIStore(s => s.projectName)
  const currentProject = useUIStore(s => s.currentProject)
  const autosaveEnabled = useUIStore(s => s.autosaveEnabled)
  const lastSavedByProject = useUIStore(s => s.lastSavedByProject)

  // DC 37c: a bundle stage runs outside the solver, so `status` stays idle; the bar names it.
  const bundleRunning = useBundleRunActive(currentProject)
  const { data: meta } = useQuery({ queryKey: nk(currentProject, 'meta'), queryFn: networkApi.getMeta })
  // Snapshots are invalidated by every import / load / time-series upload —
  // staleTime: 0 makes the count update immediately when the cache is busted.
  const { data: snaps } = useQuery({
    queryKey: nk(currentProject, 'snapshots'),
    queryFn: networkApi.getSnapshots,
    staleTime: 0,
  })
  // Unsaved-edits indicator. The undo depth is the count of mutations since
  // the last explicit Save (which clears the stack as a checkpoint).
  const { data: undoInfo, isError: undoErrored } = useQuery({
    queryKey: nk(currentProject, 'undoInfo'),
    queryFn: networkApi.undoInfo,
    refetchInterval: 3000,
    staleTime: 0,
  })
  // ADR-0001 applies to the save-state dot as much as to a figure: defaulting
  // a failed poll to depth 0 renders "Project is up-to-date" — a claim that
  // the user's work is safe, made from an answer we never received. The
  // unknown state is its own state, and it is the one worth being loud about.
  // A project that was replaced on the server has no known save state either.
  const replaced = useUIStore(s => s.projectReplaced !== null && s.projectReplaced === s.currentProject)
  const dirtyUnknown = undoErrored || replaced
  // `unsaved` covers solver results too; `depth` stays the count below, which
  // is a question about EDITS and still correctly reads 0 after a solve.
  const dirty = !dirtyUnknown && !!undoInfo?.unsaved
  const dirtyCount = undoInfo?.depth ?? 0

  // Stale-results detection. A topology edit on a solved network makes the
  // backend clear the solver dispatch, but the in-memory store still shows the
  // last solve's "Completed · €X". Poll /status while we believe results exist
  // (terminal status; edits are blocked during a run, and idle has nothing to
  // invalidate) and watch dispatch freshness. On a fresh→non-fresh transition
  // the results were invalidated by an edit: clear the stale display + tell the
  // user to re-run. Reuses the simulationStatus query key (deduped with Results).
  const watchDispatch = status === 'completed' || status === 'failed'
  const { data: liveStatus, dataUpdatedAt: liveAt } = useQuery({
    queryKey: nk(currentProject, 'simulationStatus'),
    queryFn: simulationApi.getStatus,
    // Fetched once on mount even when idle, so the objective survives a reload
    // (control-strategy 07); polling stays limited to the watched states.
    enabled: !!currentProject,
    refetchInterval: watchDispatch ? 3000 : false,
  })
  const prevDispatchRef = useRef<string | null>(null)
  // Reset the transition baseline whenever the active project changes — a
  // switch must not look like a fresh→cleared edit on the new project.
  useEffect(() => { prevDispatchRef.current = null }, [currentProject])
  // Only answers fetched while watching form the baseline. Other views share
  // this query key (the 3D site view polls it always; SnapshotPicker reads
  // it), so the cache can hold a 'fresh' from before an edit the status bar
  // never saw; taken as the baseline, a later solve failure would toast
  // "Results cleared" and clear the failure (Phase 2 WP4 gate).
  const watchFromRef = useRef<number | null>(null)
  useEffect(() => {
    watchFromRef.current = watchDispatch ? Date.now() : null
    prevDispatchRef.current = null
  }, [watchDispatch])
  useEffect(() => {
    const d = liveStatus?.dispatch
    if (!d) return
    if (watchFromRef.current == null || liveAt < watchFromRef.current) return
    const prev = prevDispatchRef.current
    prevDispatchRef.current = d
    if (prev === 'fresh' && d !== 'fresh' && (status === 'completed' || status === 'failed')) {
      clearResults()
      toast('Results cleared — the network changed since the last solve. Re-run to refresh.',
        { icon: '↻', duration: 6000 })
    }
  }, [liveStatus?.dispatch, liveAt, status, clearResults])

  // Re-render every minute so "Saved Xm ago" updates without polling backend.
  const [, setTick] = useState(0)
  useEffect(() => {
    const id = setInterval(() => setTick(t => t + 1), 60_000)
    return () => clearInterval(id)
  }, [])

  // Live elapsed timer while a solve runs: tick once per second ONLY when
  // running (no idle interval). `nowMs` drives the mm:ss display below.
  const [nowMs, setNowMs] = useState(() => Date.now())
  useEffect(() => {
    if (status !== 'running') return
    setNowMs(Date.now())
    const id = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(id)
  }, [status])
  const elapsedStr = status === 'running' && runStartedAt != null
    ? fmtElapsed(nowMs - runStartedAt)
    : null

  // A reliability study runs outside the solver status: the header pill's condition and words, so the two agree.
  const projectRun = useProjectRun()
  const studying = status !== 'running' && !bundleRunning && projectRun != null && projectRun.jobId == null
    && !projectRun.queued
  const showRunning = status === 'running' || bundleRunning || studying
  const color = bundleRunning || studying ? STATUS_COLORS.running : STATUS_COLORS[status] ?? 'text-muted'
  // The last solve's objective, read from /simulation/status (set after every
  // solve and after a reload); the store's value covers a reconnect. In the one
  // money notation (utils/money.ts). Only a fresh dispatch has a figure: an
  // edit clears the solve (the backend drops the objective and the app toasts
  // "Results cleared"), so the bar reads "—" as Results reads "Not run yet"
  // (control-strategy 07).
  const solvedObjective = liveStatus
    ? (liveStatus.dispatch === 'fresh' ? liveStatus.objective ?? null : null)
    : objective
  const objStr = objectiveFigure(solvedObjective) ?? '—'
  // Before the status is read its basis is not known: a plain name, never "LP objective" for what may be a
  // myopic run's system cost (GK B3 on #2140).
  const figureName = liveStatus ? objectiveName(liveStatus) : 'Objective'

  // Prefer the UI store's project name (set on import/load/save) over PyPSA's
  // internal n.name, which defaults to "Unnamed Network" when not explicitly
  // assigned. Fall back to meta.name only when neither store value is set.
  const displayName = currentProject || projectName || meta?.name || 'Untitled'
  const lastSavedIso = currentProject ? lastSavedByProject[currentProject] ?? null : null
  const relative = formatRelativeTime(lastSavedIso)
  // Status text for the project saved-state: dirty wins over saved (a save 5m
  // ago is irrelevant once the user has made new edits).
  // Depth 0 and unsaved: a write the undo stack does not count (a solve, a
  // re-derived cost) is unsaved, so no count: "0 unsaved changes" read as clean.
  const savedLine = replaced ? RELOAD_NEEDED : dirty
    ? (dirtyCount === 0 ? 'Unsaved changes'
      : dirtyCount === 1 ? '1 unsaved change' : `${dirtyCount} unsaved changes`)
    : relative ? `Saved ${relative}`
    : null

  return (
    <div role="region" aria-label="Project status" tabIndex={0}
      className="relative flex items-center gap-3 px-3 h-6 border-t border-border text-[10.5px] font-mono shrink-0 overflow-x-auto whitespace-nowrap [scrollbar-width:thin]"
      style={{ background: 'linear-gradient(180deg, var(--color-bg-2) 0%, var(--color-panel) 100%)' }}
    >
      {/* 1px white hairline highlight along the top edge — design system detail */}
      <span
        aria-hidden
        className="absolute inset-x-0 top-0 h-px pointer-events-none"
        style={{ background: 'linear-gradient(90deg, transparent, color-mix(in srgb, var(--color-on-accent) 50%, transparent) 50%, transparent)' }}
      />
      {/* Solver status */}
      <span className={`flex items-center gap-1 ${color}`}>
        <span className={`inline-block w-1.5 h-1.5 rounded-full bg-current ${showRunning ? 'animate-pulse motion-reduce:animate-none' : ''}`} />
        {studying ? <span role="status" data-testid="study-run">{STUDY_RUNNING_WORD}</span>
          : bundleRunning && status !== 'running' ? 'Running' : status.charAt(0).toUpperCase() + status.slice(1)}
        {bundleRunning && status !== 'running' && <span role="status" data-testid="bundle-run">· {BUNDLE_RUN_WORD}</span>}
        {status === 'running' && <span role="status" data-testid="solve-stage">· {solveProgressLabel(logLines)}</span>}
        {elapsedStr && <span className="tabular-nums" aria-hidden="true" title="Elapsed solve time">· {elapsedStr}</span>}
      </span>
      <span className="text-border">|</span>

      {/* Project name + dirty dot */}
      <span className="flex items-center gap-1.5">
        <span
          aria-hidden
          className="inline-block w-1.5 h-1.5 rounded-full shrink-0"
          style={{ background: dirtyUnknown ? 'var(--color-muted)' : dirty ? 'var(--color-warn)' : 'var(--color-success)' }}
          title={replaced ? 'Unknown save state — the project was replaced; reload it'
            : dirtyUnknown ? 'Unknown save state — could not reach the backend to check for unsaved edits'
            : dirty ? (dirtyCount === 0 ? UNSAVED_UNCOUNTED
              : `${dirtyCount} unsaved edit${dirtyCount === 1 ? '' : 's'}`) : 'Project is up-to-date'}
        />
        <span className="text-muted">{displayName}</span>
      </span>

      {savedLine && (
        <>
          <span className="text-border">|</span>
          <span className="text-muted">{savedLine}</span>
        </>
      )}

      <span className="text-border">|</span>
      <span className="text-muted">
        Autosave {autosaveEnabled ? 'on' : 'off'}
      </span>

      <span className="text-border">|</span>
      <span className="text-muted">{snaps?.count ?? 0} snapshots</span>

      {/* Template-e2e 18: the figure names its basis (the LP objective, discounted or not, or under
          myopic/rolling the horizon system cost), as the Results Summary does. */}
      <span className="ml-auto text-muted" data-testid="statusbar-objective"
        title={solvedObjective != null && liveStatus ? `${figureName}: ${objectiveBasis(liveStatus)}. Results › Summary says how it relates to the total system cost.` : undefined}>
        {figureName}: {objStr}
        {solvedObjective != null && liveStatus?.objective_discounted_to != null && ` (discounted to ${liveStatus.objective_discounted_to})`}
      </span>
      {solveTime != null && <span className="text-muted">{solveTime}s</span>}
    </div>
  )
}
