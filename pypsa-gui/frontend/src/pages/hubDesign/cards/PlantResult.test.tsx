// Template-e2e 27 (TE2E-27-RUN-1): on a generation-only plant with no load, Guided's
// Results shows the optimisation's net revenue, with the NPV and IRR of the investment
// case; never "Go to Goal and run the study", and no reliability-against-cost front.
import { runStamp } from '../../../components/SourceRunLine'
import END_VALUE_REASONS from '../../results/investment/endValueReasons.json'
import { signedMoney } from '../../../utils/money'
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
import { IC_NEEDS_SOLVE, IC_NOT_RUN, IC_WAITS, NET_REVENUE_NOT_RUN, NET_REVENUE_RUNNING } from './PlantResult'
import { HEADLINES } from '../../results/investment/financeModel'
import { NET_REVENUE_BASIS } from '../../results/costBasis'
import { getObjectiveDecomposition } from '../../../api/results'
import { useProjectRun } from '../../../hooks/useProjectRun'
import { RUN_NAME } from '../../../utils/runStatus'
import { OUT_OF_DATE_FIGURES_REASON, OUT_OF_DATE_REASON } from '../../../components/ResultsOutOfDate'

vi.mock('../../../hooks/useProjectFlow', () => ({ useProjectFlow: vi.fn() }))
// The front tile runs the Goal's study (DC COH 11); FrontTile.test covers it.
vi.mock('./FrontTile', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./FrontTile')>()), FrontTile: () => null,
}))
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
vi.mock('../../../api/results', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/results')>()), getObjectiveDecomposition: vi.fn(),
}))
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
const optimisation = (freshness: string, extra = {}) => vi.mocked(useProjectFlow).mockReturnValue({ flow: { deferred: false,
  run_request: { optimisation: true, study: false, loadflow: false },
  sections: [{ section: 'results', freshness_by_kind: { optimisation: freshness, study: null, loadflow: null }, ...extra }] },
} as unknown as ReturnType<typeof useProjectFlow>)
// A plain solve: the decomposition shows nothing in the objective but revenue and cost.
const DEC = { n_objective: -4.552e6, n_objective_constant: 0, existing_asset_constant: 0, lp_total: -4.552e6,
  cost_breakdown_total: -4.552e6, gap_eur: 0, lp_total_scope: 'horizon', nonextendable_fixed_cost_eur: 0,
  period_weighting_adjustment_eur: 0, reserve_revenue_eur: 0, residual_gap_eur: 0, discount: null }
const IC_DONE = { status: 'done', finished_at: Date.UTC(2026, 10, 28, 18, 30) / 1000,
  report: { present: true, stale: false, changed: [], verdict: { state: 'fresh', broken: [] } } }
const IC_REPORT = { npv_at_wacc: 29_333_318, project_irr_post_tax: 0.0812, project_irr_pre_tax: 0.095,
  created_at: Date.UTC(2026, 10, 28, 18, 30) / 1000, sections: { project: { status: 'ok', payload: { currency: 'EUR' } } } }

beforeEach(() => {
  // The optimisation is current (the study is not offered here).
  optimisation('fresh')
  vi.mocked(getObjectiveDecomposition).mockResolvedValue(DEC as never)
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
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); vi.mocked(useProjectRun).mockReturnValue(null) })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><ResultsCard /></QueryClientProvider>)
}
const card = () => screen.getByTestId('hub-card-results').textContent ?? ''

