// The Guided Run (design §3.3: one Run): in section 9, Readiness and run. It
// starts the reliability study with the goal set on the Goal card (the stored
// goal, filled in by the backend), through the same `buildGoalFreeStudyBody`
// the Expert panel uses. Disabled exactly when the
// flow's verdict (`useRunGate('all')`) or the study's own inputs say it would
// be refused; the reason is shown, never a silent grey button.
//
// Running / failed / aborted are read from the study record (P24-BE gate
// N2), and the running line is this component's own text — never the review
// route's chat-oriented message (N3).
import { useEffect, useRef } from 'react'
import { Loader2, Play, Square } from 'lucide-react'
import { useRunGate } from '../../../hooks/useRunGate'
import { formatElapsed, useElapsed } from '../../../hooks/useElapsed'
import { STUDY_ABORT_TITLE } from '../../../hooks/useStudyAbort'
import { ScopeGate } from '../../../components/flowScope/ScopeGate'
import { useVerdictStudyEntry } from '../../../hooks/useVerdictStudyEntry'
import { useGoalStudy } from '../useGoalStudy'
import { RUN_THE_STUDY, STUDY_WHEN } from '../runWords'
import { STEPS_MAX, STEPS_MIN } from '../studySteps'
import { useUIStore } from '../../../store/uiStore'
import { useSimulationStore } from '../../../store/simulationStore'
import { useHubDesignStore } from '../hubDesignStore'
import { LoopDrawing } from '../../results/LoopDrawing'

export const RELIABILITY_OUT_OF_SCOPE =
  'Outside scope: add Reliability goal & study (below) to run the study.'

export function GoalStudyRun() {
  const viewerReadOnly = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const gate = useRunGate('all')
  const solveGate = useRunGate('optimisation')
  const {
    project, study, running, templateUnknown, refetchTemplate, vollMissing, built, run, abort, aborting, problem,
    steps,
  } = useGoalStudy()
  // The scope (W4a): with Reliability › goal & study off, the study is not run.
  const { reliabilityOn, goalOpt, solveOnly } = useVerdictStudyEntry()
  // The title follows ScopeGate's branch: "add…" only where the sub-option can
  // be added; where it isn't offered, the registry's reason.
  const outOfScopeTitle = goalOpt && goalOpt.status !== 'available'
    ? (goalOpt.reason ? `Not offered for this site: ${goalOpt.reason}` : 'Not offered for this site.')
    : RELIABILITY_OUT_OF_SCOPE
  // A site with no reliability study to run (generation-only) has one Run, the
  // optimisation: the header's gated Run, so the gate and the save are the
  // same (owner decision GENONLY-RUN-1).
  const status = study?.status
  const again = status === 'failed' || status === 'aborted' || status === 'done'
  const pipeline = study?.report?.pipeline
  // Plain words, and a count only when the record has one. A running record
  // carries its live count (template-e2e 69), so a 0 from the record is a
  // real count: no step has finished yet. A missing count is never shown as 0.
  const budget = pipeline?.budget_solves ?? study?.budget_solves
  const live = pipeline?.solves_consumed ?? study?.solves_consumed
  // The highest count seen for this run, never past the budget: a stale poll
  // never moves the line back (UX 36).
  const highest = useRef<{ run?: number | null; n?: number }>({})
  if (highest.current.run !== (study?.started_at ?? null)) highest.current = { run: study?.started_at ?? null }
  if (budget && typeof live === 'number') {
    highest.current.n = Math.max(highest.current.n ?? 0, Math.min(live, budget))
  }
  const count = budget ? highest.current.n : undefined
  const elapsed = formatElapsed(useElapsed(running))
  // The pill's words (#2130): "Running study…", then the count when there is one.
  const runningText = (typeof count === 'number'
    ? `Running study… ${count} of ${budget} calculation steps`
    : budget ? `Running study… (up to ${budget} calculation steps)` : 'Running study…')
    + ` · ${elapsed} elapsed`

  // "Go to Readiness and run ›" in section 10 asks for the Run block: scroll to it once it is on screen.
  const runBlockRequest = useUIStore(s => s.runBlockScrollRequest)
  const clearRunBlockRequest = useUIStore(s => s.clearRunBlockScrollRequest)
  useEffect(() => {
    if (!runBlockRequest) return
    document.querySelector('[data-testid="hub-run"]')?.scrollIntoView?.({ block: 'center' })
    clearRunBlockRequest()
  }, [runBlockRequest, clearRunBlockRequest])

  if (solveOnly) {
    return <OptimisationRun blocked={solveGate.blocked} reason={solveGate.reason} hasProject={!!project} />
  }

  return (
    <div data-testid="hub-run" className="flex flex-col gap-2">
      <p className="text-[12px] text-muted">{STUDY_WHEN}</p>
      <StepsField steps={steps} disabled={viewerReadOnly || running} />
      {!running && steps.timeNote && <p data-testid="hub-run-time" className="text-[11px] text-warn">{steps.timeNote}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" data-testid="hub-run-start"
          onClick={() => run.mutate()}
          disabled={viewerReadOnly || running || run.isPending || built.body === null || vollMissing || !project
            || templateUnknown || gate.blocked || !reliabilityOn}
          title={templateUnknown ? 'The template could not be read: retry below.'
            : !reliabilityOn ? outOfScopeTitle : undefined}
          className="inline-flex items-center gap-1.5 rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50">
          {/* While aborting, the pill says so; the button stops spinning (template-e2e 59 item 3, UX). */}
          {running && !aborting ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
          {running ? (aborting ? RUN_THE_STUDY : 'Studying…') : again ? `${RUN_THE_STUDY} again` : RUN_THE_STUDY}
        </button>
        {running && (
          <>
            {/* While the abort is pending the study still runs; say it is stopping (template-e2e 59 item 3). */}
            <span data-testid="hub-run-running" className="text-[12px] text-muted">
              {aborting ? 'Aborting study…' : runningText}
            </span>
            <button type="button" data-testid="hub-run-abort" onClick={() => abort.mutate()}
              disabled={aborting}
              title={STUDY_ABORT_TITLE}
              className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] text-muted hover:border-danger hover:text-danger">
              <Square size={10} /> {aborting ? 'Aborting…' : 'Abort'}
            </button>
            {!aborting && <LoopDrawing drawing={study?.drawing} testId="hub-run-drawing" />}
          </>
        )}
      </div>
      {!reliabilityOn && (
        <ScopeGate card="reliability" option="goal_study" testId="hub-run-out-of-scope">{null}</ScopeGate>
      )}
      {templateUnknown && (
        <p data-testid="hub-run-template-error" className="flex flex-wrap items-center gap-2 text-[12px] text-warn">
          This project's recommended settings could not be read, so the study cannot start
          with them yet.
          <button type="button" data-testid="hub-run-template-retry"
            onClick={() => void refetchTemplate()}
            className="rounded border border-warn/60 px-2 py-0.5 text-[11px] hover:bg-warn/10">
            Retry
          </button>
        </p>
      )}
      {problem && <p data-testid="hub-run-blocked" className="text-[12px] text-warn">{problem}</p>}
      {!running && status === 'failed' && (
        <p data-testid="hub-run-error" className="text-[12px] text-danger">
          The last study failed: {study?.error ?? 'no reason was given'}
        </p>
      )}
      {!running && status === 'aborted' && (
        <p data-testid="hub-run-error" className="text-[12px] text-warn">
          Stopped before the end: the results cover only the parts that finished.
        </p>
      )}
    </div>
  )
}

/** "Calculation steps" (template-e2e 09 (a)): the study size before the Run, with the template's
 *  recommendation (or the pack's own) beside it, and a muted hint when the size cuts stages short.
 *  While a study runs it is disabled and says nothing more: the running line states the state. */
function StepsField({ steps, disabled }: {
  steps: ReturnType<typeof useGoalStudy>['steps']; disabled: boolean
}) {
  // A recommendation that leaves stages out gives the template's reason (owner decision
  // TE0912-HORIZON-1: a study of a few minutes rather than every stage).
  const note = steps.recommended != null
    ? `Recommended for this template: ${steps.recommended}${steps.recommendedShort ? ', a quicker first study' : ''}`
    : steps.packSteps != null ? `Default: ${steps.packSteps}` : null
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <label htmlFor="hub-run-steps" className="text-text">Calculation steps</label>
        <input id="hub-run-steps" data-testid="hub-run-steps" type="number" inputMode="numeric"
          min={STEPS_MIN} max={STEPS_MAX} step={1}
          value={steps.text} placeholder={steps.packSteps != null ? String(steps.packSteps) : undefined}
          onChange={e => steps.set(e.target.value)}
          disabled={disabled} aria-invalid={steps.invalid || undefined}
          aria-describedby={note ? 'hub-run-steps-note' : undefined}
          className="w-14 rounded border border-border bg-bg px-1.5 py-0.5 text-[12px] tabular-nums disabled:opacity-50" />
        {note && <span id="hub-run-steps-note" data-testid="hub-run-steps-note" className="text-[11px] text-muted">{note}</span>}
      </div>
      <p data-testid="hub-run-steps-hint" aria-live="polite" className="text-[11px] text-muted">
        {disabled ? null : steps.hint}
      </p>
    </div>
  )
}

