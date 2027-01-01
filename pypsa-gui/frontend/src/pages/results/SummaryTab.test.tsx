// M3: the Summary tab renders four cards from the endpoints the detailed
// tabs use, links each to its tab, and never shows an absent quantity as
// zero (no VoLL: "not modelled"; no cap, margin or target: no "met").
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { ResultsFilterProvider } from './filterContext'
import { useResultsOutOfDateFlag } from '../../store/resultsOutOfDate'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'
import { nk } from '../../utils/queryKeys'
import type { FlowScopeRegistry } from '../../api/flow'

const flowApi = vi.hoisted(() => ({ getFlowScope: vi.fn(), getProjectFlow: vi.fn() }))
vi.mock('../../api/flow', async (orig) => ({ ...(await orig<typeof import('../../api/flow')>()),
  getFlowScope: flowApi.getFlowScope, getProjectFlow: flowApi.getProjectFlow }))

const api = vi.hoisted(() => ({
  getCostBreakdown: vi.fn(), getEmissions: vi.fn(), getLostLoad: vi.fn(), getReserveMargin: vi.fn(),
  getAdequacy: vi.fn(), getStatistics: vi.fn(), getStatus: vi.fn(), getHeadlineKpis: vi.fn(),
  getProcessView: vi.fn(),
  getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn(),
  getObjectiveDecomposition: vi.fn(), getGenerators: vi.fn(), getLinks: vi.fn(),
}))
vi.mock('../../api/network', async (orig) => {
  const actual = await orig<typeof import('../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getGenerators: api.getGenerators, getLinks: api.getLinks } }
})
vi.mock('../../api/results', async (orig) => ({
  ...(await orig<typeof import('../../api/results')>()),
  getObjectiveDecomposition: api.getObjectiveDecomposition,
}))
// A5.2 S6a: the tab reads one bound view; it is built from the resultsApi mocks below.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/simulation', async (orig) => {
  const actual = await orig<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: { ...actual.resultsApi, getCostBreakdown: api.getCostBreakdown, getEmissions: api.getEmissions,
      getLostLoad: api.getLostLoad, getReserveMargin: api.getReserveMargin, getAdequacy: api.getAdequacy,
      getStatistics: api.getStatistics, getHeadlineKpis: api.getHeadlineKpis,
      getProcessView: api.getProcessView,
      getEhStudy: api.getEhStudy, getEhReview: api.getEhReview, getEhReferenceDesign: api.getEhReferenceDesign },
    simulationApi: { ...actual.simulationApi, getStatus: api.getStatus },
  }
})

// Coherence 07 (GK B FE5): the grid row's headline is the scorecard's own count text; only this
// test feeds the hook, every other test reads the real one.
const readinessMock = vi.hoisted(() => ({ data: undefined as unknown }))
vi.mock('../../components/gridReadiness/GridReadinessScorecard', async (orig) => {
  const actual = await orig<typeof import('../../components/gridReadiness/GridReadinessScorecard')>()
  return { ...actual, useGridReadiness: (...a: Parameters<typeof actual.useGridReadiness>) => {
    const real = actual.useGridReadiness(...a)
    return readinessMock.data ? { ...real, data: readinessMock.data as typeof real.data } : real
  } }
})

import { networkApi } from '../../api/network'
import SummaryTab from './SummaryTab'
import { displayedResultsApi } from '../../api/displayedResults'

const COST = { capex: 9e6, capex_expansion: 3e6, opex: 1e6, total: 1e7, by_period: [] }
const EMISSIONS = { total_tCO2: 2500, caps: [{ name: 'co2_cap', investment_period: null, scope: 'horizon',
  cap_tCO2: 2500, used_tCO2: 2500, shadow_price_eur_per_tCO2: 85, slack_tCO2: 0, binding: true }], by_period: [] }
const STATS = [
  { level_0: 'Generator', level_1: 'solar', 'Optimal Capacity': 120, 'Installed Capacity': 20 },
  { level_0: 'Generator', level_1: 'gas', 'Optimal Capacity': 80, 'Installed Capacity': 80 },
]

function renderTab(onOpenTab = vi.fn(), period: number | null = null) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: period }}>
        <SummaryTab onOpenTab={onOpenTab} />
      </ResultsFilterProvider>
    </QueryClientProvider>,
  )
  renderedClient = qc
  return onOpenTab
}
let renderedClient: QueryClient

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 1.2e7, solve_time: 3.4 })
  api.getCostBreakdown.mockResolvedValue(COST)
  api.getHeadlineKpis.mockResolvedValue(null)
  api.getEmissions.mockResolvedValue(EMISSIONS)
  api.getLostLoad.mockResolvedValue({ total_mwh: 12, total_cost_eur: 36_000, voll_eur_per_mwh: 3000,
    shed_hours: { total: 4, by_period: {} } })
  api.getReserveMargin.mockResolvedValue(null)
  api.getAdequacy.mockResolvedValue(null)
  api.getStatistics.mockResolvedValue(STATS)
  api.getProcessView.mockResolvedValue(null)
  api.getEhStudy.mockResolvedValue(null)
  api.getEhReview.mockResolvedValue(null)
  api.getEhReferenceDesign.mockResolvedValue(null)
  api.getObjectiveDecomposition.mockResolvedValue(null)
  api.getGenerators.mockResolvedValue([])
  api.getLinks.mockResolvedValue([])
  flowApi.getProjectFlow.mockRejectedValue(new Error('no flow'))
})
afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ currentProject: null }) })

