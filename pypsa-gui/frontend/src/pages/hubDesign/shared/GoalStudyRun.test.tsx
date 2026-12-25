// Guided-mode spec §5.3, now in section 9 (design §3.3): Run posts exactly what the
// Expert panel's `buildGoalFreeStudyBody` builds for the same inputs — no goal
// field, the backend fills them from the stored goal (W3b-R); VOLL ≤ 0
// blocks the run and offers the assistant fix; running / failed / aborted are
// read from the study record (P24-BE gate N2).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '../../../api/simulation'
import { useUIStore } from '../../../store/uiStore'
import { useSimulationStore } from '../../../store/simulationStore'
import { buildGoalFreeStudyBody, EMPTY_PACK_FORM, formFromTemplate } from '../../results/EhReferenceDesignPanel'
import { goal } from '../../../test/fixtures/reliabilityGoal'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { DC_TEMPLATE, readiness } from '../testFixtures'
import { GoalStudyRun, RELIABILITY_OUT_OF_SCOPE } from './GoalStudyRun'

vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(), getEhReadiness: vi.fn(), getEhTemplate: vi.fn(),
      startEhStudy: vi.fn(), abortEhStudy: vi.fn(), getFmeaModes: vi.fn(),
    },
    simulationApi: { ...actual.simulationApi, getSolverConfig: vi.fn() },
  }
})

// The scope (W4a): unread by default, so Run shows; one test reads a scope with Reliability off.
const getFlowScope = vi.fn()
const getReliabilityGoal = vi.fn()
vi.mock('../../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/flow')>()
  return { ...actual, getFlowScope: (...a: unknown[]) => getFlowScope(...a),
    getReliabilityGoal: (...a: unknown[]) => getReliabilityGoal(...a),
    // The connection limit the server reads from the network (template-e2e 02): the template's 40 MW.
    getProjectFlow: async () => ({ run_ready: true, notes: [],
      sections: [{ section: 'connection', connection_limit: { mw: 40, refusal: null, links: ['grid_import'] } }] }) }
})

beforeEach(() => {
  getFlowScope.mockReturnValue(new Promise(() => {}))
  useUIStore.setState({ currentProject: 'Demo', assistantDockOpen: false })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'goal' })
  getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
  vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness())
  vi.mocked(resultsApi.startEhStudy).mockResolvedValue({ status: 'running' })
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 5000 } as never)
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: null } as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><GoalStudyRun /></QueryClientProvider>)
  return userEvent.setup()
}


describe('GoalStudyRun run', () => {
  it('a run-block scroll request scrolls the Run block into view once, then clears (UX 35 #1)', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    useUIStore.setState({ runBlockScrollRequest: true })
    mount()
    await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1))
    expect(useUIStore.getState().runBlockScrollRequest).toBe(false)
  })

  it('posts the Expert panel\'s body for the same inputs, without the goal fields', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ target_lole_h: [3, 'stored'],
      ens_cap_permyriad: [5, 'stored'], mc_draws: [800, 'stored'], site_archetype: ['weak_flexible', 'stored'] }))
    const user = mount()
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(false))
    await user.click(screen.getByTestId('hub-run-start'))
    const expected = buildGoalFreeStudyBody('weak_flexible', formFromTemplate(DC_TEMPLATE)).body
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledTimes(1))
    const sent = vi.mocked(resultsApi.startEhStudy).mock.calls[0][0]
    expect(sent).toEqual(expected)
    // the site type's rules still apply (weak_flexible keeps the import cap) …
    expect(sent.pack_overrides).toEqual({ import_p_nom_mw: 40 })
    // … and no goal field rides: the backend fills them from the stored goal
    expect(sent).not.toHaveProperty('archetype')
    expect(sent).not.toHaveProperty('mc')
  })

  it('an own network runs from the empty pack form', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(null)
    getReliabilityGoal.mockResolvedValue(goal())
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      pack_defaults: { target_lole_h: null, ens_cap_permyriad: 10, certification_metric: 'none' } }))
    const user = mount()
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(false))
    await user.click(screen.getByTestId('hub-run-start'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledWith(
      buildGoalFreeStudyBody('strong_grid', EMPTY_PACK_FORM).body))
    expect(vi.mocked(resultsApi.startEhStudy).mock.calls[0][0]).toEqual({})
  })

  it('an unreadable goal blocks the run with a message, never a guessed site type', async () => {
    getReliabilityGoal.mockRejectedValue(new Error('500'))
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-run-blocked')).toBeTruthy())
    expect(screen.getByTestId('hub-run-blocked').textContent).toContain('The reliability goal could not be read.')
    expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(true)
  })

  it('waits for the goal before it can run', async () => {
    getReliabilityGoal.mockReturnValue(new Promise(() => {}))
    mount()
    await new Promise(r => setTimeout(r, 20))
    expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(true)
  })

  it('a refused start (409) shows the backend sentence', async () => {
    vi.mocked(resultsApi.startEhStudy).mockRejectedValue(Object.assign(new Error('409'),
      { response: { status: 409, data: { detail: 'an FMEA sweep is running — wait for it' } } }))
    const user = mount()
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(false))
    await user.click(screen.getByTestId('hub-run-start'))
    await waitFor(() => expect(screen.getByTestId('hub-run-blocked').textContent)
      .toContain('an FMEA sweep is running — wait for it'))
  })

  it('VOLL ≤ 0 disables Run', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    mount()
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(true))
  })

  it('with Reliability off, Run is disabled and Add puts it back in place (W4a)', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_datacenter',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [],
          reliability: ['goal_study'], commercial: [], handoff: ['reports'] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
      preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub',
      preset: { version: 1, groups: [], options: {} },
    })
    mount()
    expect((await screen.findByTestId('hub-run-out-of-scope-add')).textContent)
      .toBe('Add Reliability goal & study')
    const run = screen.getByTestId('hub-run-start') as HTMLButtonElement
    expect(run.disabled).toBe(true)
    expect(run.title).toBe(RELIABILITY_OUT_OF_SCOPE)
  })
})