/** The Run of a site that has no reliability study (generation-only): the
 *  optimisation, started through the header's gated Run. Guided hides that
 *  Run, so this is the Guided entry point; it shows the run's own state and
 *  where the result is. Stopping a run stays with the run-progress package. */
function OptimisationRun({ blocked, reason, hasProject }: {
  blocked: boolean; reason: string | null; hasProject: boolean
}) {
  const viewerReadOnly = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const status = useSimulationStore(s => s.status)
  const setStep = useHubDesignStore(s => s.setStep)
  const running = status === 'running'
  const elapsed = formatElapsed(useElapsed(running))
  return (
    <div data-testid="hub-run" className="flex flex-col gap-2">
      <button type="button" data-testid="hub-run-solve" onClick={() => requestRunSolve()}
        disabled={!hasProject || blocked || running || viewerReadOnly}
        className="inline-flex items-center gap-1.5 self-start rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50">
        {running ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
        {running ? 'Running…' : status === 'idle' ? 'Run the optimisation' : 'Run the optimisation again'}
      </button>
      <p data-testid="hub-run-solve-why" className="text-[12px] text-muted">
        This site has no reliability study to run: the run is the optimisation, which sizes and dispatches the assets.
      </p>
      {running && (
        <p data-testid="hub-run-running" className="text-[12px] text-muted">Running… · {elapsed} elapsed</p>
      )}
      {!running && blocked && (
        <p data-testid="hub-run-blocked" className="text-[12px] text-warn">{reason}</p>
      )}
      {status === 'completed' && (
        <p data-testid="hub-run-finished" className="flex flex-wrap items-center gap-2 text-[12px] text-text">
          The optimisation finished.
          <button type="button" data-testid="hub-run-open-results"
            onClick={() => setStep('results', { user: true })}
            className="text-text underline underline-offset-2 hover:text-accent">
            Open the results ›
          </button>
        </p>
      )}
      {(status === 'failed' || status === 'aborted') && (
        <p data-testid="hub-run-error" className="text-[12px] text-warn">
          {status === 'failed' ? 'The optimisation failed.' : 'The optimisation was stopped.'}
        </p>
      )}
    </div>
  )
}