describe('the Summary tab (M3)', () => {
  it('shows the cost, its split and the new-build capital', async () => {
    renderTab()
    const card = await screen.findByTestId('summary-cost')
    // UX overhaul S3b: the headline follows the KPI tile standard (R1).
    await within(card).findByText('€9.00 M')
    expect(card.querySelector('[data-kpi-value="€10.0 M"]')).not.toBeNull()
    expect(within(card).getByText('€1.00 M')).toBeTruthy()
    expect(within(card).getByText('€3.00 M')).toBeTruthy()
  })

  it('shows the emissions and a binding cap with its shadow price', async () => {
    renderTab()
    const card = await screen.findByTestId('summary-emissions')
    await within(card).findByText(/binding/)
    expect(card.querySelector('[data-kpi-value="2.50 kt CO₂"]')).not.toBeNull()
    expect(within(card).getByText(/binding · €85\.00\/t/)).toBeTruthy()
  })

  it('says beside the CO₂ total that it is too low (E5-34)', async () => {
    api.getEmissions.mockResolvedValue({ ...EMISSIONS, efficiency_note: 'diesel_1 has no efficiency.' })
    renderTab()
    const card = await screen.findByTestId('summary-emissions')
    expect((await within(card).findByRole('note')).textContent).toBe('diesel_1 has no efficiency.')
  })

  it('shows unserved energy, its cost at VoLL and the shed hours', async () => {
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    await within(card).findByText('€36.00 k')
    expect(card.querySelector('[data-kpi-value="12.0 MWh"]')).not.toBeNull()
    expect(within(card).getByText('€36.00 k')).toBeTruthy()
    expect(within(card).getByText('4.0')).toBeTruthy()
  })

  it('no VoLL set reads "not modelled", never 0 MWh; no margin or target, no verdict', async () => {
    api.getLostLoad.mockResolvedValue(null)
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    expect(await within(card).findByText(/not modelled/)).toBeTruthy()
    expect(within(card).queryByText(/MWh/)).toBeNull()
    expect(within(card).queryByText('Reserve margin')).toBeNull()
  })

  it('dispatch without its solve settings says so, never "not modelled"', async () => {
    api.getLostLoad.mockResolvedValue(null)
    api.getStatus.mockResolvedValue({ running: false, status: 'idle', dispatch: 'fresh', solve_settings_kept: false })
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    expect(await within(card).findByText(
      "The settings of this network's last solve are not known. Run the solve again to see this result.")).toBeTruthy()
    expect(within(card).queryByText(/not modelled/)).toBeNull()
    expect(within(card).queryByText(/MWh/)).toBeNull()
  })

  it('a reserve margin the solve enforced says whether it was met', async () => {
    api.getReserveMargin.mockResolvedValue({ margin: 0.15, by_period: [{ period: 2030, met: false, binding: true }] })
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    expect(await within(card).findByText('not met')).toBeTruthy()
  })

  it('lists the key capacities with what this solve built', async () => {
    renderTab()
    const row = await screen.findByTestId('summary-cap-Generator-solar')
    expect(row.textContent).toContain('120 MW')
    expect(row.textContent).toContain('100 MW')
    expect(screen.getByTestId('summary-cap-Generator-gas').textContent).toContain('—')
  })

  it('names the buy-in and shortfall capacities in the Production tiles\' words (control-strategy 10)', async () => {
    api.getStatistics.mockResolvedValue([
      { level_0: 'Generator', level_1: 'NH3 import', 'Optimal Capacity': 32, 'Installed Capacity': 32 },
      { level_0: 'Generator', level_1: 'NH3 shortfall', 'Optimal Capacity': 32, 'Installed Capacity': 32 },
    ])
    const amt = (carriers: string[]) => ({ value: 0, unit: 'MWh', t: 0, flag: null, carriers })
    api.getProcessView.mockResolvedValue({ process_units: [], products: [{ bus: 'nh3', carrier: 'NH3', unit: 'MWh',
      t_per_unit: 0.19, production: amt([]), delivery: amt([]), buy_in: amt(['NH3 import']), lost: amt(['NH3 shortfall']),
      inventory: [] }] })
    renderTab()
    await waitFor(() => expect(screen.getByTestId('summary-cap-Generator-NH3 import').textContent).toContain('NH₃ bought in'))
    expect(screen.getByTestId('summary-cap-Generator-NH3 shortfall').textContent).toContain('NH₃ lost (shortfall)')
  })

  it('shows the solve status and the LP objective', async () => {
    renderTab()
    const status = await screen.findByTestId('summary-status')
    expect(within(status).getByText('solved')).toBeTruthy()
    expect(status.textContent).toContain('€12.00 M')
  })

  it('each card opens its tab', async () => {
    const onOpen = renderTab()
    fireEvent.click(within(await screen.findByTestId('summary-emissions')).getByRole('button', { name: /Emissions/ }))
    fireEvent.click(within(screen.getByTestId('summary-adequacy')).getByRole('button', { name: /Adequacy/ }))
    fireEvent.click(within(screen.getByTestId('summary-cost')).getByRole('button', { name: /Capacity expansion/ }))
    expect(onOpen.mock.calls.map(c => c[0])).toEqual(['emissions', 'adequacy', 'capex'])
  })

  it('says how the demand charge was taken to a full year, where no Overview tab says it (E1-07)', async () => {
    const commercial = { demand_charge_note: 'The monthly demand charge for the full year is estimated.' }
    api.getCostBreakdown.mockResolvedValue({ ...COST, commercial })
    renderTab()
    const card = await screen.findByTestId('summary-cost')
    expect((await within(card).findByTestId('demand-charge-note')).textContent).toBe(commercial.demand_charge_note)
    cleanup()
    api.getCostBreakdown.mockResolvedValue({ ...COST, commercial, by_period: [{ period: 2030, capex: 4e6, opex: 5e5, total: 4.5e6 }] })
    renderTab()
    await screen.findByText('Operating cost')
    expect(screen.queryByTestId('demand-charge-note')).toBeNull()
  })

  it('a failed expansion compute reads as unavailable, not a missing line (ui-modern 06)', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, capex_expansion: null })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('of which new build'))
    expect(cost.textContent).toContain('unavailable')
    expect(cost.textContent).toContain('This figure could not be computed for this solve.')
    expect(cost.textContent).not.toContain('€0')
  })

  it('the line is not repeated when the strip already says the figure could not be computed', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, capex_expansion: null })
    api.getHeadlineKpis.mockResolvedValue({ kind: 'network', cards: [
      { id: 'new_build_capital', value: null, unit: null, state: 'unavailable',
        reason: 'This figure could not be computed for this solve.', formula_id: null, detail: null },
    ] })
    renderTab()
    await screen.findByTestId('headline-new_build_capital')
    expect(screen.getByTestId('summary-cost').textContent).not.toContain('of which new build')
  })

  it('a busy strip card does not hide the line', async () => {
    api.getHeadlineKpis.mockResolvedValue({ kind: 'network', cards: [
      { id: 'new_build_capital', value: null, unit: null, state: 'unavailable',
        reason: 'The project is busy. Try again in a moment.', formula_id: null, detail: null },
    ] })
    renderTab()
    await screen.findByTestId('headline-new_build_capital')
    await waitFor(() => expect(screen.getByTestId('summary-cost').textContent).toContain('of which new build'))
  })

  it('says what is loading while the figures are still being read (UX-EASIER-1)', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics, api.getLostLoad]) f.mockImplementation(() => new Promise(() => {}))
    renderTab()
    expect((await screen.findByTestId('summary-loading')).textContent).toContain('Loading the costs')
  })

  it('before any solve it says there is nothing yet', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics, api.getLostLoad]) f.mockResolvedValue(null)
    renderTab()
    const empty = await screen.findByTestId('summary-empty')
    expect(empty.textContent).toMatch(/^No results yet/)
    expect(screen.queryByTestId('results-out-of-date')).toBeNull()
  })

  it('a flag left from a repeated run, with the flow no longer stale, still says there is nothing yet', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics, api.getLostLoad]) f.mockResolvedValue(null)
    flowApi.getProjectFlow.mockResolvedValue({ deferred: false, run_request: { optimisation: true, study: false, loadflow: false },
      sections: [{ section: 'results', freshness_by_kind: { optimisation: 'fresh' } }] })
    useResultsOutOfDateFlag.setState({ project: 'Demo' })
    renderTab()
    const empty = await screen.findByTestId('summary-empty')
    expect(empty.textContent).toMatch(/^No results yet/)
    useResultsOutOfDateFlag.setState({ project: null })
  })
})