describe('GoalStudyRun where Reliability is not offered', () => {
  it('says in plain words why the run is the optimisation', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [],
          reliability: [], commercial: [], handoff: ['reports'] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: [],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'not_yet_available',
          reason: 'Nothing to make adequate: this site only generates and has no load.' }] }],
      preset_id: 'eh_ipp_hybrid', preset_label: 'IPP', preset: { version: 1, groups: [], options: {} },
    })
    mount()
    const why = await screen.findByTestId('hub-run-solve-why')
    expect(why.textContent).toBe(
      'This site has no reliability study to run: the run is the optimisation, which sizes and dispatches the assets.')
  })

  it('offers "Run the optimisation" through the gated header Run instead of a disabled study (GENONLY-RUN-1)', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [],
          reliability: [], commercial: [], handoff: ['reports'] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: [],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'not_yet_available',
          reason: 'Nothing to make adequate: this site only generates and has no load.' }] }],
      preset_id: 'eh_ipp_hybrid', preset_label: 'IPP', preset: { version: 1, groups: [], options: {} },
    })
    const requestRunSolve = vi.fn()
    useUIStore.setState({ requestRunSolve } as never)
    const user = mount()
    const btn = await screen.findByTestId('hub-run-solve') as HTMLButtonElement
    expect(btn.textContent).toBe('Run the optimisation')
    expect(screen.queryByTestId('hub-run-start')).toBeNull()
    await user.click(btn)
    expect(requestRunSolve).toHaveBeenCalledTimes(1)
    expect(resultsApi.startEhStudy).not.toHaveBeenCalled()
  })
})

