// Study harness issue 08: the plan card for a harness run (UX conditions
// 1, 4, 6, 7, 8 and the issue's acceptance criteria).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import AssistantResultCard from '../AssistantResultCard'
import { useChatStore } from '../../store/chatStore'
import { useUIStore } from '../../store/uiStore'
import * as api from '../../api/runMonitor'
import { getChatProfiles } from '../../api/llmSettings'
import { STATES, TASK_ID } from './runFixtures'
import { STAGE_WORDS } from './runWords'
import { runUnderReview } from './planReview'

vi.mock('../../api/runMonitor', () => ({
  getRun: vi.fn(), presentRun: vi.fn(), pauseRun: vi.fn(), resumeRun: vi.fn(), stopRun: vi.fn(), decideResearch: vi.fn(),
}))

vi.mock('../../api/llmSettings', () => ({ getChatProfiles: vi.fn() }))

const START = { task_id: TASK_ID, title: 'Own site study', status: 'ready', run: { stage: 'inputs' } }

function show(state: keyof typeof STATES, mode: 'guided' | 'expert' = 'guided', onRequest = vi.fn()) {
  useUIStore.setState({ uiMode: mode })
  vi.mocked(api.getRun).mockResolvedValue(STATES[state])
  return render(<QueryClientProvider client={new QueryClient()}>
    <AssistantResultCard result={START} disabled={false} onRequest={onRequest} /></QueryClientProvider>)
}

/** No internal task, run or stage status, reason or id in the card's text. */
const INTERNAL = /cancelled|needs_user|needs_review|waiting_job|completed|paused_at|envelope_\w+|step_failed|input_gate|result_gate|handoff|\{/

const card = () => screen.getByTestId('run-monitor').textContent ?? ''

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.mocked(api.presentRun).mockResolvedValue()
  vi.mocked(getChatProfiles).mockResolvedValue({ profiles: [], active_profile_id: '' })
  useChatStore.setState({ pending: null, streaming: false, requestQueue: [], lastRequest: null, sessionId: 's1' })
  useUIStore.setState({ activeSlidePanel: null, flowReturn: null, fieldDrawer: null })
})
afterEach(() => cleanup())

