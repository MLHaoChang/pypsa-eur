// Template-e2e 09 (a): Guided section 9's "Calculation steps", the study size before the Run (UX 36
// GO): it starts at the template's recommendation, edits the value the Expert panel sends, blocks an
// invalid value in Guided words, hints when the size cuts stages short, and is disabled while a study
// runs. The running line is not this field's (ux-walkthrough 03).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi, type EhReadiness } from '../../../api/simulation'
import { useUIStore } from '../../../store/uiStore'
import { buildGoalFreeStudyBody, formFromTemplate } from '../../results/EhReferenceDesignPanel'
import { goal } from '../../../test/fixtures/reliabilityGoal'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { DC_TEMPLATE, readiness } from '../testFixtures'
import { stepsHint } from '../studySteps'
import { GoalStudyRun } from './GoalStudyRun'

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

const RECOMMENDED = { ...DC_TEMPLATE, budget_solves: 6 }
const stage = (s: string, prediction: string, solves: number) =>
  ({ stage: s, prediction, solves, basis: 'upper_bound', reason: null })
// The concentrator's shape: at 6 steps the design options get 3 of the 6 they need; 9 runs them all.
const atSize = (b: number): EhReadiness => readiness({ budget_solves: b, estimated_solves: Math.min(b, 9),
  stages: [stage('ens_solve', 'run', 1), stage('fmea_top', 'run', 2), stage('levers', 'run', Math.max(0, Math.min(6, b - 3)))] })

beforeEach(() => {
  getFlowScope.mockReturnValue(new Promise(() => {}))
  useUIStore.setState({ currentProject: 'Demo', assistantDockOpen: false, readOnly: false })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'goal' })
  getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(RECOMMENDED)
  vi.mocked(resultsApi.getEhReadiness).mockImplementation(async (_a, b) => (b ? atSize(b) : readiness()))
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

const field = () => screen.getByLabelText('Calculation steps') as HTMLInputElement
const start = () => screen.getByTestId('hub-run-start') as HTMLButtonElement