describe('GoalStudyRun optimisation-only states (GENONLY-RUN-1)', () => {
  const IPP_SCOPE = {
    scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
      options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: [], commercial: [], handoff: ['reports'] } },
    cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: [],
      sections: ['assets', 'scenarios'], chip: 'Reliability',
      options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'not_yet_available', reason: 'x' }] }],
    preset_id: 'eh_ipp_hybrid', preset_label: 'IPP', preset: { version: 1, groups: [], options: {} },
  }
  afterEach(() => { useSimulationStore.setState({ status: 'idle' }) })

  it('a grid template (study needs an Energy Hub site) gets the same Run and the same plain line', async () => {
    getFlowScope.mockResolvedValue({
      ...IPP_SCOPE, preset_id: 'ieee14', preset_label: 'IEEE 14-bus',
      cards: [{ ...IPP_SCOPE.cards[0], options: [{ id: 'goal_study', label: 'Reliability goal & study',
        status: 'not_yet_available', reason: 'Needs an Energy Hub site.' }] }],
    })
    mount()
    const btn = await screen.findByTestId('hub-run-solve') as HTMLButtonElement
    expect(btn.textContent).toBe('Run the optimisation')
    expect(screen.queryByTestId('hub-run-start')).toBeNull()
    expect(screen.getByTestId('hub-run-solve-why').textContent).toBe(
      'This site has no reliability study to run: the run is the optimisation, which sizes and dispatches the assets.')
    expect(document.body.textContent).not.toMatch(/Energy Hub|generates and has no load/)
  })

  it('running: the button is disabled and the line says Running with the elapsed time', async () => {
    getFlowScope.mockResolvedValue(IPP_SCOPE)
    useSimulationStore.setState({ status: 'running' })
    mount()
    expect((await screen.findByTestId('hub-run-running')).textContent).toBe('Running… · 0:00 elapsed')
    expect((screen.getByTestId('hub-run-solve') as HTMLButtonElement).disabled).toBe(true)
  })

  it('finished: says so and opens the results step', async () => {
    getFlowScope.mockResolvedValue(IPP_SCOPE)
    useSimulationStore.setState({ status: 'completed' })
    const user = mount()
    expect((await screen.findByTestId('hub-run-finished')).textContent)
      .toBe('The optimisation finished.Open the results ›')
    await user.click(screen.getByTestId('hub-run-open-results'))
    expect(useHubDesignStore.getState().step).toBe('results')
  })
})

describe('GoalStudyRun study states (from the study record, N2)', () => {
  it('running: the card\'s own running text and Abort — never the review\'s message', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running', budget_solves: 40 })
    vi.mocked(resultsApi.abortEhStudy).mockResolvedValue({ status: 'running', aborting: true })
    const user = mount()
    const t = await screen.findByTestId('hub-run-running')
    expect(t.textContent).toBe('Running study… (up to 40 calculation steps) · 0:00 elapsed')
    expect(t.textContent).not.toMatch(/poll|get_adequacy_results|solves/)
    expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(true)
    await user.click(screen.getByTestId('hub-run-abort'))
    expect(resultsApi.abortEhStudy).toHaveBeenCalled()
  })

  it('aborting: the pill says "Aborting study…"; the Run button names the study, disabled, no spinner (template-e2e 59 item 3)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running', budget_solves: 40 })
    vi.mocked(resultsApi.abortEhStudy).mockResolvedValue({ status: 'running', aborting: true })
    const user = mount()
    await screen.findByTestId('hub-run-running')
    await user.click(screen.getByTestId('hub-run-abort'))
    await waitFor(() => expect(screen.getByTestId('hub-run-running').textContent).toBe('Aborting study…'))
    expect(screen.getByTestId('hub-run-abort').textContent).toBe(' Aborting…')
    const run = screen.getByTestId('hub-run-start') as HTMLButtonElement
    expect(run.disabled).toBe(true)
    expect(run.textContent).toBe('Run the reliability study')
    expect(run.querySelector('.animate-spin')).toBeNull()
    expect(document.body.textContent).not.toMatch(/has not run|Running study|Studying/)
  })

  it('running text: plain words, and never "0 of N" when the count is missing', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running', budget_solves: 40,
      report: { archetype: 'weak_flexible', pack_hash: 'h', assumptions_hash: 'a',
        pipeline: { budget_solves: 40 } } })
    mount()
    const t = await screen.findByTestId('hub-run-running')
    expect(t.textContent).toBe('Running study… (up to 40 calculation steps) · 0:00 elapsed')
  })

  it('running text with a count: "n of N calculation steps"', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running',
      report: { archetype: 'weak_flexible', pack_hash: 'h', assumptions_hash: 'a',
        pipeline: { budget_solves: 40, solves_consumed: 12 } } })
    mount()
    expect((await screen.findByTestId('hub-run-running')).textContent)
      .toBe('Running study… 12 of 40 calculation steps · 0:00 elapsed')
  })

  // Only the study record: the scope query never settles here (getFlowScope).
  const isStudy = (q: { queryKey: readonly unknown[] }) => q.queryKey.includes('eh_study')

  it('running record\'s live count: "0 of 2", then "1 of 2"; a stale poll never moves it back (te 69)', async () => {
    const rec = (n: number) => ({ status: 'running', budget_solves: 2, solves_consumed: n, started_at: 100, report: null })
    vi.mocked(resultsApi.getEhStudy)
      .mockResolvedValueOnce(rec(0)).mockResolvedValueOnce(rec(1)).mockResolvedValue(rec(0))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><GoalStudyRun /></QueryClientProvider>)
    const text = async (want: string) => waitFor(() =>
      expect(screen.getByTestId('hub-run-running').textContent).toBe(`Running study… ${want} · 0:00 elapsed`))
    await text('0 of 2 calculation steps')
    await client.invalidateQueries({ predicate: isStudy })
    await text('1 of 2 calculation steps')
    await client.invalidateQueries({ predicate: isStudy })
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalledTimes(3))
    await text('1 of 2 calculation steps')
  })

  it('a count past the budget reads the budget, and a new run starts from its own count', async () => {
    vi.mocked(resultsApi.getEhStudy)
      .mockResolvedValueOnce({ status: 'running', budget_solves: 2, solves_consumed: 3, started_at: 100, report: null })
      .mockResolvedValue({ status: 'running', budget_solves: 2, solves_consumed: 0, started_at: 200, report: null })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><GoalStudyRun /></QueryClientProvider>)
    await waitFor(() => expect(screen.getByTestId('hub-run-running').textContent)
      .toBe('Running study… 2 of 2 calculation steps · 0:00 elapsed'))
    await client.invalidateQueries({ predicate: isStudy })
    await waitFor(() => expect(screen.getByTestId('hub-run-running').textContent)
      .toBe('Running study… 0 of 2 calculation steps · 0:00 elapsed'))
  })

  it('failed: the error and Run again', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'failed', error: 'solver infeasible', report: null })
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-run-error').textContent)
      .toContain('solver infeasible'))
    expect(screen.getByTestId('hub-run-start').textContent).toBe('Run the reliability study again')
  })

  it('aborted: says so and offers Run again', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'aborted', report: null })
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-run-error').textContent).toMatch(/Stopped/))
    expect(screen.getByTestId('hub-run-start').textContent).toBe('Run the reliability study again')
  })
})

