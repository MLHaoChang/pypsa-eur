// Section 9 of an integrated design: the goal a run works for, the start, where the run is, and the stop. The same steps
// stand above the result while a run goes on (`IntegratedRunSteps`). Why a run cannot start, or ended without a result,
// is the backend's own sentence.
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, Square } from 'lucide-react'
import { designCheckKey, designGoalKey, designRunKey, integratedDesignApi, type DesignRun, type PlaceId, type RunStepId } from '../../api/integratedDesign'
import { formatApiDetail } from '../../api/client'
import { Btn } from '../../components/PageKit'
import { useDesignRun, useIntegratedDesign } from '../../hooks/useIntegratedDesign'
import { typedIn, useDesignGoalStore } from '../../store/designGoalStore'
import { useSimulationStore } from '../../store/simulationStore'
import { useUIStore } from '../../store/uiStore'
import { runWhen } from '../results/runWhen'
import { saveProjectQuietly } from '../../utils/projectActions'
import { IntegratedCheck, useDesignCheck } from './IntegratedCheck'

export const RUN_READ_FAILED = 'It is not known whether a design is running.'
export const RUN_START_FAILED = 'The run was not started. Try again.'
/** The backend names them all in one text; the list above has them with their links. */
export const RUN_IN_ITS_WAY = 'The run was not started. What is in its way is listed above.'
export const RUN_ONLY_IF = 'The project is saved and checked again first. The run starts only if nothing is in its way any more.'
export const RUN_NOT_SAVED = 'The run was not started, because the app could not save the project. Save the project, then start again.'
export const RUN_STOP_FAILED = 'The run was not stopped. Try again.'
export const RUN_WAITS = 'Waiting for its turn'
export const RUN_ONE_AT_A_TIME = 'The app runs one design at a time. This one starts by itself.'
/** The run has read its goal already; the page shows the project's goal of now. */
export const RUN_ITS_GOAL = 'This run works for the goal at its start. A change counts for the next run.'
/** When to use this run, beside the one of the reliability study. */
export const RUN_WHEN = 'Use it to find the cheapest upgrades that reach your goal.'
export const RUN_BESIDE = 'Other runs do not wait for this one, and you can go on working.'
export const RUN_AFTER_SOLVE = 'A solve of this project is running. The integrated design can start when it ends.'
export const RUN_GOAL_UNSAVED = 'You changed the goal and did not save it. A run uses the saved goal above.'
/** Before the first step has begun, and while the last one is put away. */
export const RUN_UNDER_WAY = 'The run is under way'
export const RUN_NOT_VALIDATED = 'A run cannot end as “Validated” yet: it has no load flow of the outages. The best end today is “Reliability goal reached” with “Not validated” beside it.'
const STEPS: Record<RunStepId, { name: string; text: string }> = {
  baseline: { name: 'Baseline', text: 'How reliable the site is without upgrades' },
  upgrade: { name: 'Upgrades', text: 'The cheapest units that reach the goal' },
  compliance: { name: 'Grid checks', text: 'The grid study on exactly that design' },
}
const WORDS = {
  waiting: ['Waiting', 'text-muted bg-muted/12'], running: ['Running', 'text-info bg-info/12'],
  done: ['Done', 'text-success bg-success/12'], failed: ['Not finished', 'text-danger bg-danger/12'],
} as const

const link = 'text-[11px] text-link underline underline-offset-2'
const note = 'text-[11.5px] leading-snug text-muted'

const kind = (error: unknown) =>
  (error as { response?: { data?: { detail?: { error_kind?: string } } } } | null)?.response?.data?.detail?.error_kind