describe('Guided Results on a plant with no load', () => {
  it('shows the optimisation outcome as net revenue, never "Go to Goal"', async () => {
    mount()
    const net = await screen.findByTestId('hub-plant-net-revenue')
    expect(net.textContent).toContain('Net revenue per year')
    // The cost was −€4.55 m: the plant earns €4.55 m more than it costs, so the net revenue is positive.
    expect(net.textContent).toMatch(/€\s4\.6\sm/)
    expect(net.textContent).not.toMatch(/[-−]€/)
    expect(net.textContent).toContain(NET_REVENUE_BASIS)
    expect(net.getAttribute('data-state')).toBe('ready')
    expect(screen.getByTestId('hub-plant-source-from').textContent).toMatch(/^From the optimisation, /)
    expect(card()).not.toMatch(/Go to Goal|run the study|Yearly cost|verdict, cost and risks/)
    // No front to trade reliability against: no front tile on this site.
    expect(screen.queryByText(/Cost, reliability and CO₂ front/)).toBeNull()
    // The TE2E-11 statement stays, once (issue 11 owns it).
    expect(screen.getByTestId('hub-results-no-verdict').textContent).toContain('No reliability verdict for this site type.')
    expect(screen.getByTestId('hub-results-no-verdict').textContent).toContain(
      'Check instead: the net revenue, and the NPV and IRR from the investment case.')  // UX 35 #5
  })

  it('a plant that costs more than it earns reads a negative net revenue', async () => {
    solved(1_200_000)
    mount()
    expect((await screen.findByTestId('hub-plant-net-revenue')).textContent).toMatch(/-€\s1\.2\sm/)
  })

  it('before the optimisation: "Not run yet" and the way to Readiness and run', async () => {
    vi.mocked(simulationApi.getStatus).mockResolvedValue(
      { running: false, status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' } as never)
    mount()
    await waitFor(() => expect(card()).toContain(NET_REVENUE_NOT_RUN))
    expect(screen.getByRole('button', { name: 'Go to Readiness and run ›' })).toBeTruthy()
    expect(card()).not.toMatch(/Go to Goal/)
  })

  it('"Go to Readiness and run ›" asks section 9 to scroll to its Run block (UX 35 #1)', async () => {
    vi.mocked(simulationApi.getStatus).mockResolvedValue(
      { running: false, status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' } as never)
    mount()
    // The study card's own link has the same words (MG-02): wait for the plant's card first.
    await screen.findByTestId('hub-plant-result')
    const link = await screen.findByRole('button', { name: 'Go to Readiness and run ›' })
    link.click()
    expect(useUIStore.getState().runBlockScrollRequest).toBe(true)
  })

  it('before the optimisation the case cannot run: its button is disabled, with the reason (UX 35 #6)', async () => {
    vi.mocked(simulationApi.getStatus).mockResolvedValue(
      { running: false, status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' } as never)
    mount()
    await waitFor(() => expect(card()).toContain(NET_REVENUE_NOT_RUN))
    await waitFor(() => expect(screen.getByTestId('ic-not-run').textContent).toBe(IC_NEEDS_SOLVE))
    expect((screen.getByTestId('ic-run') as HTMLButtonElement).disabled).toBe(true)
  })

  it('running texts are whole sentences, no "; " (UX 35 #1)', () => {
    for (const t of [NET_REVENUE_RUNNING, IC_WAITS, IC_NEEDS_SOLVE]) expect(t).not.toContain(';')
  })

  it('a dash NPV gives the case\'s own reason in plain words (UX 35 #4)', async () => {
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, npv_at_wacc: { reason: 'the cash flows never change sign' } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('unavailable'))
    expect(screen.getByTestId('hub-plant-npv').textContent).toContain('Not established: the cash flows never change sign.')
  })

  it('a pre-tax NPV beside a set tax pack does not say there is none', async () => {
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, npv_at_wacc: null, sections: {
      project: { status: 'ok', payload: { project_pre_tax_npv: 3e6 } },
      tax: { status: 'not_established', note: 'tax losses are not set', payload: { tax_pack_id: 'eu_de' } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').textContent)
      .toContain('The after-tax figure is not established. The investment case says why.'))
  })

  it('the IRR label is Expert\'s own (HEADLINES parity)', async () => {
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr')).toBeTruthy())
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain(HEADLINES.find(h => h.id === 'project_irr_post_tax')!.label)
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
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('ready'))
    expect(screen.getByTestId('hub-plant-npv').textContent).toMatch(/€\s*29\s*m/)
    // Its own source line, apart from the optimisation's (UX 35, 5).
    expect(screen.getByTestId('hub-plant-ic-source').textContent).toMatch(/^From the investment case, 2026-11-28 \d\d:\d\d$/)
    expect(screen.getByTestId('hub-plant-source-from').textContent).toMatch(/^From the optimisation, /)
    expect(screen.getByTestId('hub-plant-npv').textContent).toContain('Project NPV at the WACC')
    const irr = screen.getByTestId('hub-plant-irr')
    expect(irr.textContent).toContain('Project IRR, after tax (unlevered)')
    expect(irr.textContent).toContain('8.1')
    expect(irr.textContent).toContain('%')
    expect(irr.getAttribute('data-state')).toBe('ready')
    // The cost of equity is not stated: no second NPV.
    expect(screen.queryByTestId('hub-plant-equity-npv')).toBeNull()
  })

  // FIN-10 (owner): an all-equity owner reads the NPV at their own rate too.
  it('the equity NPV beside the project NPV when the cost of equity differs from the WACC', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT,
      sections: { project: { status: 'ok', payload: { currency: 'EUR', equity_post_tax_npv: -11_189_722, cost_of_equity: 0.12, wacc_nominal: 0.08 } } } } as never)
    mount()
    const eq = await screen.findByTestId('hub-plant-equity-npv')
    expect(eq.textContent).toContain('Equity NPV, after tax (at cost of equity)')
    expect(eq.textContent).toContain(signedMoney(-11_189_722, 'EUR'))
    expect(eq.getAttribute('data-state')).toBe('ready')
    expect(screen.getByTestId('hub-plant-npv').textContent).toMatch(/€\s*29\s*m/)
  })

  it('the NPV without end value beside the project NPV (END-VALUE-1)', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT,
      sections: { project: { status: 'ok', payload: { currency: 'EUR', project_post_tax_npv_without_end_value: 23_400_000 } } } } as never)
    mount()
    const bare = await screen.findByTestId('hub-plant-npv-no-end-value')
    expect(bare.textContent).toContain('Project NPV after tax, without end value')
    expect(bare.textContent).toContain(signedMoney(23_400_000, 'EUR'))
    // Directly after the NPV, before the IRR (UX on #3559).
    expect(bare.previousElementSibling).toBe(screen.getByTestId('hub-plant-npv'))
    expect(bare.nextElementSibling).toBe(screen.getByTestId('hub-plant-irr'))
    expect(screen.getByTestId('hub-plant-npv').textContent).not.toContain('Above 0 only')
  })

  it('the NPV without end value of a report without a currency: the bare figure, never a euro', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT,
      sections: { project: { status: 'ok', payload: { project_post_tax_npv_without_end_value: 23_400_000 } } } } as never)
    mount()
    const bare = await screen.findByTestId('hub-plant-npv-no-end-value')
    expect(bare.textContent).toContain(signedMoney(23_400_000, null))
    expect(bare.textContent).toContain("in the report's currency")
    expect(bare.textContent).not.toContain('€')
  })

  it('says when only the end value makes the NPV positive', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT,
      sections: { project: { status: 'ok', payload: { currency: 'EUR', project_post_tax_npv_without_end_value: -17_000_000 } } } } as never)
    mount()
    await screen.findByTestId('hub-plant-npv-no-end-value')
    expect(screen.getByTestId('hub-plant-npv').textContent).toContain('Above 0 only because equipment still has value after the last study year.')
  })

  it('without an inflation: which field to fill in, and the NPV without end value all the same', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, npv_at_wacc: null, project_irr_post_tax: null, project_irr_pre_tax: null,
      sections: { project: { status: 'not_established', note: END_VALUE_REASONS.terminal_needs_inflation,
        payload: { currency: 'EUR', project_post_tax_npv_without_end_value: 5_000_000 } } } } as never)
    mount()
    expect((await screen.findByTestId('hub-plant-npv-no-end-value')).textContent).toContain(signedMoney(5_000_000, 'EUR'))
    expect(screen.getByTestId('hub-plant-npv').textContent).toContain('Not established: the end value needs an inflation rate. '
      + 'Enter “Inflation for the investment case” in Finance inputs, then run again.')
  })

  it('a cost in another currency is warned about under the figures it changes (MONEY-YEAR-2)', async () => {
    const said = '“Wind farm” has its cost in GBP, but this case is in EUR.'
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, sections: { project: { status: 'ok', payload: {
      currency: 'EUR', money_conversion: { warning: said, converted: [], kept: [{ asset: 'w', item: 'investment', text: 'W' }] } } } } } as never)
    mount()
    const warning = await screen.findByTestId('hub-plant-npv-warning')
    expect(warning.textContent).toBe(said)
    expect(warning.className).toContain('text-warn')
    expect(screen.getByTestId('hub-plant-npv').compareDocumentPosition(warning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(warning.compareDocumentPosition(screen.getByTestId('hub-plant-ic-source')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('no such warning on a case that is out of date: its figures are not shown', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(
      { ...IC_DONE, report: { present: true, stale: true, changed: ['finance'], verdict: { state: 'stale', broken: [] } } } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, sections: { project: { status: 'ok', payload: {
      currency: 'EUR', money_conversion: { warning: 'w', converted: [], kept: [{ asset: 'w', item: 'investment', text: 'W' }] } } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('stale'))
    expect(screen.queryByTestId('hub-plant-npv-warning')).toBeNull()
  })

  it('no equity NPV beside a pre-tax project NPV (no tax pack): never two tax bases side by side', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, npv_at_wacc: null,
      sections: { project: { status: 'ok', payload: { project_pre_tax_npv: 5e6, equity_post_tax_npv: -11_189_722,
        cost_of_equity: 0.12, wacc_nominal: 0.08 } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('ready'))
    expect(screen.getByTestId('hub-plant-npv').textContent).toMatch(/before tax/)
    expect(screen.queryByTestId('hub-plant-equity-npv')).toBeNull()
  })

  it('no equity NPV beside it when the cost of equity equals the WACC', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT,
      sections: { project: { status: 'ok', payload: { equity_post_tax_npv: -11_189_722, cost_of_equity: 0.08, wacc_nominal: 0.08 } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('ready'))
    expect(screen.queryByTestId('hub-plant-equity-npv')).toBeNull()
  })

  it('the NPV figure opens the Investment case tab, where its sensitivities are (business-case 20)', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('ready'))
    fireEvent.click(screen.getByRole('button', { name: 'Investment case ›' }))
    const ui = useUIStore.getState()
    expect(ui.activeSlidePanel).toBe('results')
    expect(ui.resultsTabRequest).toBe('investment')
    // On the case itself, not the tab's first section, Participants (e2e 2026-12-09 finance 01).
    expect(ui.resultsSectionRequest).toBe('case')
  })

  it('an IRR that hangs on its early income is no headline: the sound one stands, else the note (IRR-NOTE-1)', async () => {
    const note = 'The first payment is 3.0 % of all investment. Without the income before the next large investment the IRR would be 9.0 % instead of 24.0 %. The net present value is the better guide.'
    const marked = (irr_notes: object) => ({ ...IC_REPORT, sections: { project: { status: 'ok', payload: { irr_notes } } } })
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(marked({ project_post_tax: note }) as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr').textContent).toContain('before tax'))
    cleanup()
    vi.mocked(financeApi.getReport).mockResolvedValue(marked({ project_post_tax: note, project_pre_tax: note }) as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr').textContent).toContain(`Not shown as a main figure. ${note}`))
    // The case has the figure: the tile must not call it missing.
    expect(screen.getByTestId('hub-plant-irr').getAttribute('data-state')).toBe('ready')
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain('—')
    expect(screen.getByTestId('hub-plant-irr').textContent).not.toContain('8.1')
  })

  it('no after-tax IRR: the before-tax one under its own name', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, project_irr_post_tax: null } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr').textContent).toContain('before tax'))
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain('9.5')
  })

  it('no IRR at all: a dash with its reason in plain visible words', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, project_irr_post_tax: null,
      project_irr_pre_tax: { reason: 'the cash flows never change sign' } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-irr').getAttribute('data-state')).toBe('unavailable'))
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain('Not established: the cash flows never change sign.')
  })

  it('before the investment case: one sentence, then its button', async () => {
    mount()
    await waitFor(() => expect(screen.getByTestId('ic-not-run').textContent).toBe(IC_NOT_RUN))
    expect(screen.getByTestId('ic-run-panel').className).toContain('flex-wrap')
    expect(card()).not.toMatch(/·/)
  })

  it('while the optimisation runs: says so, and the case waits for it (never "Not run yet")', async () => {
    vi.mocked(useProjectRun).mockReturnValue({ name: RUN_NAME.solve } as never)
    mount()
    await waitFor(() => expect(card()).toContain(NET_REVENUE_RUNNING))
    expect(screen.getByTestId('hub-plant-ic-waits').textContent).toBe(IC_WAITS)
    expect(screen.queryByRole('button', { name: 'Run the investment case' })).toBeNull()
    expect(screen.queryByTestId('hub-plant-npv')).toBeNull()
    expect(screen.queryByTestId('hub-plant-irr')).toBeNull()
    expect(screen.getByTestId('hub-plant-result').textContent).not.toContain('Not run yet')
  })

  it('while the investment case runs: says so on its figures and its button', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'running' } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-ic-running').textContent).toBe('The investment case is running…'))
    expect(screen.queryByTestId('hub-plant-npv')).toBeNull()
    expect(screen.getByTestId('ic-run').textContent).toBe('Running the investment case…')
  })

  it("after an edit: net revenue is the last run's own figure, marked stale; NPV and IRR out of date", async () => {
    optimisation('stale')
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    const net = await screen.findByTestId('hub-plant-net-revenue')
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('stale'))
    // Provenance-graph 14: the run's objective is its own figure, never recombined, so it stays on screen.
    expect(net.getAttribute('data-state')).toBe('stale')
    expect(net.textContent).toContain(OUT_OF_DATE_FIGURES_REASON)
    expect(net.querySelector('[data-kpi-value]')).not.toBeNull()
    for (const id of ['hub-plant-npv', 'hub-plant-irr']) {
      const k = screen.getByTestId(id)
      expect(k.getAttribute('data-state')).toBe('stale')
      expect(k.textContent).toContain(OUT_OF_DATE_REASON)
      expect(k.textContent).not.toMatch(/€|%/)
    }
    expect(net.textContent).not.toContain('Not run yet')
  })

  it('no edit, the app now solves the project otherwise: the cause is the app, never "your latest edits"', async () => {
    optimisation('stale', { only_rules_changed: true })
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    const net = await screen.findByTestId('hub-plant-net-revenue')
    await waitFor(() => expect(net.textContent).toContain('The app now solves this project more accurately. These figures are from the last run.'))
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').textContent).toContain('The app now solves this project more accurately. Run again to see the figures.'))
  })

  it('the optimisation current but the case out of date: NPV and IRR out of date only', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(
      { ...IC_DONE, report: { present: true, stale: true, changed: ['finance'], verdict: { state: 'stale', broken: [] } } } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('stale'))
    expect(screen.getByTestId('hub-plant-irr').textContent).toContain(OUT_OF_DATE_REASON)
    expect(screen.getByTestId('hub-plant-net-revenue').getAttribute('data-state')).toBe('ready')
  })

  it('a failed re-run over an out-of-date case: out of date, never the old figures as current', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ ...IC_DONE, status: 'failed', error: 'boom',
      error_code: 'internal_error',
      report: { present: true, stale: true, changed: ['finance'], verdict: { state: 'stale', broken: ['finance'] } } } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('stale'))
    expect(screen.getByTestId('hub-plant-irr').getAttribute('data-state')).toBe('stale')
    expect(screen.queryByTestId('hub-plant-ic-source')).toBeNull()
  })

  it("the case's own time, through a stopped and a failed re-run and with no time recorded", async () => {
    // Each re-run ends later than the case it did not replace (GK I6).
    const later = Date.UTC(2026, 11, 1, 9, 0) / 1000
    const own = runStamp(IC_REPORT.created_at)!
    for (const status of ['done', 'aborted', 'failed']) {
      vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ ...IC_DONE, status, finished_at: later } as never)
      vi.mocked(financeApi.getReport).mockResolvedValue(IC_REPORT as never)
      const { unmount } = mount()
      await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state'), status).toBe('ready'))
      expect(screen.getByTestId('hub-plant-ic-source').textContent, status).toBe(`From the investment case, ${own}`)
      unmount()
    }
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ ...IC_DONE, finished_at: later } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, created_at: undefined } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').getAttribute('data-state')).toBe('ready'))
    expect(screen.queryByTestId('hub-plant-ic-source')).toBeNull()
  })

  it("the NPVs are in the case's own currency, as in Expert", async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, sections: { project: { status: 'ok', payload: {
      currency: 'USD', wacc_nominal: 0.07, cost_of_equity: 0.1, equity_post_tax_npv: -11_189_722 } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').textContent).toContain(signedMoney(29_333_318, 'USD')))
    expect(screen.getByTestId('hub-plant-equity-npv').textContent).toContain(signedMoney(-11_189_722, 'USD'))
  })

  it('a case that records no currency says so, never EUR (GK I5)', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue(IC_DONE as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ ...IC_REPORT, sections: { project: { status: 'ok', payload: {
      wacc_nominal: 0.07, cost_of_equity: 0.1, equity_post_tax_npv: -11_189_722 } } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-npv').textContent).toContain('29\u00a0m'))
    expect(screen.getByTestId('hub-plant-equity-npv').textContent).toContain('-11\u00a0m')
    for (const id of ['hub-plant-npv', 'hub-plant-equity-npv']) {
      expect(screen.getByTestId(id).textContent).toContain("in the report's currency")
    }
    expect(screen.getByTestId('hub-plant-npv').textContent).not.toContain('€')
    expect(screen.getByTestId('hub-plant-equity-npv').textContent).not.toContain('€')
  })

  it('a refused case: the checklist says what to enter, the figures do not repeat it', async () => {
    const said = 'Currency year: enter 2030 or earlier. 2031 is after the case\'s base year, 2030.'
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ ...IC_DONE, status: 'refused',
      error_code: 'money_year_after_base_year:2031:2030', error: said } as never)
    vi.mocked(financeApi.getReport).mockResolvedValue({ created_at: 1, npv_at_wacc: null, sections: { project: {
      status: 'not_established', note: `refused:money_year_after_base_year:2031:2030 (${said})`, payload: {} } } } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('ic-needs').textContent).toContain(said))
    for (const id of ['hub-plant-npv', 'hub-plant-irr']) {
      expect(screen.getByTestId(id).getAttribute('data-state')).toBe('unavailable')
      expect(screen.getByTestId(id).textContent).not.toMatch(/refused|Currency year/)
    }
  })

  it('a refusal before the case can run comes back as its needs, at once (GK B3 P5)', async () => {
    const refusal = Object.assign(new Error('409'), { response: { status: 409, data: { detail: {
      code: 'not_solved', message: 'solve the network first', needs: ['not_solved'] } } } })
    vi.mocked(financeApi.startInvestmentCase).mockRejectedValue(refusal)
    mount()
    await screen.findByTestId('hub-plant-net-revenue')
    await waitFor(() => expect(screen.getByTestId('ic-not-run')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Run the investment case' }))
    await waitFor(() => expect(financeApi.startInvestmentCase).toHaveBeenCalledTimes(1))
    expect((await screen.findByTestId('ic-need-solve')).textContent).toBe('A solved project: Run the solve')
    // "Run the solve" here is the header's gated Run, whose site_location_missing refusal shows at once
    // (AppHeader.runRequest.test), never a queue timeout (GK B3 on P5).
    // The project's one run (C#04, C#19): the header picks the study in Guided with one, else the solve.
    const requestRunSolve = vi.fn()
    const requestProjectRun = vi.fn()
    useUIStore.setState({ requestRunSolve, requestProjectRun } as never)
    fireEvent.click(screen.getByRole('button', { name: 'Run the solve' }))
    expect(requestProjectRun).toHaveBeenCalledTimes(1)
    expect(requestRunSolve).not.toHaveBeenCalled()
  })

  it('a figure with a curtailment cost in it says so, not "revenue minus cost" alone (GK B3 P1)', async () => {
    vi.mocked(getObjectiveDecomposition).mockResolvedValue(
      { ...DEC, n_objective_constant: 3e5, existing_asset_constant: null, residual_gap_eur: -2e5 } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-net-revenue').textContent).toContain('its curtailment cost'))
    expect(screen.getByTestId('hub-plant-net-revenue').textContent).not.toContain(NET_REVENUE_BASIS)
  })

  it('a run that recorded no basis claims none (GK B3 on #2140)', async () => {
    vi.mocked(simulationApi.getStatus).mockResolvedValue(
      { status: 'completed', objective: -4.552e6, solve_time: 10, dispatch: 'fresh', solved_at: '2026-11-28T18:26:00Z',
        objective_basis: 'unknown', objective_discounted_to: null } as never)
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-plant-net-revenue').textContent).toContain('was not recorded'))
    expect(screen.getByTestId('hub-plant-net-revenue').textContent).not.toContain('revenue minus cost')
  })

  it('a site that has a load keeps the study words', async () => {
    vi.mocked(getFlowScope).mockResolvedValue(SCOPE(false) as never)
    mount()
    await screen.findByTestId('hub-results-dispatch-cost')
    expect(screen.queryByTestId('hub-plant-result')).toBeNull()
    expect(card()).toContain('Go to Readiness and run ›')
  })
})