describe('the Summary binds the figures it shows (A5.2 S6a)', () => {
  it('the root carries the bound view\'s binding, each part with its state', async () => {
    renderTab()
    const root = await screen.findByTestId('results-summary')
    const binding = JSON.parse(root.dataset.resultBinding ?? '{}')
    expect(root.dataset.resultTab).toBe('summary')
    expect(binding.emissions_state).toBe('shown')
    expect(binding.reserve_margin_state).toBe('not_run')
  })

  it('an unreadable part says it could not be read, never "none" (GK B S1)', async () => {
    api.getEmissions.mockRejectedValue(new Error('500'))
    api.getLostLoad.mockRejectedValue(new Error('500'))
    renderTab()
    const emissions = await screen.findByTestId('summary-emissions')
    expect(await within(emissions).findByText(/The emissions could not be read/)).toBeTruthy()
    expect(within(emissions).queryByText(/No emissions/)).toBeNull()
    const adequacy = screen.getByTestId('summary-adequacy')
    expect(within(adequacy).getByText(/The unserved energy could not be read/)).toBeTruthy()
    expect(within(adequacy).queryByText(/not modelled/)).toBeNull()
  })

  it('an unreadable reserve margin and target say so', async () => {
    api.getReserveMargin.mockRejectedValue(new Error('500'))
    api.getAdequacy.mockRejectedValue(new Error('500'))
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    expect(await within(card).findByText(/The reserve margin could not be read/)).toBeTruthy()
    expect(within(card).getByText(/The reliability target could not be read/)).toBeTruthy()
  })

  it('a view that fails whole says the summary could not be read, never "No results yet"', async () => {
    const spy = vi.spyOn(displayedResultsApi, 'summary').mockRejectedValue(new Error('409'))
    try {
      renderTab()
      const line = await screen.findByTestId('summary-unreadable')
      expect(line.textContent).toBe('The summary could not be read. Try again in a moment.')
      expect(screen.queryByTestId('summary-empty')).toBeNull()
    } finally { spy.mockRestore() }
  })

  it('with every gate unreadable the cards say so, never "No results yet"', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics]) f.mockRejectedValue(new Error('500'))
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    expect(within(cost).getByText(/The cost breakdown could not be read/)).toBeTruthy()
    expect(screen.queryByTestId('summary-empty')).toBeNull()
  })
})

describe('what stands inside and beside the total cost (CO2-TOTAL-1)', () => {
  it('names the CO₂ price inside it and the unserved penalty outside', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, co2_cost: 1000 })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('of which CO₂ price'))
    expect(cost.textContent).toContain('Penalty for unserved energy, not in the total')
    // Each "of which" stands under its own cost.
    const at = ['Capital cost', 'of which new build', 'Operating cost', 'of which CO₂ price', 'Penalty for'].map(w => cost.textContent!.indexOf(w))
    expect(at).toEqual([...at].sort((a, b) => a - b))
    expect(Math.min(...at)).toBeGreaterThanOrEqual(0)
  })
  it('links to Lost load for the penalty when one period is chosen', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, by_period: [{ period: 2030, capex: 1, opex: 1, total: 2, by_component: [] }] })
    const open = renderTab(vi.fn(), 2030)
    fireEvent.click(await screen.findByRole('button', { name: 'Penalty for unserved energy, not in the total: see Lost load' }))
    expect(open).toHaveBeenCalledWith('lostload')
  })
  it('shows a penalty the solve did not record as such', async () => {
    api.getLostLoad.mockResolvedValue({ total_mwh: 12, total_cost_eur: null, voll_eur_per_mwh: null, shed_hours: { total: 4, by_period: {} } })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('Penalty for unserved energy, not in the total—'))
  })
  it('says that the cost of a CO₂ price it cannot read is missing', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, co2_cost: null })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('its cost is missing from the total'))
    expect(cost.textContent).not.toContain('of which CO₂ price')
  })
  it('says that the removal credit is missing too when it cannot be read', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, co2_cost: null, co2_removal_credit: null })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('what it costs, and what it pays for removed CO₂, is missing from the total'))
    expect(cost.textContent).not.toContain('of which CO₂ removal credit')
  })
  it('names what is paid for removed CO₂ on a line of its own (CO2-REMOVAL-1)', async () => {
    api.getCostBreakdown.mockResolvedValue({ ...COST, co2_cost: 1000, co2_removal_credit: -400 })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('of which CO₂ removal credit'))
    expect(cost.textContent).toContain('of which CO₂ price')
  })
  it('leaves both lines out when there is neither', async () => {
    api.getLostLoad.mockResolvedValue({ total_mwh: 0, total_cost_eur: 0, voll_eur_per_mwh: 3000, shed_hours: { total: 0, by_period: {} } })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('Operating cost'))
    expect(cost.textContent).not.toMatch(/CO₂ price|CO₂ removal|Penalty/)
  })
})