/** The backend's sentence, where it refused; else the page's own. */
export const said = (error: unknown, own: string) => {
  const r = (error as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  return r?.status === 409 || r?.status === 422 ? formatApiDetail(r.data?.detail, own) : own
}

/** Whole minutes: the page asks every two seconds, and nobody needs the seconds of a long run. */
const soFar = (since: string): string => {
  const minutes = Math.floor((Date.now() - Date.parse(since)) / 60_000)
  return minutes >= 1 ? `${minutes.toLocaleString('en-US')} min so far` : 'Less than a minute so far'
}

const HEADING = 'integrated-run-now'
/** A button that goes away hands the focus on, so that the keyboard stays on the page. */
const focusHeading = () => document.getElementById(HEADING)?.focus()

/** The run that goes on: its steps, and the stop. */
export function IntegratedRunSteps({ project, run }: { project: string; run: DesignRun }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  // Null: not asked yet. The question takes the place of the button that had the focus, and gives it back.
  const [asked, setAsked] = useState<boolean | null>(null)
  const stop = useMutation({
    mutationFn: () => integratedDesignApi.stopRun(project),
    // Also after a refusal: the run may have ended a moment ago.
    onSettled: () => void qc.invalidateQueries({ queryKey: designRunKey(project) }),
  })
  const stopping = stop.isPending || stop.isSuccess
  const now = run.steps.findIndex(s => s.state === 'running')
  const counted = run.sets_done != null && !!run.sets
  const share = counted ? (run.sets_done! / run.sets!) * 100 : 0
  return (
    <section aria-label="Run of the integrated design" data-testid="integrated-run-steps" className="flex flex-col gap-2 rounded-card border border-border bg-panel p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div role="status">
            <h3 id={HEADING} tabIndex={-1} className="text-[14px] font-semibold text-text focus:outline-none">
              {run.state === 'queued' ? RUN_WAITS : now < 0 ? RUN_UNDER_WAY : `Step ${now + 1} of ${run.steps.length}: ${STEPS[run.steps[now].id].name.toLowerCase()}`}
            </h3>
          </div>
          {run.state === 'queued' && <p className={note}>{RUN_ONE_AT_A_TIME}</p>}
          <p className={note}>{RUN_BESIDE}</p>
          {run.started_at && <p className={note}>{soFar(run.started_at)}</p>}
        </div>
        {!readOnly && !asked && (
          <Btn autoFocus={asked === false} disabled={stopping} onClick={() => setAsked(true)}><Square size={11} aria-hidden /> {stopping ? 'Stopping…' : run.state === 'queued' ? 'Cancel the run' : 'Stop the run'}</Btn>
        )}
      </div>
      {asked && (
        <div className="flex flex-col gap-2 text-[12px] text-text">
          <p>{run.state === 'queued' ? 'The run has not begun yet. It gives up its place, and a new one waits behind the others.' : 'A stopped run keeps nothing, and a new one starts from the beginning.'}</p>
          <div className="flex gap-2">
            <Btn onClick={() => { setAsked(null); focusHeading(); stop.mutate() }}>{run.state === 'queued' ? 'Cancel the run' : 'Stop the run'}</Btn>
            <Btn autoFocus onClick={() => setAsked(false)}>{run.state === 'queued' ? 'Keep waiting' : 'Keep running'}</Btn>
          </div>
        </div>
      )}
      {stop.isError && <p role="alert" className="text-[12px] text-warn">{said(stop.error, RUN_STOP_FAILED)}</p>}
      <ol className="flex flex-col">
        {run.steps.map((s, i) => (
          <li key={s.id} aria-current={s.state === 'running' ? 'step' : undefined} className="flex gap-3 border-t border-border/60 py-2 text-[12px]">
            <span className="w-4 text-right font-mono text-muted" aria-hidden>{i + 1}</span>
            <div className="min-w-0 flex-1">
              <span className="font-semibold text-text">{STEPS[s.id].name}</span> <span className="text-muted">{STEPS[s.id].text}</span>
              {s.state === 'running' && counted && (run.sets_done! >= run.sets!
                ? <p className={`mt-1 ${note}`}>{run.sets === 1 ? 'The one combination is' : `All ${run.sets!.toLocaleString('en-US')} combinations are`} simulated once. What is still undecided is simulated again, more exactly.</p>
                : <>
                <div role="progressbar" aria-label="Combinations of units simulated" aria-valuemin={0} aria-valuemax={run.sets!} aria-valuenow={run.sets_done!}
                  className="mt-1.5 h-1.5 max-w-[320px] overflow-hidden rounded bg-border"><div className="h-full bg-info" style={{ width: `${share}%` }} /></div>
                <p className={`mt-1 ${note}`}>{run.sets_done!.toLocaleString('en-US')} of {run.sets!.toLocaleString('en-US')} combinations of units simulated once</p>
              </>)}
            </div>
            <span className={`self-start rounded-full px-2 py-0.5 text-[11px] font-semibold ${WORDS[s.state][1]}`}>{WORDS[s.state][0]}</span>
          </li>
        ))}
      </ol>
    </section>
  )
}

/** Why the last run gave no result, as long as no other one goes on. */
export function RunEnded({ run }: { run: DesignRun }) {
  if (run.state !== 'stopped' && run.state !== 'failed') return null
  const when = runWhen(run.ended_at)
  return <p role={run.state === 'failed' ? 'alert' : 'status'} data-testid="integrated-run-ended" className={`text-[12px] ${run.state === 'failed' ? 'text-danger' : 'text-warn'}`}>
    {run.reason}{run.state === 'failed' && run.ended_in && ` It ended in the step “${STEPS[run.ended_in].name}”${when ? `, ${when}` : ''}.`}
  </p>
}

/** The result page's sentence, on a page that shows no result. */
const ofLast = (text: string) => text.replace(/\bthis result\b/i, x => x[0] === 'T' ? 'The last result' : 'the last result')

type Ways = { changeGoal: () => void; seeResult: () => void; openPlace: (id: PlaceId) => void }

/** `changeGoal`, `seeResult` and `openPlace` open those pages. */
export function IntegratedRun(ways: Ways) {
  const project = useUIStore(s => s.currentProject)
  return project ? <RunOf key={project} project={project} {...ways} /> : null
}

function RunOf({ project, changeGoal, seeResult, openPlace }: Ways & { project: string }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  const { data: run, isError, on, refetch } = useDesignRun(project)
  const goal = useQuery({ queryKey: designGoalKey(project), queryFn: () => integratedDesignApi.goal(project), retry: false })
  const result = useIntegratedDesign()
  const listed = useDesignCheck(project, false).data?.reasons.some(x => x.blocks)
  const typed = useDesignGoalStore(s => typedIn(s, project) != null)
  const solving = useSimulationStore(s => s.status === 'running')
  const unsaved = useRef(false)
  const started = useRef(false)
  const start = useMutation({
    // As the header's Run: the project is saved first. A save that fails is no reason to stop here: the backend
    // compares the open project with the saved one, and says so when they differ.
    mutationFn: async () => {
      unsaved.current = !await saveProjectQuietly(project)
      return integratedDesignApi.startRun(project)
    },
    onSuccess: async now => {
      // A read that was on its way before the start would say that nothing runs.
      await qc.cancelQueries({ queryKey: designRunKey(project) })
      qc.setQueryData(designRunKey(project), now)
      started.current = true
    },
    // “Already running” is news about the run too.
    onError: () => void refetch(),
    // The start saved the project, so the check is of another one now.
    onSettled: () => void qc.invalidateQueries({ queryKey: designCheckKey(project) }),
  })
  const { reset } = start
  useEffect(() => {
    if (!on) return
    // Why an earlier start was refused is no news any more.
    reset()
    if (started.current) focusHeading()
    started.current = false
  }, [on, reset])
  return (
    <section aria-labelledby="integrated-run" className="flex flex-col gap-3 rounded-card border border-border bg-panel p-4">
      <header className="flex flex-col gap-1">
        <h2 id="integrated-run" className="text-[15px] font-semibold text-text">Integrated design</h2>
        <p className="text-[12px] text-muted">{RUN_WHEN}</p>
        <p className="text-[12px] text-text">
          {goal.data ? <><span className="font-semibold">Goal: </span>{goal.data.sentence}</> : goal.isError ? said(goal.error, 'The goal could not be read.') : 'Reading the goal…'}{' '}
          <button type="button" className={link} onClick={changeGoal}>Change the goal ›</button>
        </p>
        {run?.state === 'running' && <p className={note}>{RUN_ITS_GOAL}</p>}
        {typed && <p className="text-[12px] text-warn">{RUN_GOAL_UNSAVED}</p>}
        {goal.data?.no_reliability && <p className="text-[12px] text-warn">{goal.data.no_reliability}</p>}
      </header>
      {isError && <p role="alert" className="flex flex-wrap items-center gap-2 text-[12px] text-warn">{RUN_READ_FAILED} <Btn onClick={() => void refetch()}>Read it again</Btn></p>}
      {run && on ? <IntegratedRunSteps key={run.job_id} project={project} run={run} /> : (
        <>
          <ol className={`flex list-decimal flex-col gap-0.5 pl-5 ${note}`}>
            {Object.values(STEPS).map(s => <li key={s.name}><span className="font-semibold text-text">{s.name}:</span> {s.text}</li>)}
          </ol>
          <p className={note}>{RUN_NOT_VALIDATED}</p>
          {run && !start.isError && <RunEnded run={run} />}
          <IntegratedCheck project={project} openPlace={openPlace} />
          <div className="flex flex-wrap items-center gap-3">
            <Btn variant="primary" disabled={readOnly || solving || !run || start.isPending} onClick={() => start.mutate()}>
              <Play size={12} aria-hidden /> {start.isPending ? 'Starting…' : 'Run the integrated design'}
            </Btn>
            <span className={note}>{readOnly ? 'This project is read-only.' : solving ? RUN_AFTER_SOLVE : listed ? RUN_ONLY_IF : 'The project is saved first. A run can take half an hour or more; you can go on working.'}</span>
          </div>
          {start.isError && <p role="alert" className="text-[12px] text-warn">{unsaved.current && kind(start.error) === 'integrated_design_unsaved' ? RUN_NOT_SAVED
            : listed && kind(start.error) === 'integrated_design_refused' ? RUN_IN_ITS_WAY : said(start.error, RUN_START_FAILED)}</p>}
        </>
      )}
      {result.data?.answer && (
        <p className="text-[12px] text-text">
          {on ? 'The earlier result stays until this run ends.' : result.data.state === 'current' ? 'There is a result for the project as it is now.' : ofLast(result.data.text)}{' '}
          <button type="button" className={link} onClick={seeResult}>See the result ›</button>
        </p>
      )}
    </section>
  )
}
