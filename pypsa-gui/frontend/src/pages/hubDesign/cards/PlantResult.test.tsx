// Template-e2e 27 (TE2E-27-RUN-1): on a generation-only plant with no load, Guided's
// Results shows the optimisation's net revenue, with the NPV and IRR of the investment
// case; never "Go to Goal and run the study", and no reliability-against-cost front.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '../../../api/simulation'
import { financeApi } from '../../../api/finance'
import { getFlowScope } from '../../../api/flow'
import { networkApi } from '../../../api/network'
import { useUIStore } from '../../../store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { ResultsCard } from './ResultsCard'
import { useProjectFlow } from '../../../hooks/useProjectFlow'
import { NET_REVENUE_BASIS, NET_REVENUE_NOT_RUN } from './PlantResult'

vi.mock('../../../hooks/useProjectFlow', () => ({ useProjectFlow: vi.fn() }))
vi.mock('../../../hooks/useProjectRun', () => ({ useProjectRun: vi.fn(() => null) }))
vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    resultsApi: { ...actual.resultsApi, getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn(),
      getEhTemplate: vi.fn(), getEhLevers: vi.fn() },
    simulationApi: { ...actual.simulationApi, getStatus: vi.fn() },
  }
})
vi.mock('../../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi,
    getInvestmentCase: vi.fn(), getReport: vi.fn(), startInvestmentCase: vi.fn() } }
})
vi.mock('../../../api/flow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/flow')>()), getFlowScope: vi.fn(),
}))

const SCOPE = (noLoad: boolean) => ({
  scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
    options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: [], commercial: [],
      handoff: ['reports'] } },
  cards: [], preset_id: 'eh_ipp_hybrid', preset_label: 'Renewables IPP with battery',
  preset: { version: 1, groups: [], options: {} }, no_load: noLoad,
})
const IPP = { id: 'eh_ipp_hybrid', name: 'Renewables IPP with battery' }
const solved = (objective: number) => vi.mocked(simulationApi.getStatus).mockResolvedValue(
  { status: 'completed', objective, solve_time: 10, dispatch: 'fresh', solved_at: '2026-11-28T18:26:00Z',
    objective_basis: 'lp_objective', objective_discounted_to: null } as never)
const IC_REPORT = { npv_at_wacc: 29_333_318, project_irr_post_tax: 0.0812, project_irr_pre_tax: 0.095, sections: {} }

beforeEach(() => {
  // The optimisation is current (the study is not offered here).
  vi.mocked(useProjectFlow).mockReturnValue({ flow: { deferred: false,
    run_request: { optimisation: true, study: false, loadflow: false },
    sections: [{ section: 'results', freshness_by_kind: { optimisation: 'fresh', study: null, loadflow: null } }] },
  } as unknown as ReturnType<typeof useProjectFlow>)
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: 'hubDesign', resultsTabRequest: null,
    ehReportRequest: false })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' })
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(IPP as never)
  vi.mocked(resultsApi.getEhLevers).mockResolvedValue(null)
  vi.mocked(getFlowScope).mockResolvedValue(SCOPE(true) as never)
  vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(null)
  vi.mocked(financeApi.getReport).mockResolvedValue(null)
  vi.spyOn(networkApi, 'getInvestmentPeriods').mockResolvedValue({ periods: [2026], weightings: [] } as never)
  solved(-4_552_000)
})
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ResultsCard /></QueryClientProvider>)
}
const card = () => screen.getByTestId('hub-card-results').textContent ?? ''

describe('Guided Results on a plant with no load', () => {
  it('shows the optimisation outcome as net revenue, never "Go to Goal"', async () => {
    mount()
    const net = await screen.findByTestId('hub-plant-net-revenue')
    expect(net.textContent).toContain('Net revenue per year')
    // The cost was −€4.55 m: the plant earns €4.55 m more than it costs, so the net revenue is positive.
    expect(net.textContent).toContain('4.6')
    expect(net.textContent).not.toContain('−')
    expect(net.textContent).toContain(NET_REVENUE_BASIS)
    expect(net.getAttribute('data-state')).toBe('ready')
    expect(screen.getByTestId('hub-plant-source-from').textContent).toMatch(/^From the optimisation, /)
    expect(card()).not.toMatch(/Go to Goal|run the study|Yearly cost|verdict, cost and risks/)
    // No front to trade reliability against: no front tile on this site.
    expect(screen.queryByText(/Cost, reliability and CO₂ front/)).toBeNull()
    // The TE2E-11 statement stays, once (issue 11 owns it).
    expect(screen.getByTestId('hub-results-no-verdict').textContent).toContain('No reliability verdict for this site type.')
  })

  it('a plant that costs more than it earns reads a negative net revenue', async () => {
    solved(1_200_000)
    mount()
    expect((await screen.findByTestId('hub-plant-net-revenue')).textContent).toContain('−€')
  })

  it('before the optimisation: "Not run yet" and the way to Readiness and run', async () => {
    vi.mocked(simulationApi.getStatus).mockResolvedValue(
      { running: false, status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' } as never)
    mount()
    await waitFor(() => expect(card()).toContain(NET_REVENUE_NOT_RUN))
    expect(screen.getByRole('button', { name: /Go to Readiness and run/ })).toBeTruthy()
    expect(card()).not.toMatch(/Go to Goal/)
  })

  it('before the investment case: NPV and IRR not run, and the case runs in place, once', async () => {
    vi.mocked(financeApi.startInvestmentCase).mockResolvedValue({ status: 'running' } as never)
    mount()
    await screen.findByTestId('hub-plant-net-revenue')
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('not_run'))
    expect(screen.getByTestId('hub-plant-irr').getAttribute('data-state')).toBe('not_run')
    // One run button: the Investment tile below points here instead of offering a second.
    const runs = screen.getAllByRole('button', { name: 'Run the investment case' })
    expect(runs).toHaveLength(1)
    expect(screen.getByTestId('hub-chapter-investment-headlined')).toBeTruthy()
    fireEvent.click(runs[0])
    await waitFor(() => expect(financeApi.startInvestmentCase).toHaveBeenCalledTimes(1))
  })

  it('after the investment case: the NPV at the WACC and the after-tax IRR', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done' } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').textContent).toContain('29.3'))
    expect(screen.getByTestId('hub-plant-npv').textContent).toContain('Project NPV at the WACC')
    const irr = screen.getByTestId('hub-plant-irr')
    expect(irr.textContent).toContain('Unlevered project IRR, post-tax')
    expect(irr.textContent).toContain('8.1%')
    expect(irr.getAttribute('data-state')).toBe('ready')
  })

  it('no after-tax IRR: the before-tax one under its own name', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done' } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, project_irr_post_tax: null } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr').textContent).toContain('pre-tax'))
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain('9.5%')
  })

  it('a site that has a load keeps the study words', async () => {
    vi.mocked(getFlowScope).mockResolvedValue(SCOPE(false) as never)
    mount()
    await screen.findByTestId('hub-results-dispatch-cost')
    expect(screen.queryByTestId('hub-plant-result')).toBeNull()
    expect(card()).toContain('Go to Goal and run the study')
  })
})
