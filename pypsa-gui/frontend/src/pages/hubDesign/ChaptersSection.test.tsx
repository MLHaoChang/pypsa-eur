// The Guided report entry's tiles from the four reads (UX S6, G4/G6).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { financeApi } from '../../api/finance'
import { campusApi } from '../../api/campusElectrical'
import { getFlowScope } from '../../api/flow'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from './hubDesignStore'
import { ChaptersSection } from './ChaptersSection'
import { countFixture } from '../../components/gridReadiness/countFixture'
import type { ChapterInputs } from './chapters'

vi.mock('../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi, getInvestmentCase: vi.fn(), getReport: vi.fn() } }
})
vi.mock('../../api/flow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/flow')>()), getFlowScope: vi.fn(),
}))
vi.mock('../../api/campusElectrical', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, state: vi.fn(), gfmSettings: vi.fn(), gridReadiness: vi.fn(),
    switchgearBays: vi.fn() } }
})
vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, simulationApi: { ...actual.simulationApi, getStatus: vi.fn() } }
})

const RELIABILITY: ChapterInputs['reliability'] =
  { hasResults: true, running: false, lole: 12.38, target: 3, verdict: 'fail' }

function mount(reliability: ChapterInputs['reliability'] = RELIABILITY) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ChaptersSection reliability={reliability} /></QueryClientProvider>)
  return userEvent.setup()
}
const kpi = (id: string) => screen.getByTestId(`hub-chapter-${id}-kpi`)

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: 'hubDesign', resultsTabRequest: null, resultsSectionRequest: null })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' })
  vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done' } as never)
  vi.mocked(financeApi.getReport).mockResolvedValue({ npv_at_wacc: null,
    sections: { project: { status: 'ok', payload: { project_pre_tax_npv: -11_010_262 } } } } as never)
  // Unread scope: every card counts as in scope (useInScope), as before this mock.
  vi.mocked(getFlowScope).mockRejectedValue(new Error('no scope'))
  vi.mocked(campusApi.state).mockRejectedValue(Object.assign(new Error('409'), { response: { status: 409 } }))
  vi.mocked(simulationApi.getStatus).mockResolvedValue(
    { running: false, status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ChaptersSection', () => {
  it('four tiles in the category order, each a figure or a state in words', async () => {
    mount()
    await waitFor(() => expect(kpi('investment').getAttribute('data-state')).toBe('ready'))
    // The result groups' own names, in their order.
    expect(screen.getAllByTestId(/^hub-chapter-[a-z_]+$/).map(e => e.firstElementChild?.textContent))
      .toEqual(['Investment', 'Grid plan', 'Reliability', 'Operation'])
    expect(kpi('investment').textContent).toMatch(/before tax/)
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('not_applicable'))
    expect(kpi('reliability').getAttribute('data-kpi-value') ?? kpi('reliability').textContent).toMatch(/12\.4/)
    await waitFor(() => expect(kpi('operation').getAttribute('data-state')).toBe('not_run'))
    expect(kpi('operation').textContent).toMatch(/reliability study does not solve it/)
  })

  it('a tile opens its own detail', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-chapter-investment-open'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('investment')
    expect(useUIStore.getState().resultsSectionRequest).toBe('case')
    await user.click(screen.getByTestId('hub-chapter-grid_plan-open'))
    expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
  })

  it('no study yet: the reliability tile goes to the Goal step', async () => {
    const user = mount({ hasResults: false, running: false, lole: null, target: null, verdict: null })
    expect(kpi('reliability').getAttribute('data-state')).toBe('not_run')
    await user.click(screen.getByTestId('hub-chapter-reliability-open'))
    expect(useHubDesignStore.getState().step).toBe('goal')
  })

  it('the operation tile says an applied GFM setting needs a re-solve, with Solve (GFM-b)', async () => {
    const requestRunSolve = vi.fn()
    useUIStore.setState({ requestRunSolve })
    vi.mocked(campusApi.state).mockResolvedValue({ results: null, stale: false } as never)
    vi.mocked(campusApi.gfmSettings).mockResolvedValue({ state: 'not_run', reason: 'x', recommendation: null,
      applied: { at: 1, changes: [], hub_resolve_needed: true } } as never)
    const user = mount()
    const line = await screen.findByTestId('hub-chapter-operation-control')
    expect(line.textContent).toMatch(/Re-solve the hub: these settings change its island rows/)
    await user.click(screen.getByTestId('hub-chapter-operation-solve'))
    expect(requestRunSolve).toHaveBeenCalled()
  })

  it('the rated current per switchgear bay can be changed under the grid checks (BAY-RATING-1)', async () => {
    vi.mocked(campusApi.state).mockResolvedValue({ results: null, stale: false } as never)
    vi.mocked(campusApi.gfmSettings).mockResolvedValue({ state: 'not_run', reason: 'x', recommendation: null } as never)
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ count: countFixture() } as never)
    vi.mocked(campusApi.switchgearBays).mockResolvedValue({ not_priced_kv: [], price_year: 2025, currency: 'EUR', levels: [{ vn_kv: 11, i_rated_a: 1250,
      source: 'assumed', differs: false, prices: [] }] })
    const user = mount()
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('not_run'))
    const fold = await screen.findByTestId('hub-switchgear-bays')
    await user.click(screen.getByText('Switchgear bays'))
    expect((await screen.findByLabelText('Rated current per switchgear bay (A), 11 kV') as HTMLInputElement).value).toBe('1250')
    expect(fold.textContent).toContain('Assumed')
  })

  it('no bay settings for a project without a hub', async () => {
    mount()
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('not_applicable'))
    expect(screen.queryByTestId('hub-switchgear-bays')).toBeNull()
  })

  it('no grid-forming line when Control is out of scope (control-strategy 06)', async () => {
    const value = { version: 1, groups: ['capacity'], options: { capacity: ['x'] } }
    vi.mocked(getFlowScope).mockResolvedValue({ scope: { ...value, source: 'project', preset_id: 'p' }, cards: [],
      preset_id: 'p', preset_label: 'P', preset: value } as never)
    vi.mocked(campusApi.state).mockResolvedValue({ results: null, stale: false } as never)
    vi.mocked(campusApi.gfmSettings).mockResolvedValue({ state: 'not_run', reason: 'x', recommendation: null } as never)
    mount()
    await waitFor(() => expect(campusApi.gfmSettings).toHaveBeenCalled())
    await waitFor(() => expect(getFlowScope).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 0))
    expect(screen.queryByTestId('hub-chapter-operation-control')).toBeNull()
  })

  it('a grid-check count that could not be read still offers the run', async () => {
    vi.mocked(campusApi.state).mockResolvedValue({ results: null, stale: false } as never)
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ count:
      countFixture({ after_run: { state: 'unreadable', pass: null, judged: null, without_limit: 0, not_decided: 0, not_checked: 0 } }) } as never)
    mount()
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('read_failed'))
    expect(screen.getByTestId('hub-run-grid-checks-button')).toBeTruthy()
    expect(screen.getByTestId('hub-switchgear-bays')).toBeTruthy()   // the run's own input stays beside it
  })

  it.each([['is still on its way', () => new Promise(() => {}), 'running'],
    ['failed', () => Promise.reject(new Error('boom')), 'read_failed'],
    ['was refused', () => Promise.reject({ response: { status: 409 } }), 'unavailable']])(
    'grid checks whose read %s are not called "have not run"', async (_, read, state) => {
      vi.mocked(campusApi.state).mockResolvedValue({ results: null, stale: false } as never)
      vi.mocked(campusApi.gridReadiness).mockImplementation(read as never)
      mount()
      await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe(state))
      expect(kpi('grid_plan').textContent).not.toContain('not run')
    })

  it('the grid tile says what its count leaves out on a line of its own, not beside the figure', async () => {
    vi.mocked(campusApi.state).mockResolvedValue({ results: { compliance: [{}] }, stale: false } as never)
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ count:
      countFixture({ after_run: { state: 'ready', pass: 4, judged: 4, without_limit: 2, not_decided: 1, not_checked: 1 } }) } as never)
    mount()
    expect((await screen.findByTestId('hub-chapter-grid_plan-kpi-caveat')).textContent).toBe('2 without a limit · 1 not decided · 1 not checked')
    expect(kpi('grid_plan').querySelector('[data-kpi-value]')?.getAttribute('data-kpi-value')).toBe('4 of 4 checks pass')
  })

  it('the grid tile has no such line when every check is judged', async () => {
    vi.mocked(campusApi.state).mockResolvedValue({ results: { compliance: [{}] }, stale: false } as never)
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ count:
      countFixture({ after_run: { state: 'ready', pass: 4, judged: 4, without_limit: 0, not_decided: 0, not_checked: 0 } }) } as never)
    mount()
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('ready'))
    expect(screen.queryByTestId('hub-chapter-grid_plan-kpi-caveat')).toBeNull()
  })

  it('no control line when the project has no campus', async () => {
    mount()
    await waitFor(() => expect(kpi('grid_plan').getAttribute('data-state')).toBe('not_applicable'))
    expect(screen.queryByTestId('hub-chapter-operation-control')).toBeNull()
    expect(campusApi.gfmSettings).not.toHaveBeenCalled()
  })
})