describe('the Summary under the headline strip (ui-modern 03)', () => {
  const STRIP = { kind: 'energy_hub', cards: [
    { id: 'system_cost', value: 1e7, unit: 'currency/yr', state: 'ready', reason: null, formula_id: null, detail: null },
    { id: 'new_build_capital', value: 3e6, unit: 'currency/yr', state: 'ready', reason: null, formula_id: null, detail: null },
    { id: 'unserved_energy', value: 12, unit: 'MWh', state: 'ready', reason: null, formula_id: null, detail: null },
  ] }

  it('a figure the strip shows is not repeated as a card headline below', async () => {
    api.getHeadlineKpis.mockResolvedValue(STRIP)
    renderTab()
    await screen.findByTestId('headline-system_cost')
    const cost = screen.getByTestId('summary-cost')
    expect(cost.querySelector('[data-kpi-value]')).toBeNull()
    expect(cost.textContent).not.toContain('of which new build')
    // The split the strip does not carry stays, in the charts' words.
    expect(cost.textContent).toContain('Capital cost per year')
    expect(cost.textContent).toContain('Operating cost')
    const adequacy = screen.getByTestId('summary-adequacy')
    expect(adequacy.querySelector('[data-kpi-value]')).toBeNull()
    expect(adequacy.textContent).toContain('Cost at VoLL')
    expect(screen.getByTestId('summary-row-capacity').textContent).toContain('What was built, and the cost by asset')
    expect(screen.getByTestId('summary-row-capacity').textContent).not.toContain('in this solve')
    // The objective would repeat the strip's Total system cost under another name (K1).
    expect(screen.getByTestId('summary-status').textContent).not.toContain('LP objective')
  })

  it('a card narrowed to one period keeps its own headline', async () => {
    api.getHeadlineKpis.mockResolvedValue(STRIP)
    api.getCostBreakdown.mockResolvedValue({ ...COST, by_period: [{ period: 2030, capex: 4e6, opex: 5e5, total: 4.5e6 }] })
    renderTab(vi.fn(), 2030)
    await screen.findByTestId('headline-system_cost')
    expect(screen.getByTestId('summary-cost').querySelector('[data-kpi-value]')?.getAttribute('data-kpi-value')).toBe('€4.50 M')
  })

  it('capital cost over several periods is named as their sum, never per year', async () => {
    const period = (p: number) => ({ period: p, capex: 4e6, opex: 5e5, total: 4.5e6 })
    api.getCostBreakdown.mockResolvedValue({ ...COST, by_period: [period(2030), period(2040)] })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain('Capital cost, all periods'))
    expect(cost.textContent).not.toContain('Capital cost per year')
  })

  it.each([
    ['one period of 18 years', [2030], 18, null, 'Capital cost, whole period'],
    ['one period picked of two', [2030, 2040], 10, 2030, 'Capital cost, whole period'],
    ['a period of one year', [2030], 1, null, 'Capital cost per year'],
    ['several periods, none picked', [2030, 2040], 10, null, 'Capital cost, all periods'],
  ])('capital cost with %s is named for what it sums', async (_, years, length, picked, label) => {
    api.getCostBreakdown.mockResolvedValue({ ...COST,
      by_period: years.map(period => ({ period, capex: 4e6, opex: 5e5, total: 4.5e6 })) })
    vi.spyOn(networkApi, 'getInvestmentPeriods').mockResolvedValue(
      { periods: years, weightings: years.map(period => ({ period, years: length })) })
    renderTab(vi.fn(), picked)
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain(label))
  })

  it('says "solved" on the status line, never the solver term', async () => {
    renderTab()
    const status = await screen.findByTestId('summary-status')
    expect(status.textContent).toContain('Solve: solved')
    expect(status.textContent).not.toContain('optimal')
  })
})

describe('the Summary tab follows the tile standard (UX overhaul S3b)', () => {
  it('titles its cards in sentence case, not forced capitals', async () => {
    renderTab()
    const title = await screen.findByText('Cost')
    expect(title.className).not.toMatch(/uppercase/)
  })
})

describe('the Summary hands on (UX-flow #25)', () => {
  it('offers Reports and Export as the next step', async () => {
    useUIStore.setState({ activeSlidePanel: 'results', ioModalRequest: null })
    renderTab()
    fireEvent.click(await screen.findByTestId('summary-open-export'))
    expect(useUIStore.getState().ioModalRequest).toBe('export')
    fireEvent.click(screen.getByTestId('summary-open-reports'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('reports')   // Hand-off › Reports (R6)
  })
})

// W10 R1 (card-workspaces.md §4.1): one row per card in scope; the others sit
// under "Not in scope" with "Add".
describe('the Summary card rows (W10 R1)', () => {
  const ids = ['capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff']
  const registry = (on: string[]) => ({
    cards: ids.map(id => ({ id, label: id, options: [{ id: 'a', label: 'a', status: 'available', reason: null }],
      locked_reason: null, intended: [], sections: [] })),
    scope: { version: 1, groups: on, options: Object.fromEntries(ids.map(id => [id, on.includes(id) ? ['a'] : []])),
      source: 'project', preset_id: 'p' },
    preset: { version: 1, groups: on, options: {} },
  }) as unknown as FlowScopeRegistry

  it('lists the cards in scope with a headline and Open, and the rest under Not in scope', async () => {
    flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability', 'handoff']))
    const onOpen = renderTab()
    const rows = await screen.findByTestId('summary-card-rows')
    await screen.findByTestId('summary-out-grid')
    expect(within(rows).getByTestId('summary-row-capacity').textContent).toContain('in this solve')
    expect(within(rows).queryByTestId('summary-row-grid')).toBeNull()
    expect(within(rows).getByTestId('summary-not-in-scope').textContent).toContain('AC power flow')
    fireEvent.click(within(rows).getByTestId('summary-row-open-capacity'))
    expect(onOpen).toHaveBeenCalledWith('capex')
  })
  // DC-02 (owner): a dispatch solve after the study, with no edit, keeps the study's reliability figure.
  it('after a solve the reliability row keeps the study\'s figure, labelled from the earlier solve', async () => {
    flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability']))
    api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', report: null, edited_since_study: false })
    api.getEhReview.mockResolvedValue({ status: 'ok', stale: true, summary: { verdict: 'pass', mc_lole_h_per_year: 0.6, target_lole_h: 3 } })
    renderTab()
    const rows = await screen.findByTestId('summary-card-rows')
    await waitFor(() => expect(within(rows).getByTestId('summary-row-reliability').textContent)
      .toContain('0.6 h/yr, goal 3 h/yr, from the earlier solve'))
    expect(within(rows).getByTestId('summary-row-reliability').textContent).not.toContain('No reliability result yet')
  })

  // Expert audit 01: the solve's unserved energy never hides the study's verdict.
  const CAP = { target: { system: { achieved_ens_mwh: 0, cap_mwh: 382.44 } } }
  const row = async (verdict: string | null, { served, adequacy = CAP }: { served?: unknown; adequacy?: unknown } = {}) => {
    flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability']))
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 7.7e6, solve_time: 3.4, dispatch: 'none' })
    if (served instanceof Error) api.getObjectiveDecomposition.mockRejectedValue(served)
    else api.getObjectiveDecomposition.mockReturnValue(served === 'pending' ? new Promise(() => {})
      : Promise.resolve(served === undefined ? { served_from: 'live' } : served))
    api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', report: null, edited_since_study: false })
    api.getEhReview.mockResolvedValue({ status: 'ok', stale: false, summary: { verdict, mc_lole_h_per_year: 44.42, target_lole_h: 3 } })
    api.getAdequacy.mockResolvedValue(adequacy)
    renderTab()
    const rows = await screen.findByTestId('summary-card-rows')
    const text = () => within(rows).getByTestId('summary-row-reliability').textContent ?? ''
    await waitFor(() => expect(text()).toMatch(verdict ? /44\.4 h\/yr/ : /unserved/))
    if (adequacy) await waitFor(() => expect(text()).toContain('unserved'))
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    return text
  }

  it.each([['fail', 'Reliability goal not reached'], ['pass', 'Reliability goal reached'], ['inconclusive', 'Reliability goal not decided']])(
    'a %s verdict leads the reliability row, before the solve\'s unserved energy', async (verdict, word) => {
      const text = await row(verdict)
      expect(text()).toMatch(new RegExp(`${word}: expected shortfall 44\\.4 h/yr, goal 3 h/yr, from the study · In the dispatch solve: .* unserved of .* allowed`))
    })

  it('with no verdict the row keeps the solve\'s unserved energy alone', async () => {
    const text = await row(null)
    expect(text()).not.toMatch(/shortfall|In the/)
    expect(text()).toContain('unserved of')
  })

  it('with no energy cap and no reserve margin the verdict stands alone', async () => {
    const text = await row('fail', { adequacy: null })
    expect(text()).toContain('from the study')
    expect(text()).not.toMatch(/null|solve:|·/)
  })

  it.each([['failed', () => Promise.reject(new Error('boom')), "The study's verdict could not be read"],
    ['pending', () => new Promise(() => {}), "Reading the study's verdict…"]])(
    'while the review read is %s the row says so before the solve\'s unserved energy', async (_, read, words) => {
      flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability']))
      api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'off_grid', report: null, edited_since_study: false })
      api.getEhReview.mockImplementation(read)
      api.getAdequacy.mockResolvedValue(CAP)
      renderTab()
      const rows = await screen.findByTestId('summary-card-rows')
      await waitFor(() => expect(within(rows).getByTestId('summary-row-reliability').textContent)
        .toMatch(new RegExp(`${words} · .*unserved of`)))
    })

  it('names the study\'s solve when that is the one that answered', async () => {
    const text = await row('fail', { served: { served_from: 'study' } })
    await waitFor(() => expect(text()).toContain("In the study's solve: "))
  })

  it.each([['pending', 'pending'], ['failed', new Error('boom')], ['empty', null]])(
    'names no solve while the read that says which one answered is %s', async (_, served) => {
      const text = await row('fail', { served })
      expect(text()).toContain('unserved of')
      expect(text()).not.toContain('solve:')
    })

  it('an edited network marks the study\'s reliability figure out of date', async () => {
    flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability']))
    api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', report: null, edited_since_study: true })
    api.getEhReview.mockResolvedValue({ status: 'ok', stale: true, summary: { verdict: 'pass', mc_lole_h_per_year: 0.6000000001, target_lole_h: 3 } })
    renderTab()
    const rows = await screen.findByTestId('summary-card-rows')
    await waitFor(() => expect(within(rows).getByTestId('summary-row-reliability').textContent)
      .toContain('0.6 h/yr, goal 3 h/yr, from the study (out of date)'))
    expect(screen.queryByTestId('summary-row-corrected')).toBeNull()
  })

  it.each([['pass', true], [null, false]])(
    'a corrected study (verdict %s) names the cause only beside a study figure', async (verdict, shown) => {
      flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'reliability']))
      api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', report: null, edited_since_study: false, corrected_since_study: true })
      api.getEhReview.mockResolvedValue({ status: 'ok', stale: true, summary: { verdict, mc_lole_h_per_year: 0.6, target_lole_h: 3 } })
      api.getAdequacy.mockResolvedValue(CAP)
      renderTab()
      const row = within(await screen.findByTestId('summary-card-rows')).getByTestId('summary-row-reliability')
      await waitFor(() => expect(row.textContent).toContain('unserved of'))
      if (shown) {
        await waitFor(() => expect(row.textContent).toContain('from the study (out of date)'))
        expect(within(row).getByTestId('summary-row-corrected').textContent).toBe(
          'An app update corrected the reliability calculation after the study ran. Run the study again to refresh.')
      } else {
        await act(async () => { await new Promise(r => setTimeout(r, 20)) })
        expect(within(row).queryByTestId('summary-row-corrected')).toBeNull()
      }
    })
})

