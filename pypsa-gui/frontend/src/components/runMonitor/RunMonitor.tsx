// Study harness issue 08: the LC-23 plan card for a harness run (design §10,
// "Monitor"). The stage rows, the current stage expanded (its gate rules,
// loop round, budgets used), what waits for the user, Pause and Stop. Guided
// and Expert show the same card; Expert adds the ids in a closed Details.
// The card never switches panels on its own: every jump is the user's "›"
// click, through the mode-aware openers (`openFlowTargetInPlace` in Guided,
// `openFlowTarget` in Expert) so "Back to …" works (UX condition 6). Stop is
// an inline second step (UX ruling B).
import { useCallback, useEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import {
  decideResearch, getRun, pauseRun, presentRun, resumeRun, stopRun,
  type GateRule, type ResearchRow, type RunMonitorView, type RunPpaPrice, type RunStage,
} from '../../api/runMonitor'
import { useChatStore } from '../../store/chatStore'
import { useUIStore, type SlidePanel } from '../../store/uiStore'
import { openPanel } from '../../pages/results/openPanel'
import { PANEL_SECTION } from '../../layout/flowSections'
import { manualNavigation } from '../../utils/navigationEpoch'
import {
  FACT_WORDS, STAGE_STATUS_WORDS, factUnit, stageWords, stopWords, when, type RunFix,
  GAP_WORDS,
} from './runWords'
import { runUnderReview } from './planReview'
import RevisionDrafts from './RevisionDrafts'
import { fmtCurrency } from '../../utils/format'
import { useChatProfiles } from '../../hooks/useChatProfiles'

const POLL_MS = 4000
const PRESENT_EVERY_MS = 60_000
const OVER = new Set(['completed', 'cancelled'])

/** Open a panel on the user's click, through the shared mode-aware opener
 *  (in place over the cards in Guided, the panel in Expert), with "Back to <origin>". */
function open(panel: SlidePanel): void {
  manualNavigation()
  openPanel(PANEL_SECTION[panel] ?? 'results', panel)
}

/** The `error_kind` of a refused run call, or null (network error, other shape). */
function errorKind(err: unknown): string | null {
  return isAxiosError(err) ? (err.response?.data as { detail?: { error_kind?: string } })?.detail?.error_kind ?? null : null
}

/** The facts whose `reason` is written for the reader. The other reasons carry internal words and stay out. */
const REASON_IN_WORDS = new Set(['process.motor_start'])
const LOOP_FACT = 'adequacy.loop.converged'
/** The same for the loop's rule, by the reason's name (`run_gates._loop_converged`). */
const LOOP_REASONS = new Set([
  'goal_undecided', 'feeder_hours_unknown', 'search_stopped', 'search_failed',
  'guided_margin_out_of_date', 'guided_margin_not_applied',
])

function guidedResultWords(rule: GateRule): string | undefined {
  if (rule.fact === LOOP_FACT && rule.verdict === 'pass' && rule.reason?.startsWith('Guided result: ')) {
    return rule.reason
  }
  return undefined
}

/** Why a rule doesn't pass, where the server wrote it for the reader: a missed reliability goal names the way on (E4-13). */
function reasonWords(r: GateRule): string | undefined {
  if (r.fact === LOOP_FACT) {
    return r.verdict === 'fail' || LOOP_REASONS.has(String(r.value)) ? r.reason : guidedResultWords(r)
  }
  return r.verdict === 'not_evaluated' && REASON_IN_WORDS.has(r.fact) ? r.reason : undefined
}

/** A gate rule in words; a failing counted rule adds its count:
 *  "Every load is connected · 1 unconnected load group". A passing rule's
 *  name already says its count ("The model has no errors"). */
function ruleWords(r: GateRule): string {
  const counted = r.verdict !== 'pass' && typeof r.value === 'number' && Number.isFinite(r.value)
  const unit = counted ? r.unit ?? factUnit(r.fact, r.value as number) : undefined
  const value = counted ? ` · ${r.value}${unit ? ` ${unit}` : ''}` : ''
  return `${FACT_WORDS[r.fact] ?? 'A check'}${value}`
}

/** The email about an ended agent loop (`loop.notice`, issue 25) in words; none until it was claimed. */
function loopNoticeWords(view: RunMonitorView): { text: string; failed: boolean } | null {
  const n = view.run?.loop?.notice
  if (!n || n.sent === null || n.sent === undefined) return null
  if (n.sent) return { text: 'An email told you the run needs you.', failed: false }
  if (n.error === 'uncertain') return { text: 'The email may not have been sent. The run waits for you here.', failed: true }
  const why = n.error === 'no_address' ? 'your account has no email address'
    : n.error === 'no_mailer' ? 'no mail sender is configured on this server'
    : 'sending failed'
  return { text: `No email sent: ${why}. The run waits for you here.`, failed: true }
}

function Budgets({ view }: { view: RunMonitorView }) {
  // A paused run says its expiry once, as "Unattended approval expires …".
  const paused = view.run?.status === 'paused' && view.envelope?.state === 'granted'
  const b = view.monitor.budgets
  const parts = [b.cost_eur.unmetered ? 'Cost could not be counted'
    : b.cost_eur.limit > 0 ? `Cost ${fmtCurrency(b.cost_eur.used)} of ${fmtCurrency(b.cost_eur.limit)}`
    : `Cost ${fmtCurrency(b.cost_eur.used)} · no cost cap`]
  // Issue 24: a call whose usage was lost counts toward the cap at its upper bound. The metered
  // cost never contains it, so this is "Plus", and it stays when the cost could not be counted.
  const n = b.reserved?.at_bound ?? 0
  if (n > 0) {
    parts.push(n === 1 ? 'Plus 1 model call with no usage report, counted at its upper bound'
      : `Plus ${n} model calls with no usage report, counted at their upper bound`)
  }
  if (b.solves) parts.push(`Solves ${b.solves.used} of ${b.solves.of}`)
  if (b.research_eur) parts.push(`Web research ${fmtCurrency(b.research_eur.used)} of ${fmtCurrency(b.research_eur.limit)}`)
  if (b.expires_at && !paused) parts.push(`Expires ${when(b.expires_at)}`)
  return <div data-testid="run-budgets">{parts.join(' · ')}</div>
}

/** What research did not find at this stage, by name, and that the template's value stays. */
function ResearchStops({ stage, view, only }: { stage: string; view: RunMonitorView; only?: string }) {
  return <>{(view.monitor.research?.steps ?? [])
    .filter(s => s.stage === stage && RESEARCH_STOP[s.status] && s.gaps.length && (!only || s.status === only))
    .map(s => <div key={s.status} data-testid="run-research-step" data-status={s.status}>
      {RESEARCH_STOP[s.status]}: {s.gaps.map(g => gapWords(g)).join(', ')} {s.gaps.length === 1
        ? 'stays as the template has it' : 'stay as the template has them'}.</div>)}</>
}

function CurrentStage({ stage, view }: { stage: RunStage; view: RunMonitorView }) {
  return <div className="ml-4 mt-0.5 space-y-0.5 text-muted" data-testid="run-current-stage">
    {(stage.gate ?? []).map((r, i) => <div key={i} data-testid="run-gate-rule" data-verdict={r.verdict}>
      {ruleWords(r)} · <span className={r.verdict === 'pass' ? 'text-text' : 'text-amber-400'}>
        {r.verdict === 'pass' ? 'pass' : r.verdict === 'not_evaluated' ? 'not evaluated' : 'fail'}</span>
      {reasonWords(r) && <span data-testid="run-gate-reason">. {reasonWords(r)}</span>}
    </div>)}
    {stage.loop && <div data-testid="run-loop">Round {stage.loop.round} of {stage.loop.of}</div>}
    <ResearchStops stage={stage.stage} view={view} />
    <Budgets view={view} />
  </div>
}

/** Study harness 14 S-C: the PPA price, as the backend words it. A price not
 *  evaluated or out of date is amber with its reason, never a pass. */
function PpaPrice({ ppa }: { ppa: RunPpaPrice }) {
  const amber = ppa.state === 'not_evaluated' || ppa.state === 'out_of_date'
  return <div data-testid="run-ppa" data-state={ppa.state} className="mt-1 rounded border border-border p-2">
    <div className="font-medium">{ppa.title}</div>
    <div data-testid="run-ppa-text" className={amber ? 'text-amber-400' : 'text-text'}>{ppa.text}</div>
    <ul className="text-muted">{ppa.lines.map((line, i) => <li key={i} data-testid="run-ppa-line">{line}</li>)}</ul>
  </div>
}

// A run that waits on the user, not one that stopped.
// LC-48e: what a run whose resume the goal-switch guard refused waits for,
// read now on the server (`_held_view`); the task named by its title only.
function heldWords(active: { title: string | null; status: string }): string {
  const named = active.title ? `\u201c${active.title}\u201d` : 'the chat\u2019s other task'
  if (active.status === 'ended') return `Your answer is saved. ${active.title ? named : 'The chat\u2019s other task'} has ended; ask to resume the run.`
  const why = active.status === 'unreadable'
    ? 'which can\u2019t be read here because it belongs to another project or needs repair'
    : active.status === 'waiting_job' ? 'which waits on a job' : 'which is still running'
  return `Your answer is saved. This run waits for ${named}, ${why}; ask to resume the run once it ends.`
}

const WAITS = new Set(['waiting_card', 'waiting_research_confirm'])

// Study harness issue 09: what a research step that ended early says, and each gap's name.
const RESEARCH_STOP: Record<string, string> = {
  cap_reached: 'Research stopped at its cost cap',
  not_available: 'This model has no web search',
  error: 'Research did not finish',
}
// No profile has an explore range gap yet (issue 29), so an unknown range says "A range".
const gapWords = (gap: string, ranged = false) => GAP_WORDS[gap] ?? (ranged ? 'A range' : 'A value')

/** The research card: one researched value beside its source, for the user to
 *  use or reject. A value is written only after this, each write on its own card. */
function ResearchCard({ row, others, busy, onDecide }: {
  row: ResearchRow; others: number; busy: boolean
  onDecide: (verdict: 'confirmed' | 'rejected') => void
}) {
  const sourced = row.source === 'sourced' && row.url
  const usable = row.confirmable && sourced
  // Issue 29: an explore gap's sourced range is read by a case, never written.
  const thing = row.range ? 'range' : 'value'
  return <div data-testid="run-research-card" className="mt-1 rounded border border-border p-2">
    <div className="font-medium">{gapWords(row.gap, !!row.range)} found on the web</div>
    <div data-testid="run-research-value">
      {row.range ? `${row.range.low}–${row.range.high}` : row.value} {row.unit} <span className="text-muted">({row.basis}{row.jurisdiction ? `, ${row.jurisdiction}` : ''})</span>
    </div>
    {sourced ? <>
      <a href={row.url} target="_blank" rel="noopener noreferrer" className="text-link underline underline-offset-2 break-all"
        data-testid="run-research-source">{row.title || row.url}</a>
      <blockquote data-testid="run-research-quote" className="my-1 border-l-2 border-border pl-2 italic">“{row.quote}”</blockquote>
    </> : <div data-testid="run-research-unverified" className="text-warn">Unverified source: not used</div>}
    {others > 0 && <div className="text-muted" data-testid="run-research-others">
      {others} other {others === 1 ? 'source' : 'sources'} for this {thing}: using this one rejects {others === 1 ? 'it' : 'them'}.</div>}
    <div className="mt-1 flex gap-3">
      {usable && <button type="button" disabled={busy} data-testid="run-research-use"
        className="text-link underline underline-offset-2 disabled:opacity-40" onClick={() => onDecide('confirmed')}>Use this {thing}</button>}
      <button type="button" disabled={busy} data-testid="run-research-reject"
        className="text-muted hover:text-text disabled:opacity-40" onClick={() => onDecide('rejected')}>Reject</button>
    </div>
    {usable && (row.range
      ? <p className="text-muted">Using it lets a case explore this range. Nothing is written to the model.</p>
      : <p className="text-muted">Using it adds it to the Library and attaches it
        {GAP_WORDS[row.gap] ? ` to the ${GAP_WORDS[row.gap].toLowerCase()}` : ''}, each on its own card.</p>)}
  </div>
}

/** A link that goes somewhere (a panel, the Envelope section, the assistant): "›". */
function Link({ children, onClick, disabled, testId }: {
  children: string; onClick: () => void; disabled?: boolean; testId?: string
}) {
  return <button type="button" disabled={disabled} onClick={onClick} data-testid={testId} data-run-link=""
    className="text-link underline underline-offset-2 disabled:opacity-40">{children} ›</button>
}

/** An action in place (resume, retry): no "›". */
function Action({ children, onClick, disabled }: { children: string; onClick: () => void; disabled?: boolean }) {
  return <button type="button" disabled={disabled} onClick={onClick}
    className="text-link underline underline-offset-2 disabled:opacity-40">{children}</button>
}

/** A run stopped because its model can't be used: why, and the model Resume
 *  goes on with, named before anything is sent to it. */
function ModelStop({ problem, busy, onResume }: { problem: string; busy: boolean; onResume: (profileId: string) => void }) {
  const profiles = useChatProfiles().data
  const chosen = useChatStore((s) => s.profileId ?? s.boundProfileId) ?? profiles?.active_profile_id
  const next = profiles?.profiles.find(p => p.id === chosen)
  // A model that can't be used either would only stop the run again: no button for it.
  const ready = next?.run_ready === true
  const how = problem.endsWith('It has no key') ? 'Add its key in Settings or choose another model'
    : problem.startsWith('The app has no price for ') ? 'Set its price in Settings, Assistant model, or choose another model'
      : next && !ready ? 'Choose another model' : 'Choose a model'
  return <>
    <p className="text-muted" data-testid="run-model-problem">
      {`${problem}. No other model was asked. ${how} in the chat\u2019s model menu, then resume the run.`}</p>
    {next && ready && <Action disabled={busy} onClick={() => onResume(next.id)}>{`Resume with ${next.label}`}</Action>}
  </>
}

export default function RunMonitor({ task, disabled, disabledReason, onRequest }: {
  /** The run's view as the tool result carried it; refreshed from the server. */
  task: Record<string, unknown>; disabled: boolean; onRequest: (text: string) => void
  /** Why a chat-sent click (Continue) cannot work now, in words; shown beside it. */
  disabledReason?: string
}) {
  const guided = useUIStore((s) => s.uiMode) === 'guided'
  const taskId = String(task.task_id)
  const [view, setView] = useState<RunMonitorView | null>(null)
  const [gone, setGone] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [stopping, setStopping] = useState(false)
  const presented = useRef<{ ref: string; at: number } | null>(null)
  const answered = useRef<Set<string>>(new Set())

  const refresh = useCallback(async () => {
    try {
      setView(await getRun(taskId))
      setFailed(null)
    } catch (err) {
      const kind = errorKind(err)
      if (kind === 'task_not_found') setGone(true)
      else setFailed('The run could not be read just now; it goes on on the server.')
    }
  }, [taskId])

  // Refresh while the card is open and the run goes on.
  const over = view !== null && OVER.has(view.status)
  useEffect(() => {
    if (gone || over) return
    void refresh()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refresh()
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [refresh, gone, over])

  // The user has the plan card open: a card the run waits on is issued now,
  // its TTL starting at display (issue 08 AC).
  const waitingRef = view?.monitor.waiting?.kind === 'research_confirm' ? null : view?.monitor.waiting?.ref ?? null
  const hasCard = Boolean(view?.monitor.card)
  useEffect(() => {
    if (!waitingRef || hasCard || document.visibilityState !== 'visible') return
    const last = presented.current
    if (last && last.ref === waitingRef && Date.now() - last.at < PRESENT_EVERY_MS) return
    presented.current = { ref: waitingRef, at: Date.now() }
    void presentRun(taskId).then(refresh).catch(() => undefined)
  }, [waitingRef, hasCard, taskId, refresh])

  // The run's card is today's Confirmation card, answered on the run's session.
  const card = view?.monitor.card ?? null
  useEffect(() => {
    if (!card || answered.current.has(card.confirmation_token)) return
    const chat = useChatStore.getState()
    if (chat.pending || chat.streaming) return
    answered.current.add(card.confirmation_token)
    chat.setPending({ ...card })
  }, [card])

  const act = async (call: () => Promise<RunMonitorView>) => {
    setBusy(true)
    try {
      setView(await call())
    } catch (err) {
      const kind = errorKind(err)
      if (kind === 'task_not_found') setGone(true)
      else setFailed(kind === 'no_chat_session' ? 'Open the chat once, then try again.' : 'That did not go through; try again.')
    } finally {
      setBusy(false)
    }
  }
  const sessionId = useChatStore((s) => s.sessionId)
  const fix = (which: RunFix) => {
    if (which === 'resume') void act(() => resumeRun(taskId, sessionId))
    else if (which === 'issues') open('issues')
    else if (which === 'results') open('results')
    else if (which === 'solve_log') open('solveQueue')
    else if (which === 'budget') changeBudget()
    else if (which === 'new_brief') onRequest('The inputs changed outside the run. Draft a new brief for me to review.')
    else ask('Review the step', `Use get_task with task_id ${taskId}. Inspect the uncertain step's effects and explain what needs verification before reconciliation.`)
  }
  /** A request to the assistant whose transcript line is `label`: no tool name or id shows. */
  const ask = (label: string, text: string) =>
    useChatStore.getState().sendRequest(text, { source: 'run-monitor', label })
  /** "Change the budget ›": this run's Envelope section, in a local plan review,
   *  when its envelope can be granted again (used up, expired, withdrawn);
   *  otherwise (the cost cap of a run whose envelope still holds) the assistant. */
  const changeBudget = () => {
    const envelope = view?.envelope
    if (!envelope || envelope.state === 'granted') {
      ask('Change the budget', `Use get_task with task_id ${taskId}. The run used up its cost budget: explain what I can change and how.`)
      return
    }
    const chat = useChatStore.getState()
    if (runUnderReview(chat.messages)?.taskId !== taskId) {
      chat.appendMessage({ role: 'tool', content: '', tool_use_id: `run-change-${taskId}`, tool_name: 'get_task',
        tool_result: { task_id: taskId, title: view.title, run: {}, envelope } })
    }
    chat.setChoice({ tool_use_id: `run-change-${taskId}`, intent: 'plan_review', title: view.title,
      question: 'Change the budget, then approve again', options: [], allow_free_text: false })
  }

  if (gone) return <p data-testid="run-gone">This run is no longer available to you.</p>
  const run = view?.run
  const title = view?.title ?? String(task.title ?? 'Run')
  if (!view || !run) return <div data-testid="run-monitor">
    <div className="font-medium">{title}</div>
    <p className="text-muted">{failed ?? 'Reading the run…'}</p>
  </div>

  const stages = run.stages
  // The run buttons that work now, as the server says (`monitor.actions`).
  const can = new Set(view.monitor.actions ?? [])
  // The Reports panel has no per-report selection yet: the link lands on the panel.
  const hasReport = stages.some(s => s.stage === 'report' && s.status === 'passed')
  const current = stages.find(s => s.stage === run.stage)
  const stoppedAt = stageWords(run.stage)
  const cancelled = view.status === 'cancelled'
  const finished = run.status === 'completed'
  const noticeWords = run.status === 'needs_user' ? loopNoticeWords(view) : null
  const gateFailed = run.status === 'needs_user' && current?.status === 'failed'
  const guidedFinalOutOfDate = gateFailed && current?.reason === 'guided_margin_out_of_date'
  const failedRules = (current?.gate ?? []).filter(r => r.verdict !== 'pass').length
  const stop = !gateFailed && (run.status === 'paused' || (run.status === 'needs_user' && run.reason && !WAITS.has(run.reason)))
    ? stopWords(run.reason, run.stage) : null
  const going = !cancelled && !finished && ['running', 'waiting_job', 'needs_user'].includes(run.status)
  const pausedAt = view.paused_at_card
  const research = view.monitor.waiting?.kind === 'research_confirm'
    ? view.monitor.research?.rows.find(r => r.row === view.monitor.waiting!.ref) ?? null : null
  const held = run.held?.kind === 'switch_in_progress' ? run.held.active : null
  const state = cancelled ? `Stopped at ${stoppedAt}` : finished ? 'Finished'
    : gateFailed ? `${stoppedAt} failed` : stop ? stop.words
    : pausedAt ? 'Waiting for you' : run.status === 'needs_user' ? 'Waiting for you'
    : `Running · ${stoppedAt}`
  // The current stage row once the run is held, paused or over: where it stands, not "now".
  const currentWords = cancelled ? 'stopped' : run.status === 'paused' ? 'paused'
    : pausedAt || run.status === 'needs_user' ? 'waits for you' : 'now'
  const continueReason = disabled && disabledReason ? disabledReason : null

  return <div data-testid="run-monitor" data-run-task={taskId} data-run-status={run.status} data-task-status={view.status}>
    <div className="font-medium">{title}</div>
    <div data-testid="run-state">{state}</div>
    <ol aria-label="Run stages" className="my-1 space-y-0.5">
      {stages.map(s => {
        const now = s.stage === run.stage && !finished
        const guidedResult = !now && s.stage === 'result_gate'
          ? s.gate?.map(guidedResultWords).find(Boolean) : undefined
        return <li key={s.stage} data-testid="run-stage" data-stage={s.stage} data-status={s.status}
          aria-current={now ? 'step' : undefined} className={now ? 'font-medium' : s.status === 'skipped' ? 'text-muted' : ''}>
          <span data-testid="run-stage-words">{stageWords(s.stage)} · {now && ['pending', 'active'].includes(s.status)
            ? currentWords : STAGE_STATUS_WORDS[s.status] ?? 'to do'}</span>
          {/* Study harness 15 (GK B): a stage the profile skips says why, e.g. no report until issue 50. */}
          {s.status === 'skipped' && s.reason && <div data-testid="run-stage-reason" className="text-muted">{s.reason}</div>}
          {now && !cancelled ? <CurrentStage stage={s} view={view} />
            : <div className="ml-4 text-muted">
              {guidedResult && <p data-testid="guided-margin-result">{guidedResult}</p>}
              <ResearchStops stage={s.stage} view={view} only="not_available" />
            </div>}
        </li>
      })}
      {hasReport && <li data-testid="run-report-row">
        <Link testId="run-report-link" onClick={() => open('reports')}>Open the report</Link>
      </li>}
    </ol>
    {view.monitor.ppa && <PpaPrice ppa={view.monitor.ppa} />}

    {guidedFinalOutOfDate && <div data-testid="run-failure">
      The reliability goal was not met. The last calculation failed and results are out of date.{' '}
      <Action disabled={busy} onClick={() => onRequest('Calculate this project again.')}>Calculate again</Action>
    </div>}
    {gateFailed && !guidedFinalOutOfDate && <div data-testid="run-failure">
      {stoppedAt} failed: {failedRules} {failedRules === 1 ? 'rule' : 'rules'} did not pass.{' '}
      <Link onClick={() => fix(run.stage === 'result_gate' ? 'results' : 'issues')}>
        {run.stage === 'result_gate' ? 'Open results' : 'See the issues'}</Link>
      {can.has('resume') && <><span className="text-muted">, then</span>{' '}
        <Action disabled={busy} onClick={() => fix('resume')}>Check again</Action></>}
    </div>}
    {stop && !cancelled && <div data-testid="run-failure">
      {stop.words}{stop.fix && (stop.fix !== 'resume' || can.has('resume')) && <>: {stop.fix === 'resume'
        ? <Action disabled={busy} onClick={() => fix('resume')}>{stop.fixWords}</Action>
        : <Link disabled={busy} onClick={() => fix(stop.fix!)}>{stop.fixWords}</Link>}</>}
      {run.model_problem && <ModelStop problem={run.model_problem} busy={busy || !can.has('resume')}
        onResume={profileId => void act(() => resumeRun(taskId, sessionId, profileId))} />}
      {run.status === 'paused' && <p className="text-muted" data-testid="run-resume-note">
        Nothing runs until you resume: it picks up at {stoppedAt}.</p>}
      {run.status === 'paused' && view.envelope?.state === 'granted' && <p className="text-muted" data-testid="run-paused-expiry">
        Unattended approval expires {when(view.envelope.expires_at ?? view.monitor.budgets.expires_at)}</p>}
    </div>}
    {noticeWords && <p className={noticeWords.failed ? 'text-warn' : 'text-muted'} data-testid="run-loop-notice">{noticeWords.text}</p>}

    {going && (pausedAt || card || view.monitor.waiting || held) && <div data-testid="run-waiting">
      <div className="font-medium">Waiting for you</div>
      <ul className="list-disc pl-5">
        {pausedAt && <li>
          <button type="button" disabled={disabled} className="text-accent disabled:opacity-40" data-testid="run-continue"
            aria-describedby={continueReason ? `run-continue-reason-${taskId}` : undefined}
            onClick={() => useChatStore.getState().sendRequest(`Continue to ${stageWords(pausedAt)}`, {
              source: 'run-monitor', label: `Continue to ${stageWords(pausedAt)}`,
              harness: { continue_task_id: taskId } })}>
            Continue to {stageWords(pausedAt)}
          </button>
          {continueReason && <div id={`run-continue-reason-${taskId}`} className="text-muted" data-testid="run-continue-reason">
            {continueReason}</div>}
        </li>}
        {card && <li data-testid="run-waiting-card">A step needs your approval: see the card below</li>}
        {!card && view.monitor.waiting && !research && !pausedAt && <li data-testid="run-waiting-step">A step waits for your decision; its card opens here</li>}
        {held && <li data-testid="run-held">{heldWords(held)}</li>}
      </ul>
      {research && <ResearchCard row={research} busy={busy}
        others={(view.monitor.research?.rows ?? []).filter(r => r.gap === research.gap && r.row !== research.row && r.status === 'proposed').length}
        onDecide={verdict => void act(() => decideResearch(taskId, research.row, verdict))} />}
    </div>}

    {view.brief_stale && !stop && <div data-testid="run-failure">
      Inputs out of date: <Link onClick={() => fix('new_brief')}>Review a new brief</Link>
    </div>}

    {cancelled && <p data-testid="run-stopped">
      Stopped at {stoppedAt}: the edits applied so far and the results so far are kept.
      A stopped run cannot be restarted: start a new one from the composer.
    </p>}
    {finished && hasReport && <p data-testid="run-finished">The report is in Reports.</p>}
    <RevisionDrafts taskId={taskId} view={view} onRefresh={refresh} />

    {failed && <p className="text-amber-400">{failed}</p>}
    {(can.has('pause') || can.has('stop')) && <div className="mt-1 flex flex-wrap items-baseline gap-2">
      {can.has('pause') && <button type="button" disabled={busy} className="text-accent disabled:opacity-40" data-testid="run-pause"
        onClick={() => void act(() => pauseRun(taskId))}>Pause</button>}
      {can.has('stop') && !stopping && <button type="button" disabled={busy} className="text-muted hover:text-text disabled:opacity-40" data-testid="run-stop"
        onClick={() => setStopping(true)}>Stop</button>}
    </div>}
    {stopping && can.has('stop') && <div role="group" aria-label="Stop the run?" data-testid="run-stop-confirm">
      <div className="flex flex-wrap items-baseline gap-1">
        <span className="font-medium">Stop the run?</span>
        <button type="button" disabled={busy} className="text-amber-400 hover:underline disabled:opacity-40" data-testid="run-stop-yes"
          onClick={() => { setStopping(false); void act(() => stopRun(taskId)) }}>Stop</button>
        <span className="text-muted">·</span>
        <button type="button" disabled={busy} className="text-muted hover:text-text disabled:opacity-40" data-testid="run-stop-keep"
          onClick={() => setStopping(false)}>Keep running</button>
      </div>
      <p className="text-muted" data-testid="run-stop-note">
        The edits applied so far and the results so far are kept. A stopped run cannot be restarted.</p>
    </div>}
    {!guided && <details className="mt-1 text-muted"><summary>Details</summary>
      <div>Task {taskId}</div>
      <div>Stage {run.stage}</div>
    </details>}
  </div>
}