describe('RunMonitor', () => {
  it('names every stage in the user words, in run order, and never an internal id or status', async () => {
    show('gate_pass')
    await waitFor(() => expect(screen.getAllByTestId('run-stage')).toHaveLength(9))
    expect(screen.getAllByTestId('run-stage').map(s => s.textContent?.split(' · ')[0])).toEqual(
      ['Brief', 'Set up', 'Inputs', 'Check inputs', 'Solve', 'Check results', 'Explore options', 'Report', 'Hand-off'])
    expect(Object.values(STAGE_WORDS)).toHaveLength(9)
    expect(card()).not.toMatch(/input_gate|result_gate|handoff|needs_user|validate\.errors|\{/)
  })

  it('expands the current stage: gate rules pass or fail, loop round, budgets used with units', async () => {
    show('gate_pass')
    await screen.findByTestId('run-current-stage')
    expect(screen.getAllByTestId('run-gate-rule').map(r => r.textContent)).toEqual(
      ['The model has no errors · pass', 'The model is ready to solve · pass'])
    expect(screen.getByTestId('run-budgets').textContent).toMatch(/^Cost €0\.42 of €5\.00 · Solves 3 of 6 · Expires \d+ Oct \d\d:\d\d$/)
    cleanup()
    show('loop')
    expect((await screen.findByTestId('run-loop')).textContent).toBe('Round 2 of 6')
  })

  it('says when the spend counts model calls at their upper bound (issue 24)', async () => {
    show('lost_send')
    expect((await screen.findByTestId('run-budgets')).textContent).toBe(
      'Cost €0.42 of €5.00 · Plus 1 model call with no usage report, counted at its upper bound')
    cleanup()
    show('lost_sends')
    expect((await screen.findByTestId('run-budgets')).textContent).toMatch(
      /^Cost could not be counted · Plus 2 model calls with no usage report, counted at their upper bound · Solves 3 of 6/)
    for (const state of ['gate_pass', 'no_lost_send'] as const) {
      cleanup()
      show(state)
      expect((await screen.findByTestId('run-budgets')).textContent).not.toMatch(/upper bound/)
    }
  })

  it('says whether the email about an ended agent loop went out, under why the run stopped (issue 25)', async () => {
    const texts = {
      loop_notice_sent: 'An email told you the run needs you.',
      loop_notice_failed: 'No email sent: sending failed. The run waits for you here.',
      loop_notice_no_address: 'No email sent: your account has no email address. The run waits for you here.',
      loop_notice_no_mailer: 'No email sent: no mail sender is configured on this server. The run waits for you here.',
      loop_notice_uncertain: 'The email may not have been sent. The run waits for you here.',
    } as const
    for (const [state, text] of Object.entries(texts)) {
      show(state as keyof typeof texts)
      const notice = await screen.findByTestId('run-loop-notice')
      expect(notice.textContent).toBe(text)
      expect(screen.getByTestId('run-failure').textContent).toMatch(/^The assistant used all its rounds: the run waits for you: Resume/)
      cleanup()
    }
    show('gate_pass')
    await screen.findByTestId('run-current-stage')
    expect(screen.queryByTestId('run-loop-notice')).toBeNull()
  })

  it('Guided and Expert show the same card; Expert only adds a closed Details', async () => {
    show('gate_fail', 'guided')
    await screen.findByTestId('run-failure')
    const guided = card()
    expect(screen.queryByText('Details')).toBeNull()
    cleanup()
    show('gate_fail', 'expert')
    await screen.findByTestId('run-failure')
    expect(card().startsWith(guided)).toBe(true)
    expect(screen.getByText('Details').closest('details')?.open).toBe(false)
  })

  it.each(Object.keys(STATES).filter(k => !k.startsWith('envelope_')))(
    'says the status in words, never an internal status; only Expert Details shows the ids (%s)', async (state) => {
      show(state, 'guided')
      await screen.findByTestId('run-state')
      expect(card()).not.toMatch(INTERNAL)
      expect(card()).not.toContain(TASK_ID)
      expect(screen.getByTestId('run-state').textContent).toMatch(/^[A-Z][a-z ]/)
      cleanup()
      show(state, 'expert')
      await screen.findByTestId('run-state')
      const details = screen.getByText('Details').closest('details')!.textContent ?? ''
      expect(details).toContain(`Task ${TASK_ID}`)
      expect(details).toMatch(/Stage [a-z_]+$/)
      expect(card().replace(details, '')).not.toMatch(INTERNAL)
      expect(details).not.toMatch(/cancelled|needs_user|needs_review|completed|running|paused|budget|step_failed/)
    })

  it.each([
    ['gate_fail', /^Check inputs failed: 1 rule did not pass\. See the issues ›, then Check again$/],
    ['over_budget', /^Cost budget used up: the run waits for you: Change the budget ›$/],
    ['solves_used_up', /^Solve budget used up: the run waits for you: Change the budget ›$/],
    ['expired', /^Unattended approval expired: Continue step by stepNothing runs until you resume: it picks up at Solve\.$/],
    ['solver_error', /^Solve did not finish: Open the solve log ›$/],
    ['solve_stopped', /^The solve was stopped: the run waits for you: Open the solve log ›$/],
    ['out_of_date', /^Inputs out of date: Review a new brief ›$/],
  ] as const)('says the %s failure in words with a › fix', async (state, words) => {
    show(state)
    expect((await screen.findByTestId('run-failure')).textContent).toMatch(words)
  })

  it('Expert: a › link opens its panel through openFlowTarget, with Back to the origin; never on its own', async () => {
    show('finished_report', 'expert')
    await screen.findByTestId('run-finished')
    expect(useUIStore.getState().activeSlidePanel).toBeNull()
    fireEvent.click(screen.getByTestId('run-report-link'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('reports')   // Hand-off › Reports (R6)
    expect(useUIStore.getState().uiMode).toBe('expert')
    expect(useUIStore.getState().flowReturn).not.toBeNull()
  })

  it('Guided: a › link opens its panel in place over the cards (openFlowTargetInPlace), never flipping the mode', async () => {
    show('solver_error', 'guided')
    fireEvent.click(await screen.findByRole('button', { name: 'Open the solve log ›' }))
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.fieldDrawer).toMatchObject({ panel: 'solveQueue', section: 'readiness' })
    expect(ui.activeSlidePanel).toBeNull()
    expect(ui.flowReturn).not.toBeNull()
    cleanup()
    useUIStore.setState({ fieldDrawer: null, flowReturn: null })
    show('gate_fail', 'expert')
    fireEvent.click(await screen.findByRole('button', { name: 'See the issues ›' }))
    expect(useUIStore.getState().activeSlidePanel).toBe('issues')
  })

  it('a rule that could not be judged reads "not evaluated", and the motor start says why in words', async () => {
    const why = 'No motor data for crusher, flotation. Estimated on assumed data: voltage change within the limit of 3 %: mill_1 1.6 %.'
    useUIStore.setState({ uiMode: 'guided' })
    const view = structuredClone(STATES.gate_fail)
    view.run.stages.find(s => s.status === 'failed')!.gate = [
      { rule: 'conc.motor_start', verdict: 'not_evaluated', fact: 'process.motor_start', value: 'motor_start_unknown', reason: why },
      { rule: 'conc.restart', verdict: 'not_evaluated', fact: 'process.restart', value: 'restart_unknown', reason: 'mill_1: motor start unknown; x' },
    ]
    vi.mocked(api.getRun).mockResolvedValue(view)
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    await screen.findByTestId('run-current-stage')
    expect(screen.getAllByTestId('run-gate-rule').map(r => r.textContent)).toEqual([
      `The large process motors start without breaking the site's voltage dip limit · not evaluated. ${why}`,
      'Every process unit restarts in time after a grid trip · not evaluated'])
  })

  it('a missed reliability goal names the way on; an internal reason stays out (E4-13)', async () => {
    const why = 'No plan that the search tried meets the goal. Add a second supply path.', name = 'The plan meets the reliability goal'
    const view = structuredClone(STATES.gate_fail), rule = { rule: 'eh.adequacy.lole', fact: 'adequacy.loop.converged' }
    view.run.stages.find(s => s.status === 'failed')!.gate = [
      { ...rule, verdict: 'fail', value: false, reason: why },
      { ...rule, verdict: 'not_evaluated', value: 'feeder_hours_unknown', reason: 'Enter the outage data.' },
      { ...rule, verdict: 'not_evaluated', value: 'goal_undecided', reason: 'Enter the failure data.' },
      { ...rule, verdict: 'not_evaluated', value: 'not_started', reason: 'the engine loop has not run' },
      { ...rule, verdict: 'not_evaluated', value: 'search_stopped', reason: 'It was stopped. Run it again.' },
      { ...rule, verdict: 'not_evaluated', value: 'search_failed', reason: 'It ended with an error. Run it again.' },
      { ...rule, verdict: 'not_evaluated', value: 'loop_corrected', reason: 'It no longer counts. Run it again.' },
      { ...rule, verdict: 'not_evaluated', value: 'failed', reason: 'Traceback' },
    ]
    vi.mocked(api.getRun).mockResolvedValue(view)
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    await screen.findByTestId('run-current-stage')
    expect(screen.getAllByTestId('run-gate-rule').map(r => r.textContent)).toEqual([
      `${name} · fail. ${why}`, `${name} · not evaluated. Enter the outage data.`, `${name} · not evaluated. Enter the failure data.`, `${name} · not evaluated`,
      `${name} · not evaluated. It was stopped. Run it again.`, `${name} · not evaluated. It ended with an error. Run it again.`,
      `${name} · not evaluated. It no longer counts. Run it again.`,
      `${name} · not evaluated`])
  })

  it('a failing counted rule says its count in singular or plural; a passing one only its name', async () => {
    show('gate_fail')
    await screen.findByTestId('run-current-stage')
    expect(screen.getAllByTestId('run-gate-rule').map(r => r.textContent)).toEqual(
      ['The model has no errors · pass', 'Every load is connected · 1 unconnected load group · fail'])
  })

  it.each([
    ['over_budget', 'Solve · waits for you'], ['solves_used_up', 'Solve · waits for you'], ['waiting', 'Solve · waits for you'],
    ['proposal', 'Inputs · waits for you'], ['paused', 'Solve · paused'], ['stopped', 'Solve · stopped'], ['loop', 'Solve · now'],
  ] as const)('%s: the current stage row says %s', async (state, words) => {
    show(state)
    await screen.findByTestId('run-state')
    const row = screen.getAllByTestId('run-stage').find(r => r.getAttribute('aria-current') === 'step')!
    expect(row.querySelector('[data-testid="run-stage-words"]')?.textContent).toBe(words)
  })

  it('a stage the profile skips says why under its row, and no other stage carries a reason line', async () => {
    show('gate_fail')
    await screen.findByTestId('run-state')
    const rows = screen.getAllByTestId('run-stage')
    const reason = (stage: string) =>
      rows.find(r => r.getAttribute('data-stage') === stage)?.querySelector('[data-testid="run-stage-reason"]')?.textContent
    expect(reason('report')).toBe('The run report is not part of a run yet.')
    expect(reason('explore')).toBe('Exploring cases is not part of a run yet.')
    expect(screen.getAllByTestId('run-stage-reason')).toHaveLength(2)
  })

  it('a reason on a stage that was not skipped never shows a reason line', async () => {
    show('finished_with_stage_reasons')
    await screen.findByTestId('run-state')
    const rows = screen.getAllByTestId('run-stage')
    for (const stage of ['solve', 'input_gate']) {
      const row = rows.find(r => r.getAttribute('data-stage') === stage)!
      expect(row.querySelector('[data-testid="run-stage-reason"]')).toBeNull()
    }
    expect(screen.getByTestId('run-monitor').textContent).not.toMatch(/A solve note|A gate note/)
  })

  it('a finished grid-only run says why it has no report, in words without a tracker number', async () => {
    show('finished_grid_only')
    await screen.findByTestId('run-state')
    const row = screen.getAllByTestId('run-stage').find(r => r.getAttribute('data-stage') === 'report')!
    const reason = row.querySelector('[data-testid="run-stage-reason"]')?.textContent ?? ''
    expect(reason).toMatch(/^No report from grid-only runs yet/)
    expect(screen.getByTestId('run-monitor').textContent).not.toMatch(/issue \d|#\d/i)
  })

  it.each(['over_budget', 'solves_used_up'] as const)('%s: a held run offers Stop but not Pause', async (state) => {
    show(state)
    await screen.findByTestId('run-failure')
    expect(screen.queryByTestId('run-pause')).toBeNull()
    expect(screen.getByTestId('run-stop')).toBeTruthy()
  })

  it('solve budget used up: "Change the budget ›" reopens this run\u2019s Envelope section, not Resume', async () => {
    useChatStore.setState({ messages: [], choice: null })
    show('solves_used_up')
    fireEvent.click(await screen.findByRole('button', { name: 'Change the budget ›' }))
    expect(useChatStore.getState().choice).toMatchObject({ intent: 'plan_review', title: 'Own site study' })
    expect(runUnderReview(useChatStore.getState().messages)?.taskId).toBe(TASK_ID)
    expect(useChatStore.getState().requestQueue).toHaveLength(0)
    expect(api.resumeRun).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /Resume/ })).toBeNull()
  })

  it.each([
    ['over_budget', 'Change the budget ›', 'Change the budget'],
    ['uncertain', 'Review the step ›', 'Review the step'],
  ] as const)('%s: the request the fix sends shows in words, never a tool name or id', async (state, link, label) => {
    show(state)
    fireEvent.click(await screen.findByRole('button', { name: link }))
    const [request] = useChatStore.getState().requestQueue
    expect(request.label).toBe(label)
    expect(request.label).not.toMatch(/get_task|_task|[0-9a-f]{8}-/)
  })

  it('the Report row shows only once the run has a report', async () => {
    show('gate_pass')
    await screen.findByTestId('run-state')
    expect(screen.queryByTestId('run-report-link')).toBeNull()
    cleanup()
    show('finished')
    expect((await screen.findByTestId('run-state')).textContent).toBe('Finished')
    expect(screen.queryByTestId('run-finished')).toBeNull()
    expect(screen.queryByTestId('run-report-link')).toBeNull()
    cleanup()
    show('finished_report')
    expect((await screen.findByTestId('run-report-link')).textContent).toBe('Open the report ›')
  })

  it('a resume the goal-switch guard refused names the task the run waits for (LC-48e)', async () => {
    show('held_by_switch')
    expect((await screen.findByTestId('run-held')).textContent).toBe(
      'Your answer is saved. This run waits for \u201cWait for result\u201d, which is still running; ask to resume the run once it ends.')
    expect(screen.getByTestId('run-state').textContent).toBe('Waiting for you')
    expect(screen.queryByTestId('run-waiting-step')).toBeNull()
    expect(card()).not.toMatch(INTERNAL)
    expect(card()).not.toMatch(/switch_in_progress|task-2/)
  })

  it.each([
    ['ended', 'Plan <b>"A"</b>', 'Your answer is saved. \u201cPlan <b>"A"</b>\u201d has ended; ask to resume the run.'],
    ['waiting_job', 'Wait', 'Your answer is saved. This run waits for \u201cWait\u201d, which waits on a job; ask to resume the run once it ends.'],
    ['unreadable', null, 'Your answer is saved. This run waits for the chat\u2019s other task, which can\u2019t be read here because it belongs to another project or needs repair; ask to resume the run once it ends.'],
  ])('the held line words a %s task as text, never markup (LC-48e)', async (status, title, words) => {
    const base = STATES.held_by_switch
    vi.mocked(api.getRun).mockResolvedValue({ ...base, run: { ...base.run,
      held: { ...base.run.held!, active: { kind: 'task', id: 'task-2', title, status } } } })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    const line = await screen.findByTestId('run-held')
    expect(line.textContent).toBe(words)
    expect(line.querySelector('b')).toBeNull()
    expect(card()).not.toMatch(/task-2|unreadable|waiting_job/)
  })

  it('a run without a held note shows no held line', async () => {
    show('research_confirm')
    await screen.findByTestId('run-waiting')
    expect(screen.queryByTestId('run-held')).toBeNull()
  })

  it('research: the value waits beside its page and verbatim quote; Use this value settles it (issue 09)', async () => {
    vi.mocked(api.decideResearch).mockResolvedValue(STATES.research_cap)
    show('research_confirm')
    expect((await screen.findByTestId('run-research-value')).textContent).toBe('142.5 EUR/MWh (energy charge, excl. VAT, DE)')
    const source = screen.getByTestId('run-research-source')
    expect(source.getAttribute('href')).toBe('https://tariffs.example.org/industrial-2026')
    expect(source.getAttribute('rel')).toBe('noopener noreferrer')
    expect(screen.getByTestId('run-research-quote').textContent).toContain('EUR 142.50 per MWh')
    expect(screen.getByTestId('run-research-others').textContent).toContain('1 other source')
    expect(screen.getByTestId('run-state').textContent).toBe('Waiting for you')
    expect(screen.queryByTestId('run-failure')).toBeNull()
    expect(screen.queryByTestId('run-waiting-step')).toBeNull()
    expect(card()).not.toMatch(INTERNAL)
    expect(api.presentRun).not.toHaveBeenCalled()  // a research wait has no confirmation card to issue
    fireEvent.click(screen.getByTestId('run-research-use'))
    await waitFor(() => expect(api.decideResearch).toHaveBeenCalledWith(TASK_ID, 'src_a', 'confirmed'))
    expect(await screen.findByTestId('run-research-step')).toBeTruthy()
  })

  it('research: the card names what Use this value attaches to, and only a gap it knows', async () => {
    show('research_confirm')
    expect((await screen.findByTestId('run-research-card')).textContent)
      .toContain('Using it adds it to the Library and attaches it to the import tariff, each on its own card.')
    cleanup()
    const unknown = structuredClone(STATES.research_confirm)
    unknown.monitor.research!.rows.forEach(r => { r.gap = 'grid_fee' })
    vi.mocked(api.getRun).mockResolvedValue(unknown)
    useUIStore.setState({ uiMode: 'guided' })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    const text = (await screen.findByTestId('run-research-card')).textContent
    expect(text).toContain('Using it adds it to the Library and attaches it, each on its own card.')
    expect(text).not.toMatch(/to the a value/i)
  })

  it('research: a sourced range shows low–high and writes nothing to the model (issue 29)', async () => {
    const ranged = structuredClone(STATES.research_confirm)
    ranged.monitor.research!.rows.forEach(r => {
      r.gap = 'bess_capex'; r.value = null; r.range = { low: 180, high: 260 }; r.unit = 'EUR/kWh'
      r.basis = 'installed, turnkey'; delete r.jurisdiction
    })
    vi.mocked(api.getRun).mockResolvedValue(ranged)
    useUIStore.setState({ uiMode: 'guided' })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    expect((await screen.findByTestId('run-research-value')).textContent).toBe('180–260 EUR/kWh (installed, turnkey)')
    expect(screen.getByTestId('run-research-card').textContent).toMatch(/^A range found on the web/)
    expect(screen.getByTestId('run-research-use').textContent).toBe('Use this range')
    const text = screen.getByTestId('run-research-card').textContent
    expect(text).toContain('Using it lets a case explore this range. Nothing is written to the model.')
    expect(text).not.toContain('Library')
  })

  it('research: an unverified waiting row shows no source and offers only Reject', async () => {
    show('research_unverified')
    expect((await screen.findByTestId('run-research-unverified')).textContent).toBe('Unverified source: not used')
    expect(screen.queryByTestId('run-research-source')).toBeNull()
    expect(screen.queryByTestId('run-research-quote')).toBeNull()
    expect(screen.queryByTestId('run-research-use')).toBeNull()
    expect(screen.getByTestId('run-research-reject')).toBeTruthy()
  })

  it('research: two values left say "stay as the template has them"', async () => {
    const two = structuredClone(STATES.research_cap)
    two.monitor.research!.steps[0].gaps = ['import_tariff', 'import_tariff']
    vi.mocked(api.getRun).mockResolvedValue(two)
    useUIStore.setState({ uiMode: 'guided' })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    expect((await screen.findByTestId('run-research-step')).textContent).toContain('stay as the template has them.')
  })

  it('research: a step stopped at its cost cap names the value left as the template has it', async () => {
    show('research_cap')
    expect((await screen.findByTestId('run-research-step')).textContent)
      .toBe('Research stopped at its cost cap: Import tariff stays as the template has it.')
    expect(screen.getByTestId('run-budgets').textContent).toContain('Web research €2.00 of €2.00')
    expect(screen.queryByTestId('run-research-card')).toBeNull()
  })

  it('links use ›, never >', async () => {
    for (const state of Object.keys(STATES).filter(k => !k.startsWith('envelope_'))) {
      show(state)
      await screen.findByTestId('run-state')
      expect(card()).not.toContain('>')
      // › only on a link that goes somewhere; an action in place has none.
      for (const button of screen.getByTestId('run-monitor').querySelectorAll('button')) {
        const marked = button.textContent?.endsWith(' ›') ?? false
        expect(marked, button.textContent ?? '').toBe(button.hasAttribute('data-run-link'))
        if (/^(Resume|Check again|Try again|Continue step by step)/.test(button.textContent ?? '')) expect(marked).toBe(false)
      }
      cleanup()
    }
  })

  it('paused: names the stage and how to resume; Resume goes on', async () => {
    vi.mocked(api.resumeRun).mockResolvedValue(STATES.gate_pass)
    show('paused')
    const failure = await screen.findByTestId('run-failure')
    expect(failure.textContent).toMatch(/^Paused at Solve: ResumeNothing runs until you resume: it picks up at Solve\.Unattended approval expires/)
    expect(screen.getByTestId('run-paused-expiry').textContent).toMatch(/^Unattended approval expires \d{1,2} Oct \d\d:\d\d$/)
    expect(screen.getByTestId('run-budgets').textContent).not.toMatch(/Expires/)
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(api.resumeRun).toHaveBeenCalledWith(TASK_ID, 's1'))
  })

  it('a run whose model can\u2019t be used says why and names the model it resumes with', async () => {
    vi.mocked(api.resumeRun).mockResolvedValue(STATES.gate_pass)
    vi.mocked(getChatProfiles).mockResolvedValue({
      profiles: [{ id: 'other', label: 'Model B', wire: 'openai', run_ready: true }], active_profile_id: 'gone',
    } as never)
    useChatStore.setState({ profileId: 'gone' })
    try {
      show('model_gone')
      expect((await screen.findByTestId('run-model-problem')).textContent).toBe(
        '\u201cMy server\u201d: It was deleted. No other model was asked. '
        + 'Choose a model in the chat\u2019s model menu, then resume the run.')
      await waitFor(() => expect(getChatProfiles).toHaveBeenCalled())
      expect(screen.queryByRole('button', { name: /^Resume/ })).toBeNull()
      act(() => useChatStore.setState({ profileId: 'other' }))
      fireEvent.click(await screen.findByRole('button', { name: 'Resume with Model B' }))
      await waitFor(() => expect(api.resumeRun).toHaveBeenCalledWith(TASK_ID, 's1', 'other'))
    } finally {
      useChatStore.setState({ profileId: null })
    }
  })

  it.each([
    ['The app has no price for \u201cModel B\u201d, so it can\u2019t keep the run\u2019s cost limit', 'Set its price in Settings, Assistant model, or choose another model in'],
    ['When \u201cModel B\u201d is overloaded, the app switches to another model, and it has no price for that one, so it can\u2019t keep the run\u2019s cost limit', 'Choose another model in'],
    ['\u201cModel B\u201d: It has no key', 'Add its key in Settings or choose another model in'],
  ])('offers no Resume with a model that would stop the run again: %s', async (model_problem, how) => {
    const stopped = structuredClone(STATES.model_gone)
    stopped.run.model_problem = model_problem
    const listed = (run_ready: boolean) => ({
      profiles: [{ id: 'b', label: 'Model B', wire: 'openai' as const, chat_ready: true, run_ready }], active_profile_id: 'b' })
    vi.mocked(api.getRun).mockResolvedValue(stopped)
    vi.mocked(getChatProfiles).mockResolvedValue(listed(false))
    const qc = new QueryClient()
    render(<QueryClientProvider client={qc}>
      <AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} /></QueryClientProvider>)
    await waitFor(() => expect(screen.getByTestId('run-model-problem').textContent).toBe(
      `${model_problem}. No other model was asked. ${how} the chat\u2019s model menu, then resume the run.`))
    expect(screen.queryByRole('button', { name: /^Resume/ })).toBeNull()
    vi.mocked(getChatProfiles).mockResolvedValue(listed(true))
    await act(() => qc.invalidateQueries())
    expect(await screen.findByRole('button', { name: 'Resume with Model B' })).toBeTruthy()
  })

  it('keeps naming what a model without web search left out after its stage', async () => {
    show('no_web_search')
    expect((await screen.findByTestId('run-research-step')).textContent)
      .toBe('This model has no web search: Import tariff stays as the template has it.')
  })

  it('Stop is an inline second step: Keep running calls nothing', async () => {
    show('stop_confirm')
    fireEvent.click(await screen.findByTestId('run-stop'))
    const step = screen.getByTestId('run-stop-confirm')
    expect(step.textContent).toBe('Stop the run?Stop·Keep runningThe edits applied so far and the results so far are kept. A stopped run cannot be restarted.')
    expect(screen.queryByTestId('run-stop')).toBeNull()
    // The safe choice is plain; only the destructive Stop is marked.
    expect(screen.getByTestId('run-stop-keep').className).toMatch(/\btext-muted\b/)
    expect(screen.getByTestId('run-stop-keep').className).not.toMatch(/text-accent|text-amber/)
    fireEvent.click(screen.getByTestId('run-stop-keep'))
    expect(screen.queryByTestId('run-stop-confirm')).toBeNull()
    expect(api.stopRun).not.toHaveBeenCalled()
  })

  it('Stop says what it keeps; a stopped card names the stage, never an internal status', async () => {
    vi.mocked(api.stopRun).mockResolvedValue(STATES.stopped)
    show('gate_pass')
    fireEvent.click(await screen.findByTestId('run-stop'))
    expect(api.stopRun).not.toHaveBeenCalled()
    expect(screen.getByTestId('run-stop-note').textContent)
      .toBe('The edits applied so far and the results so far are kept. A stopped run cannot be restarted.')
    fireEvent.click(screen.getByTestId('run-stop-yes'))
    await waitFor(() => expect(api.stopRun).toHaveBeenCalledWith(TASK_ID))
    const stopped = await screen.findByTestId('run-stopped')
    expect(stopped.textContent).toBe('Stopped at Solve: the edits applied so far and the results so far are kept. '
      + 'A stopped run cannot be restarted: start a new one from the composer.')
    expect(card()).not.toMatch(/cancelled/i)
    expect(screen.queryByTestId('run-pause')).toBeNull()
  })

  it('Pause, Resume and Stop show only when the view lists them in monitor.actions', async () => {
    const paused = STATES.paused
    vi.mocked(api.getRun).mockResolvedValue({ ...paused, monitor: { ...paused.monitor, actions: ['stop'] } })
    useUIStore.setState({ uiMode: 'guided' })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    await screen.findByTestId('run-failure')
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull()
    expect(screen.queryByTestId('run-pause')).toBeNull()
    expect(screen.getByTestId('run-stop')).toBeTruthy()
    cleanup()
    vi.mocked(api.getRun).mockResolvedValue({ ...STATES.gate_pass, monitor: { ...STATES.gate_pass.monitor, actions: [] } })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    await screen.findByTestId('run-state')
    expect(screen.queryByTestId('run-pause')).toBeNull()
    expect(screen.queryByTestId('run-stop')).toBeNull()
  })

  it('Pause asks the server and shows the paused card', async () => {
    vi.mocked(api.pauseRun).mockResolvedValue(STATES.paused)
    show('gate_pass')
    fireEvent.click(await screen.findByTestId('run-pause'))
    await waitFor(() => expect(api.pauseRun).toHaveBeenCalledWith(TASK_ID))
    expect((await screen.findByTestId('run-failure')).textContent).toMatch(/^Paused at Solve/)
  })

  it('a waiting card is issued when the plan card is open, and answered on the run session as the Confirmation card', async () => {
    const { card: issued, ...monitor } = STATES.waiting.monitor
    vi.mocked(api.getRun).mockResolvedValueOnce({ ...STATES.waiting, monitor })
      .mockResolvedValue(STATES.waiting)
    useUIStore.setState({ uiMode: 'guided' })
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    await waitFor(() => expect(api.presentRun).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(useChatStore.getState().pending?.confirmation_token).toBe(issued!.confirmation_token))
    expect(useChatStore.getState().pending?.session_id).toBe(`run:${TASK_ID}`)
    expect(screen.getByTestId('run-waiting-card').textContent).toBe('A step needs your approval: see the card below')
  })

  it('Continue to the next stage is the user\u2019s COP-1 click, sent as the harness turn', async () => {
    show('proposal')
    fireEvent.click(await screen.findByTestId('run-continue'))
    const [request] = useChatStore.getState().requestQueue
    expect(request.harness).toEqual({ continue_task_id: TASK_ID })
    expect(request.label).toBe('Continue to Inputs')
  })

  it('a Continue that cannot work says why, in visible words', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    vi.mocked(api.getRun).mockResolvedValue(STATES.proposal)
    render(<AssistantResultCard result={START} disabled disabledReason="Needs a model key: chat is off" onRequest={vi.fn()} />)
    const button = await screen.findByTestId('run-continue') as HTMLButtonElement
    expect(button.disabled).toBe(true)
    const reason = screen.getByTestId('run-continue-reason')
    expect(reason.textContent).toBe('Needs a model key: chat is off')
    expect(button.getAttribute('aria-describedby')).toBe(reason.id)
  })

  it('the waiting fixture\u2019s card expires a TTL from now, so the evidence shows a real countdown', () => {
    const issued = STATES.waiting.monitor.card!
    expect(issued.expires_at_epoch_ms - Date.now()).toBeGreaterThan(0)
    expect(issued.expires_at_epoch_ms - Date.now()).toBeLessThanOrEqual(issued.ttl_seconds * 1000)
  })

  it('a run the caller can no longer reach says so in words (SC-16)', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    vi.mocked(api.getRun).mockRejectedValue(Object.assign(new Error('404'), {
      isAxiosError: true, response: { status: 404, data: { detail: { error_kind: 'task_not_found' } } } }))
    render(<AssistantResultCard result={START} disabled={false} onRequest={vi.fn()} />)
    expect((await screen.findByTestId('run-gone')).textContent).toBe('This run is no longer available to you.')
  })
})