// P24-FE re-gate note 2 (P25 step 0): when only the template read failed the
// card cannot know the template's recommended settings, so Run must not
// silently start the default-site-type study. It is disabled with a plain
// reason and a Retry that re-reads the template; once the read recovers Run
// posts the template's body.

// card cannot know the template's recommended settings, so Run must not
// silently start the default-site-type study. It is disabled with a plain
// reason and a Retry that re-reads the template; once the read recovers Run
// posts the template's body.
describe('GoalStudyRun when the template read failed', () => {
  it('disables Run with a plain reason and a Retry that recovers', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockRejectedValueOnce(new Error('500'))
    const user = mount()
    const reason = await screen.findByTestId('hub-run-template-error')
    expect(reason.textContent).toMatch(/recommended settings could not be read/)
    expect(reason.textContent).not.toMatch(/eh_template|500/)
    expect((screen.getByTestId('hub-run-start') as HTMLButtonElement).disabled).toBe(true)
    // P30 (B8): the disabled Run says why.
    expect(screen.getByTestId('hub-run-start').getAttribute('title'))
      .toBe('The template could not be read: retry below.')
    await user.click(screen.getByTestId('hub-run-start'))
    expect(resultsApi.startEhStudy).not.toHaveBeenCalled()

    await user.click(screen.getByTestId('hub-run-template-retry'))
    await waitFor(() => expect(screen.queryByTestId('hub-run-template-error')).toBeNull())
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement)
      .disabled).toBe(false))
    expect(screen.getByTestId('hub-run-start').getAttribute('title')).toBeNull()
    await user.click(screen.getByTestId('hub-run-start'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledTimes(1))
    expect(vi.mocked(resultsApi.startEhStudy).mock.calls[0][0])
      .toEqual(buildGoalFreeStudyBody('weak_flexible', formFromTemplate(DC_TEMPLATE)).body)
  })

  it('an own network (template read → null) runs as before', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(null)
    mount()
    await waitFor(() => expect((screen.getByTestId('hub-run-start') as HTMLButtonElement)
      .disabled).toBe(false))
    expect(screen.queryByTestId('hub-run-template-error')).toBeNull()
  })
})