// A1.6 / A1.7: an unknown total or shadow price is '—', never 0.
describe('the Summary tab with unknown lost-load totals and shadow price', () => {
  it('shows null lost-load totals as —, not 0 MWh or €0', async () => {
    api.getLostLoad.mockResolvedValue({ total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
      voll_applied: true, shed_hours: { total: 0, by_period: {} } })
    renderTab()
    const card = await screen.findByTestId('summary-adequacy')
    await waitFor(() => expect(card.querySelector('[data-kpi-value="—"]')).not.toBeNull())
    expect(within(card).queryByText(/0(\.0)? MWh/)).toBeNull()
    expect(within(card).queryByText(/^€0/)).toBeNull()
    expect(screen.queryByText(/unserved$/)).toBeNull()
    expect(within(card).getAllByLabelText('Not recorded by this solve').length).toBe(2)
    expect(screen.getAllByTestId('not-recorded-note').length).toBe(1)
  })

  it('a cap whose binding is null shows —, not "not binding"; false still reads not binding', async () => {
    api.getEmissions.mockResolvedValue({ ...EMISSIONS, caps: [
      { ...EMISSIONS.caps[0], name: 'cap_unknown', binding: null, shadow_price_eur_per_tCO2: null },
      { ...EMISSIONS.caps[0], name: 'cap_slack', binding: false, shadow_price_eur_per_tCO2: 0 }] })
    renderTab()
    const card = await screen.findByTestId('summary-emissions')
    expect(await within(card).findByLabelText('Not recorded by this solve')).toBeTruthy()
    expect(card.textContent).toMatch(/Cap cap_unknown.*—/)
    expect(card.textContent).toMatch(/Cap cap_slack.*not binding/)
    expect(card.textContent?.match(/not binding/g)?.length).toBe(1)
    expect(screen.getByTestId('not-recorded-note').textContent).toBe('—: not recorded by this solve')
  })

  it('a binding cap with an unknown shadow price shows —, not €0', async () => {
    api.getEmissions.mockResolvedValue({ ...EMISSIONS, caps: [{ ...EMISSIONS.caps[0],
      shadow_price_eur_per_tCO2: null }] })
    renderTab()
    const card = await screen.findByTestId('summary-emissions')
    expect(await within(card).findByLabelText('Not recorded by this solve')).toBeTruthy()
    expect(card.textContent).toMatch(/binding · —\/t/)
    expect(within(card).queryByText(/€0/)).toBeNull()
    expect(screen.getByTestId('not-recorded-note').textContent).toBe('—: not recorded by this solve')
  })
})

