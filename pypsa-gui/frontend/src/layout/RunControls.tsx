import { Play, Zap, Loader } from 'lucide-react'
import { useOpenProjectIsStudy, useOpenProjectKindPending } from '../hooks/useOpenProjectKind'
import { useBundleRunActive, BUNDLE_RUN_WORD, BUNDLE_RUN_BLOCKED } from '../api/useBundleRunActive'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSimulationStore, appLog } from '../store/simulationStore'
import { simulationApi, createLogStream, LIVE_LOG_ENDED } from '../api/simulation'
import { saveProjectQuietly } from '../utils/projectActions'
import { useSolveQueue, useEnqueueSolve, useAbortJob, activeJobForProject } from '../hooks/useSolveQueue'
import { isActive as isActiveJob } from '../api/solveQueue'
import { useProjectRun } from '../hooks/useProjectRun'
import { useHubStudy } from '../pages/hubDesign/useHubData'
import { STUDY_RUNNING_WORD, finishedStudyLabel } from '../utils/runStatus'
import { nk } from '../utils/queryKeys'
import { objectiveFigure, objectiveName } from '../pages/results/costBasis'
import { useStudyAbort, STUDY_ABORT_TITLE } from '../hooks/useStudyAbort'
import { useState, useRef, useEffect, useCallback } from 'react'
import { useUIStore } from '../store/uiStore'
import { NOT_SAVED_FOR_RESULTS } from '../components/StoredResultsDialog'
import { evaluateMutation, readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../utils/mutationGuard'
import type { FailureInfo } from '../api/types'
import toast from 'react-hot-toast'
import { useRunGate } from '../hooks/useRunGate'
import { useVerdictStudyEntry } from '../hooks/useVerdictStudyEntry'
import { useGoalStudy } from '../pages/hubDesign/useGoalStudy'
import { NOT_THE_DESIGN } from '../pages/hubDesign/runWords'
import { RULES_CHANGED_SENTENCE, useOnlyRulesChanged } from '../hooks/useOnlyRulesChanged'
import { staleKindsSentence, uncheckedKindsSentence, useStaleRunKinds, useUncheckedReason, useUncheckedRunKinds } from '../hooks/useStaleRunKinds'
import { openFlowTarget, openSectionInExpert, openThreeFutures } from './flowNavigation'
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

/** The Run button, its gate, the solve status and Abort of the header, moved here unchanged (order 14 of the
 *  new design); tasks 52 and 63 replace it. `busy` = a solve of this project is queued or going (not a study).
 *  Call it once in the app: it holds the log stream, starts asked-for runs and clears the solve lock on unmount. */
export function useRunControls() {
  const { status, setStatus, clearLog, appendLog } = useSimulationStore()
  const uiMode = useUIStore(s => s.uiMode)
  const { requestBottomTab, currentProject, readOnly, readOnlyReason } = useUIStore()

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

  return { run, statusPill, busy }
}