describe('Guided calculation steps', () => {
  it('starts at the template\'s recommendation, with the note, and the Run sends it', async () => {
    const user = mount()
    await waitFor(() => expect(field().value).toBe('6'))
    // 6 leaves the design options short of steps, so the note gives the reason (UX 36)
    await waitFor(() => expect(screen.getByTestId('hub-run-steps-note').textContent)
      .toBe('Recommended for this template: 6, a quicker first study'))
    await waitFor(() => expect(start().disabled).toBe(false))
    await user.click(start())
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledTimes(1))
    expect(vi.mocked(resultsApi.startEhStudy).mock.calls[0][0]).toEqual(
      buildGoalFreeStudyBody('weak_flexible', formFromTemplate(RECOMMENDED)).body)
  })

  it('an edited size is what the Run sends; the note keeps the recommendation', async () => {
    const user = mount()
    await waitFor(() => expect(field().value).toBe('6'))
    await user.clear(field())
    await user.type(field(), '2')
    await waitFor(() => expect(screen.getByTestId('hub-run-steps-note').textContent)
      .toBe('Recommended for this template: 6, a quicker first study'))
    await waitFor(() => expect(start().disabled).toBe(false))
    await user.click(start())
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledTimes(1))
    expect(vi.mocked(resultsApi.startEhStudy).mock.calls[0][0].budget_solves).toBe(2)
  })

  it.each(['0', '121', '2.5'])('%s blocks the Run with the Guided words', async (v) => {
    const user = mount()
    await waitFor(() => expect(field().value).toBe('6'))
    await user.clear(field())
    await user.type(field(), v)
    await waitFor(() => expect(screen.getByTestId('hub-run-blocked').textContent)
      .toBe('Calculation steps: a whole number from 1 to 120.'))
    expect(start().disabled).toBe(true)
    expect(field().getAttribute('aria-invalid')).toBe('true')
  })

  it('a template with no recommendation: a blank field, the pack\'s own as placeholder and note', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-run-steps-note').textContent).toBe('Default: 40'))
    expect(field().value).toBe('')
    expect(field().placeholder).toBe('40')
    expect(screen.getByTestId('hub-run-steps-hint').textContent).toBe('')
  })

  it('says before the start that a study with real starts takes long, and nothing on other sites', async () => {
    mount()
    await waitFor(() => expect(start().disabled).toBe(false))
    expect(screen.queryByTestId('hub-run-time')).toBeNull()
    cleanup()
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({ real_starts: true, estimated_solves: 9 }))
    mount()
    expect((await screen.findByTestId('hub-run-time')).textContent).toMatch(/about 9 plans: it can take several hours.*in Solver settings > Dispatch \(Expert\)\.$/)
  })

  it('hints, muted and polite, when the size cuts stages short, and not when it runs them all', async () => {
    const user = mount()
    const hint = screen.getByTestId('hub-run-steps-hint')
    await waitFor(() => expect(hint.textContent).toBe(
      'At 6 steps, the study stops before it compares the design options. 9 steps runs every stage.'))
    expect(hint.getAttribute('aria-live')).toBe('polite')
    expect(hint.getAttribute('role')).toBeNull()
    expect(hint.className).toContain('text-muted')
    await user.clear(field())
    await user.type(field(), '9')
    await waitFor(() => expect(hint.textContent).toBe(''))
  })

  it('no hint when the preview fails: section 9\'s readiness still covers it', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockImplementation(async (_a, b) => {
      if (b) throw new Error('down')
      return readiness()
    })
    mount()
    await waitFor(() => expect(field().value).toBe('6'))
    await waitFor(() => expect(vi.mocked(resultsApi.getEhReadiness).mock.calls.some(c => c[1] === 120)).toBe(true))
    expect(screen.getByTestId('hub-run-steps-hint').textContent).toBe('')
  })

  it('is disabled while a study runs and says nothing more there', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running', budget_solves: 6 } as never)
    mount()
    await waitFor(() => expect(field().disabled).toBe(true))
    expect(screen.getByTestId('hub-run-steps-hint').textContent).toBe('')
    expect(screen.queryByText(/has not run/i)).toBeNull()
  })
})

it('a recommendation that runs every stage needs no reason', async () => {
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ ...DC_TEMPLATE, budget_solves: 10 })
  mount()
  await waitFor(() => expect(field().value).toBe('10'))
  const asked = (b: number) => vi.mocked(resultsApi.getEhReadiness).mock.calls.some(c => c[1] === b)
  await waitFor(() => expect(asked(120) && asked(10)).toBe(true))
  await new Promise(r => setTimeout(r, 50))
  expect(screen.getByTestId('hub-run-steps-note').textContent).toBe('Recommended for this template: 10')
  expect(screen.getByTestId('hub-run-steps-hint').textContent).toBe('')
})

describe('stepsHint', () => {
  it('names every stage left out, joined in plain words', () => {
    const at = readiness({ estimated_solves: 4, stages: [stage('fmea_top', 'skipped_budget', 0), stage('levers', 'run', 1)] })
    const max = readiness({ estimated_solves: 12, stages: [stage('fmea_top', 'run', 4), stage('levers', 'run', 6)] })
    expect(stepsHint(4, at, max)).toBe(
      'At 4 steps, the study stops before it ranks the top risks or compares the design options. 12 steps runs every stage.')
  })
  it('a stage the largest size does not run either is not blamed on the size', () => {
    const at = readiness({ estimated_solves: 2, stages: [stage('levers', 'not_established', 0)] })
    const max = readiness({ estimated_solves: 2, stages: [stage('levers', 'not_established', 0)] })
    expect(stepsHint(2, at, max)).toBeNull()
  })
  it('a study that needs more than the largest size says the largest runs the most', () => {
    const at = readiness({ estimated_solves: 6, stages: [stage('levers', 'run', 3)] })
    const max = readiness({ estimated_solves: 120, stages: [stage('levers', 'run', 117)] })
    expect(stepsHint(6, at, max)).toBe(
      'At 6 steps, the study stops before it compares the design options. The largest size, 120 steps, runs the most.')
  })
})