// Control-strategy walkthrough 06 / improvement 2 / #1618-01: Expert names the source run too.
describe('SummaryTab source run (control-strategy 06)', () => {
  const flow = (by: Record<string, string | null>) => flowApi.getProjectFlow.mockResolvedValue(
    { deferred: false, run_request: { optimisation: true, study: true, loadflow: false },
      sections: [{ section: 'results', freshness_by_kind: by }] })

  it('after a Guided study with no solve, gives the verdict from the study and offers the solve', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics, api.getLostLoad]) f.mockResolvedValue(null)
    api.getStatus.mockResolvedValue({ status: 'idle', objective: null, solve_time: null, dispatch: 'none' })
    api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', report: null,
      edited_since_study: false, finished_at: Date.parse('2026-11-17T15:42:00Z') / 1000 })
    api.getEhReview.mockResolvedValue({ status: 'ok', stale: false,
      summary: { verdict: 'pass', mc_lole_h_per_year: 0, target_lole_h: 3 } })
    const run = vi.fn()
    useUIStore.setState({ requestDispatchSolve: run })
    renderTab()
    const verdict = await screen.findByTestId('summary-study-verdict')
    expect(verdict.textContent).toMatch(/^Reliability goal reached/)
    expect(screen.getByTestId('summary-source-from').textContent).toMatch(/^From the reliability study, 2026-11-1[78] \d\d:\d\d$/)
    expect(screen.getByTestId('summary-source-missing').textContent).toBe('The dispatch solve has not run·Run the solve')
    expect(screen.queryByTestId('summary-empty')).toBeNull()
    fireEvent.click(screen.getByTestId('summary-source-action'))
    expect(run).toHaveBeenCalledTimes(1)
  })

  it('a solved project names the dispatch solve, and the study when it has not run', async () => {
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 1.2e7, solve_time: 3.4,
      dispatch: 'fresh', solved_at: '2026-11-17T15:42:00Z' })
    flow({ optimisation: 'fresh', study: 'not_run', loadflow: 'not_run' })
    renderTab()
    await waitFor(() => expect(screen.getByTestId('summary-source-missing').textContent)
      .toBe('The reliability study has not run·Reliability goal ›'))
    expect(screen.getByTestId('summary-source-from').textContent).toMatch(/^From the dispatch solve, 2026-11-1[78] \d\d:\d\d$/)
    expect(screen.queryByTestId('summary-source-stale')).toBeNull()
  })

  // Issue 18 (UX 34 item 2 on #2140): after an edit every results route answers "out of date" (no body), and
  // when a solve ends they come back one by one. A part still empty while the results are out of date says
  // so, never "No … for this solve".
  it('an out-of-date result with only some parts back says out of date, never "No … for this solve"', async () => {
    api.getCostBreakdown.mockResolvedValue(null)
    api.getStatistics.mockResolvedValue(null)
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 1.2e7, solve_time: 3.4,
      dispatch: 'stale', solved_at: null })
    flow({ optimisation: 'stale', study: null, loadflow: 'not_run' })
    useResultsOutOfDateFlag.setState({ project: 'Demo' })
    renderTab()
    const cost = await screen.findByTestId('summary-cost')
    await waitFor(() => expect(cost.textContent).toContain(OUT_OF_DATE_TEXT))
    expect(screen.getByTestId('summary-capacity').textContent).toContain(OUT_OF_DATE_TEXT)
    expect(screen.queryByText(/No cost breakdown for this solve|No capacities for this solve/)).toBeNull()
    useResultsOutOfDateFlag.setState({ project: null })
  })

  it('a solve\'s end refreshes the capacities with the other results (one results root)', async () => {
    renderTab()
    await waitFor(() => expect(api.getStatistics).toHaveBeenCalledTimes(1))
    await renderedClient.invalidateQueries({ queryKey: nk('Demo', 'results') })
    await waitFor(() => expect(api.getStatistics).toHaveBeenCalledTimes(2))
  })

  it('a solve older than the inputs is marked out of date (GK B3 C2)', async () => {
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 1.2e7, solve_time: 3.4,
      dispatch: 'fresh', solved_at: null })
    flow({ optimisation: 'stale', study: null, loadflow: 'not_run' })
    renderTab()
    await waitFor(() => expect(screen.getByTestId('summary-source-stale').textContent).toContain('Out of date'))
    expect(screen.getByTestId('summary-source-from').textContent).toBe('From the dispatch solve')
    // A project with no study kind is not offered one.
    expect(screen.queryByTestId('summary-source-missing')).toBeNull()
  })
})

// Template-e2e 18: the solve message and the status bar show the LP objective; the strip and the Summary the
// total system cost. Where they differ, the Summary says by how much and why.
describe('the LP objective beside the total system cost (template-e2e 18)', () => {
  const STRIP = { kind: 'energy_hub', cards: [
    { id: 'system_cost', value: 194.87e6, unit: 'currency', state: 'ready', reason: null, formula_id: null, detail: null,
      trend: { basis: '', points: [{ period: 2027, value: 4e6 }, { period: 2030, value: 33e6 }, { period: 2035, value: 157.87e6 }] } },
  ] }
  const DEC = {
    n_objective: 120.29e6, n_objective_constant: 0, lp_total: 120.29e6, cost_breakdown_total: 194.87e6,
    gap_eur: -74.58e6, lp_total_scope: 'horizon', nonextendable_fixed_cost_eur: 6.61e6,
    period_weighting_adjustment_eur: -67.97e6, residual_gap_eur: 0, discount: { ref_year: 2027, real_rate: 0.049 },
  }

  it('says the objective is discounted and leaves out the existing assets, with each amount', async () => {
    api.getHeadlineKpis.mockResolvedValue(STRIP)
    api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 120.29e6,
      solve_time: 4.2, objective_basis: 'lp_objective', objective_discounted_to: 2027 })
    api.getObjectiveDecomposition.mockResolvedValue(DEC)
    renderTab()
    const line = await screen.findByTestId('summary-objective')
    expect(line.textContent).toBe('LP objective €120.29 M'
      + ' · from the total system cost €194.87 M, discounting to 2027 at 4.9 % real takes €67.97 M off'
      + " · existing assets' fixed cost (€6.61 M) is not in it")
    expect(screen.getByTestId('headline-system_cost').textContent).toContain('summed over the periods, not discounted')
  })

  it('gives every part of the line in the objective\'s scale, so they add up on sight (UX 34 on #2140)', async () => {
    api.getHeadlineKpis.mockResolvedValue({ kind: 'energy_hub', cards: [{ ...STRIP.cards[0], value: 8.6312e9 }] })
    api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 419.52e6,
      solve_time: 4.2, objective_basis: 'lp_objective', objective_discounted_to: 2027 })
    api.getObjectiveDecomposition.mockResolvedValue({ ...DEC, n_objective: 419.52e6, lp_total: 419.52e6,
      cost_breakdown_total: 8631.2e6, gap_eur: -8211.68e6, nonextendable_fixed_cost_eur: 0,
      period_weighting_adjustment_eur: -8211.68e6, discount: { ref_year: 2027, real_rate: 0.07 } })
    renderTab()
    const line = await screen.findByTestId('summary-objective')
    expect(line.textContent).toBe('LP objective €419.52 M'
      + ' · from the total system cost €8,631.20 M, discounting to 2027 at 7.0 % real takes €8,211.68 M off')
    expect(line.getAttribute('title')).not.toMatch(/n\.statistics|n\.objective/)
  })

  it('keeps the objective when the breakdown cannot be read, and never says not run', async () => {
    api.getHeadlineKpis.mockResolvedValue(STRIP)
    api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 120.29e6,
      solve_time: 4.2, objective_basis: 'lp_objective', objective_discounted_to: 2027 })
    api.getObjectiveDecomposition.mockRejectedValue(new Error('500'))
    renderTab()
    const line = await screen.findByTestId('summary-objective')
    expect(line.textContent).toBe('LP objective €120.29 M · discounted to 2027'
      + ' · The cost breakdown could not be read. Try again in a moment.')
    expect(screen.queryByText(/Not run yet|No results yet/)).toBeNull()
  })

  it("names the existing assets' fixed cost Guided's yearly cost leaves out (single period)", async () => {
    api.getHeadlineKpis.mockResolvedValue({ kind: 'energy_hub', cards: [
      { id: 'system_cost', value: 9.022e6, unit: 'currency', state: 'ready', reason: null, formula_id: null, detail: null } ] })
    api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 9.022e6,
      solve_time: 1, objective_basis: 'lp_objective', objective_discounted_to: null })
    api.getObjectiveDecomposition.mockResolvedValue({ ...DEC, n_objective: 7.609e6, n_objective_constant: 1.413e6, existing_asset_constant: 1.413e6,
      lp_total: 9.022e6, cost_breakdown_total: 9.022e6, nonextendable_fixed_cost_eur: 0,
      period_weighting_adjustment_eur: 0, discount: null })
    renderTab()
    const line = await screen.findByTestId('summary-objective')
    expect(line.textContent).toBe("LP objective €9.02 M · not discounted"
      + " · includes existing assets' fixed cost (€1.41 M), which Guided's yearly cost leaves out")
  })

  it("a plant with no load: Guided's net revenue holds that fixed cost, so the line never says it leaves it out", async () => {
    flowApi.getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: null, options: {} },
      cards: [], preset_id: null, preset_label: null, preset: null, no_load: true })
    api.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: -4.55e6,
      solve_time: 1, objective_basis: 'lp_objective', objective_discounted_to: null })
    api.getObjectiveDecomposition.mockResolvedValue({ ...DEC, n_objective: -14.26e6, n_objective_constant: 9.7e6,
      existing_asset_constant: 9.7e6, lp_total: -4.55e6, cost_breakdown_total: -4.55e6, nonextendable_fixed_cost_eur: 0,
      period_weighting_adjustment_eur: 0, discount: null })
    renderTab()
    await vi.waitFor(() => expect(screen.getByTestId('summary-objective').textContent)
      .toMatch(/includes existing assets' fixed cost \(€9\.70 M\)$/))
  })
})

describe('Key capacities leaves out the grid supply (template-e2e 18)', () => {
  const GRID_STATS = [
    { level_0: 'Generator', level_1: 'grid', 'Optimal Capacity': 500, 'Installed Capacity': 500 },
    { level_0: 'Generator', level_1: 'solar', 'Optimal Capacity': 12, 'Installed Capacity': 12 },
  ]
  const flowWith = (connection: object) =>
    flowApi.getProjectFlow.mockResolvedValue({ sections: [{ section: 'connection', ...connection }] } as never)
  it("names the server's connection limit, not the supply's placeholder 500 MW", async () => {
    api.getStatistics.mockResolvedValue(GRID_STATS)
    flowWith({ state: 'complete', connection_limit: { mw: 40, refusal: null, links: ['grid_import'] } })
    renderTab()
    await vi.waitFor(() => expect(screen.getByTestId('summary-cap-grid-note').textContent)
      .toBe("Grid supply: up to 40.0 MW, through the site's connection."))
    expect(screen.queryByTestId('summary-cap-Generator-grid')).toBeNull()
  })
  it('says an off-grid site gets none, whatever its tie is rated', async () => {
    api.getStatistics.mockResolvedValue(GRID_STATS)
    flowWith({ state: 'not_needed', connection_limit: { mw: 20, refusal: null, links: ['subsea_tie'] } })
    renderTab()
    await vi.waitFor(() => expect(screen.getByTestId('summary-cap-grid-note').textContent)
      .toBe('Grid connection: none, the site runs off the grid.'))
  })
  it('shows no grid note until the flow is read', async () => {
    api.getStatistics.mockResolvedValue(GRID_STATS)
    renderTab()
    await screen.findByText('solar', { exact: false })
    expect(screen.queryByTestId('summary-cap-grid-note')).toBeNull()
  })
})

// Template-e2e 58 (te 18 option B, UX 37): after a Guided study the Results pages read the study's own solve;
// the line names that solve and the cost is Guided's own figure, in Guided's own words.
describe('SummaryTab from the study solve (template-e2e 58)', () => {
  const STUDY_COST = 7_654_321
  const studyDone = () => {
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 7.7e6, solve_time: 3.4,
      dispatch: 'none' })
    api.getEhStudy.mockResolvedValue({ status: 'done', archetype: 'weak_flexible', edited_since_study: false,
      report: { cost_at_target_eur: STUDY_COST, period_basis: 'annualised_single_period' },
      finished_at: Date.parse('2026-11-17T15:42:00Z') / 1000 })
    api.getObjectiveDecomposition.mockResolvedValue({ n_objective: 7.7e6, lp_total: 7.7e6, cost_breakdown_total: 1e7,
      cost_before_shortfall_eur: STUDY_COST, served_from: 'study' })
  }

  it('says why the study has no cost in the figure\'s place', async () => {
    studyDone()
    api.getObjectiveDecomposition.mockResolvedValue({ n_objective: 7.7e6, lp_total: 7.7e6, cost_breakdown_total: 1e7,
      cost_before_shortfall_eur: null, cost_before_shortfall_reason: 'solved one period at a time', served_from: 'study' })
    renderTab()
    expect((await screen.findByTestId('summary-study-cost-reason')).textContent)
      .toBe('Study cost not established: solved one period at a time.')
    expect(screen.queryByTestId('summary-study-cost')).toBeNull()
  })

  it('names the study\'s solve and shows Guided\'s cost tile, word for word and the same number', async () => {
    studyDone()
    renderTab()
    const line = await screen.findByTestId('summary-source-from')
    expect(line.textContent).toMatch(/^From the reliability study's solve, 2026-11-1[78] \d\d:\d\d$/)
    const cost = await screen.findByTestId('summary-study-cost')
    // The Guided tile's label (costTileLabel) and value (fmtCurrency of cost_at_target_eur).
    const { costTileLabel } = await import('../hubDesign/plainWords')
    const { fmtCurrency } = await import('./shared')
    expect(cost.textContent).toBe(`${costTileLabel('annualised_single_period', undefined, undefined)} ${fmtCurrency(STUDY_COST)}`)
    expect(cost.textContent).toContain('(before any shortfall costs)')
    // The study's objective (with its shortfall cost) is not shown beside it as a second figure.
    expect(screen.queryByTestId('summary-objective')).toBeNull()
  })

  it('says why the cost of an older study\'s solve is not shown', async () => {
    studyDone()
    api.getObjectiveDecomposition.mockResolvedValue({ n_objective: 7.7e6, lp_total: 7.7e6, cost_breakdown_total: 1e7,
      cost_before_shortfall_eur: null, cost_before_shortfall_out_of_date: true, served_from: 'study' })
    renderTab()
    expect((await screen.findByTestId('summary-study-cost-old')).textContent)
      .toBe('Cost before shortfall: not shown. This solve is from an older version of the app. Run the study again.')
    expect(screen.queryByTestId('summary-study-cost')).toBeNull()
  })

  it('names no solve until the read that says which one answered has settled (walkthrough)', async () => {
    studyDone()
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 7.7e6, solve_time: 3.4,
      dispatch: 'fresh', solved_at: '2026-11-17T15:42:00Z' })
    let answer: (v: unknown) => void = () => {}
    api.getObjectiveDecomposition.mockReturnValue(new Promise(r => { answer = r }))
    renderTab()
    await screen.findByTestId('results-summary')
    await waitFor(() => expect(api.getObjectiveDecomposition).toHaveBeenCalled())
    expect(screen.queryByTestId('summary-source-from')).toBeNull()
    answer({ n_objective: 7.7e6, cost_before_shortfall_eur: STUDY_COST, served_from: 'study' })
    await waitFor(() => expect(screen.getByTestId('summary-source-from').textContent).toMatch(/^From the reliability study's solve/))
  })

  it('an edit since the study marks the study\'s solve out of date', async () => {
    studyDone()
    api.getEhStudy.mockResolvedValue({ status: 'done', edited_since_study: true, report: null,
      finished_at: Date.parse('2026-11-17T15:42:00Z') / 1000 })
    renderTab()
    await waitFor(() => expect(screen.getByTestId('summary-source-stale').textContent).toContain('Out of date'))
    expect(screen.getByTestId('summary-source-from').textContent).toMatch(/^From the reliability study's solve/)
  })

  it('a corrected reliability calculation leaves the study\'s solve standing', async () => {
    studyDone()
    api.getEhStudy.mockResolvedValue({ status: 'done', edited_since_study: false, corrected_since_study: true, report: null,
      finished_at: Date.parse('2026-11-17T15:42:00Z') / 1000 })
    renderTab()
    expect((await screen.findByTestId('summary-source-from')).textContent).toMatch(/^From the reliability study's solve/)
    expect(screen.queryByTestId('summary-source-stale')).toBeNull()
  })

  it('whichever solve answered is the one named, in either order', async () => {
    // A study after a solve: the backend serves the study's solve, and the line says so.
    studyDone()
    renderTab()
    expect((await screen.findByTestId('summary-source-from')).textContent).toMatch(/^From the reliability study's solve/)
    cleanup()
    // A solve after the study: the live solve answers (no header), and the line names the dispatch solve.
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 1.2e7, solve_time: 3.4,
      dispatch: 'fresh', solved_at: '2026-11-17T16:00:00Z' })
    api.getObjectiveDecomposition.mockResolvedValue({ n_objective: 1.2e7, lp_total: 1.2e7, cost_breakdown_total: 1.2e7,
      cost_before_shortfall_eur: 1.2e7, served_from: 'live' })
    flowApi.getProjectFlow.mockResolvedValue({ deferred: false, run_request: { optimisation: true, study: true, loadflow: false },
      sections: [{ section: 'results', freshness_by_kind: { optimisation: 'fresh', study: 'fresh' } }] })
    renderTab()
    await waitFor(() => expect(screen.getByTestId('summary-source-from').textContent).toMatch(/^From the dispatch solve, /))
    expect(screen.queryByTestId('summary-study-cost')).toBeNull()
  })

  it('the out-of-date state keeps the stale solve named', async () => {
    for (const f of [api.getCostBreakdown, api.getEmissions, api.getStatistics, api.getLostLoad]) f.mockResolvedValue(null)
    api.getStatus.mockResolvedValue({ status: 'completed', condition: 'optimal', objective: 1.2e7, solve_time: 3.4,
      dispatch: 'stale', solved_at: '2026-11-17T15:42:00Z' })
    flowApi.getProjectFlow.mockResolvedValue({ deferred: false, run_request: { optimisation: true, study: false, loadflow: false },
      sections: [{ section: 'results', freshness_by_kind: { optimisation: 'stale' } }] })
    useResultsOutOfDateFlag.setState({ project: 'Demo' })
    renderTab()
    const empty = await screen.findByTestId('summary-empty')
    await waitFor(() => expect(within(empty).getByTestId('summary-source-from').textContent).toMatch(/^From the dispatch solve, /))
    expect(within(empty).getByTestId('summary-source-stale').textContent).toContain('Out of date')
    expect(empty.textContent).toContain(OUT_OF_DATE_TEXT)
    expect(empty.textContent).not.toMatch(/No results yet/)
    useResultsOutOfDateFlag.setState({ project: null })
  })
})

describe('The grid row headline is the scorecard count (coherence 07)', () => {
  afterEach(() => { readinessMock.data = undefined })
  const ids = ['capacity', 'grid']
  const registry = (on: string[]) => ({
    cards: ids.map(id => ({ id, label: id, options: [{ id: 'a', label: 'a', status: 'available', reason: null }],
      locked_reason: null, intended: [], sections: [] })),
    scope: { version: 1, groups: on, options: Object.fromEntries(ids.map(id => [id, on.includes(id) ? ['a'] : []])),
      source: 'project', preset_id: 'p' },
    preset: { version: 1, groups: on, options: {} },
  }) as unknown as FlowScopeRegistry

  it('shows count.text.headline, not a recount of the rows', async () => {
    // Seven rows, but the count says 3 of 4: a recount from rows.length could not give this text.
    readinessMock.data = {
      rows: Array.from({ length: 7 }, (_, i) => ({ id: `r${i}`, section: 's' })),
      count: { text: { headline: '3 of 4 grid-readiness checks pass · 1 red flag' } },
    }
    flowApi.getFlowScope.mockResolvedValue(registry(['capacity', 'grid']))
    renderTab()
    const row = await screen.findByTestId('summary-row-grid')
    expect(row.textContent).toContain('3 of 4 grid-readiness checks pass · 1 red flag')
    expect(row.textContent).not.toContain('7')
  })
})
