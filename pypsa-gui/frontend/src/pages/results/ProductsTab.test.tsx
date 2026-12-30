import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import type { ProcessAmount, ProcessProduct, ProcessUnit, ProcessView } from '../../api/types'
import ProductsTab, { averageOutput, runningShare } from './ProductsTab'

// A5.2 S6b: the tab reads one bound view; it is built from the per-route mocks below.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getProcessView: vi.fn(), getLcoh: vi.fn(), getLcoa: vi.fn() } }
})

type Lcoh = NonNullable<Awaited<ReturnType<typeof resultsApi.getLcoh>>>
const amt = (t: number | null): ProcessAmount => ({ value: t, unit: 'MWh', t, flag: null })
const product = (bus: string, carrier: string, t: number): ProcessProduct => ({
  bus, carrier, unit: 'MWh', t_per_unit: 0.03, production: amt(t), delivery: amt(t),
  buy_in: { ...amt(0), carriers: [] }, lost: { ...amt(0), eur: 0, carriers: [] }, inventory: [],
})
const unit = (name: string, bus: string, running: number | null, weighted: number | null): ProcessUnit =>
  ({ name, product_bus: bus, running_hours: running, weighted_hours: weighted })
const view = (products: ProcessProduct[], process_units: ProcessUnit[]): ProcessView => ({ products, process_units })
const period = (p: number) => ({ period: p, h2_produced_mwh: 1, capex_eur: 1, vom_cost_eur: 1, electricity_cost_eur: 1,
  lcoh_eur_per_mwh_h2: 1, lcoh_eur_per_kg_h2: 4.2561 })
// A flat run sends `by_period: []` (services/results/lcoh.py), not an absent key.
const lcoh = (kg: number, by_period: Lcoh['total'] extends infer T ? (T extends { by_period?: infer B } ? B : never) : never = []): Lcoh => ({
  rows: [], currency: 'EUR',
  total: { h2_produced_mwh: 1, capex_eur_per_year: 1, capex_eur: 1, vom_cost_eur: 1, electricity_cost_eur: 1, lcoh_eur_per_mwh_h2: 1,
    lcoh_eur_per_kg_h2: kg, by_period },
})
const H2_VIEW = view([product('H2 bus', 'H2', 240)], [unit('electrolyser', 'H2 bus', 6, 8)])

const NH3_VIEW = view([product('NH3 bus', 'NH3', 600)], [unit('haber', 'NH3 bus', 24, 24)])
type Lcoa = NonNullable<Awaited<ReturnType<typeof resultsApi.getLcoa>>>
const lcoa = (perT: number, buses = ['NH3 bus'], currency = 'EUR'): Lcoa => ({
  rows: buses.map(bus => ({ name: `hb ${bus}`, bus, nh3_t: 600, cost_eur: 1, lcoa_eur_per_t: perT })), currency,
  total: { lcoa_eur_per_t: perT, nh3_t: 600, cost_eur: 1, t_basis: [], buses },
})
const costValue = (bus: string) =>
  screen.getByTestId(`products-${bus}-cost`).querySelector('[data-kpi-value]')?.getAttribute('data-kpi-value')

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(null)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ProductsTab /></QueryClientProvider>)
}

it('hydrogen: kg/h and the LCOH read verbatim (equals the report figure)', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(H2_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(lcoh(4.2561))
  mount()
  expect((await screen.findByTestId('products-H2 bus-cost')).textContent).toContain('4.26')
  expect(screen.getByTestId('products-H2 bus-cost').textContent).toMatch(/€\s[\d.]+\/kg/)
  expect(screen.getByTestId('products-H2 bus-rate').textContent).toContain('kg/h')
  expect(screen.getByTestId('products-electrolyser-running').textContent).toContain('75')
  expect(screen.queryByTestId('products-H2 bus-no-cost')).toBeNull()
})

it('ammonia: t/d output and the cost per tonne in the report\'s notation (ResultsCard.test pins the same literals)', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(612.4))
  mount()
  expect((await screen.findByTestId('products-NH3 bus-rate')).textContent).toContain('t/d')
  await screen.findByText('Cost of ammonia')
  expect(costValue('NH3 bus')).toBe('€\u00a0612/t')
  expect(screen.queryByTestId('products-NH3 bus-no-cost')).toBeNull()
})

it('a cost per tonne from 1,000 is written in full, never as k, in the read\'s currency', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(1150.4, ['NH3 bus'], 'USD'))
  mount()
  await screen.findByText('Cost of ammonia')
  expect(costValue('NH3 bus')).toBe('$\u00a01,150/t')
})

it('without ammonia synthesis a product keeps the plain note that no cost per tonne exists', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(view([product('steel bus', 'steel', 600)], [unit('dri', 'steel bus', 24, 24)]))
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue({ rows: [], total: null, currency: 'EUR' })
  mount()
  expect((await screen.findByTestId('products-steel bus-no-cost')).textContent).toMatch(/No cost per tonne/)
  expect(screen.queryByTestId('products-steel bus-cost')).toBeNull()
})

it.each([
  ['a failed read', () => vi.mocked(resultsApi.getLcoa).mockRejectedValue(new Error('500')), /could not be read/],
  ['an integer solve', () => vi.mocked(resultsApi.getLcoa).mockResolvedValue(
    { rows: [], total: null, currency: 'EUR', unavailable_reason: 'mip', message: 'An integer solve has no prices.' }), /integer solve has no prices/],
  ['no ammonia made', () => vi.mocked(resultsApi.getLcoa).mockResolvedValue(
    { ...lcoa(1), total: null }), /made no ammonia/],
  ['two product buses', () => vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(612.4, ['NH3 bus', 'NH3 b'])), /several product buses/],
])('%s: the ammonia cost says why, never 0', async (_case, arrange, reason) => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  arrange()
  mount()
  await screen.findByText('Cost of ammonia')
  const tile = screen.getByTestId('products-NH3 bus-cost')
  expect(tile.textContent).toMatch(reason)
  expect(tile.textContent).not.toMatch(/€\s?0/)
})

// The engine's own `not_established` texts (lcoa.py): ids and engine words stay in the tooltip, never the sentence.
it.each([
  'the NH3 bus nh3 has unit none, neither t nor MWh',
  'the dispatch of haber_bosch is missing',
  'the capital cost of haber_bosch is missing',
])('a part it cannot value ("%s") reads one plain sentence, the detail as the tooltip', async (detail) => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue({ rows: [], total: null, currency: 'EUR', not_established: detail })
  mount()
  await screen.findByText('Cost of ammonia')
  const tile = screen.getByTestId('products-NH3 bus-cost')
  expect(tile.textContent).toContain('Not available: the cost per tonne needs a result this solve does not have.')
  expect(tile.textContent).not.toMatch(/haber_bosch|NH3|dispatch|nh3/)
  expect(tile.getAttribute('title')).toBe(`The engine could not value: ${detail}.`)
})

it('while the view is read, no cost and no no-cost note shows (one read, A5.2 S6b)', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockReturnValue(new Promise(() => {}))
  mount()
  expect(await screen.findByText('Reading the products…')).toBeTruthy()
  expect(screen.queryByTestId('products-NH3 bus-no-cost')).toBeNull()
  expect(screen.queryByTestId('products-NH3 bus-cost')).toBeNull()
})

it('A5.2 S6b: the tab root carries the bound view\'s binding with each part\'s state', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(612.4))
  mount()
  const root = await screen.findByTestId('products-tab')
  expect(root.getAttribute('data-result-tab')).toBe('products')
  const binding = JSON.parse(root.getAttribute('data-result-binding') ?? '{}')
  expect([binding.view, binding.process_view_state, binding.lcoh_state, binding.lcoa_state])
    .toEqual(['products', 'shown', 'not_run', 'shown'])
})

it('A5.2 S6b: an unreadable ammonia cost says it could not be read, never "no cost worked out"', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockRejectedValue(new Error('500'))
  mount()
  await vi.waitFor(() => expect(screen.getByTestId('products-NH3 bus-cost').textContent)
    .toContain('The cost of ammonia could not be read. Try again in a moment.'))
  // UX (57): a cost that could not be read is "Read failed", never "Not modelled".
  expect(screen.getByTestId('products-NH3 bus-cost').getAttribute('data-state')).toBe('read_failed')
  expect(screen.queryByTestId('products-NH3 bus-no-cost')).toBeNull()
})

it('A5.2 S6b: a whole view that failed says it could not be read, never "nothing made"', async () => {
  const { displayedResultsApi } = await import('../../api/displayedResults')
  const spy = vi.spyOn(displayedResultsApi, 'products').mockRejectedValue(new Error('409'))
  mount()
  expect((await screen.findByTestId('products-unavailable')).textContent).toBe('The products could not be read. Try again in a moment.')
  expect(screen.queryByTestId('products-empty')).toBeNull()
  spy.mockRestore()
})

it('A5.2 S6b (GK B S1): a process view not run beside an unreadable cost shows that cost\'s line, bound', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue({ available: false, products: [], process_units: [] } as never)
  vi.mocked(resultsApi.getLcoh).mockRejectedValue(new Error('500'))
  mount()
  const root = await screen.findByTestId('products-part-unreadable')
  expect(root.textContent).toBe('The hydrogen cost (LCOH) could not be read. Try again in a moment.')
  expect(JSON.parse(root.getAttribute('data-result-binding') ?? '{}').lcoh_state).toBe('unreadable')
  expect(screen.queryByTestId('products-empty')).toBeNull()
})

it('A5.2 S6b (GK B (110) ask 1): a process view not run beside only an unreadable LCOA shows that line, bound', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue({ available: false, products: [], process_units: [] } as never)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockRejectedValue(new Error('500'))
  mount()
  const root = await screen.findByTestId('products-part-unreadable')
  expect(root.textContent).toBe('The cost of ammonia could not be read. Try again in a moment.')
  const binding = JSON.parse(root.getAttribute('data-result-binding') ?? '{}')
  expect([binding.lcoh_state, binding.lcoa_state]).toEqual(['not_run', 'unreadable'])
})

it('A5.2 S6b (GK B (110) ask 3): a process view not run beside a shown cost is refused, so it reads as unreadable, never "not solved"', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue({ available: false, products: [], process_units: [] } as never)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(612.4))
  mount()
  expect((await screen.findByTestId('products-unavailable', {}, { timeout: 4000 })).textContent)
    .toBe('The products could not be read. Try again in a moment.')
})

it('A5.2 S6b: nothing solved (every part not run) shows the not-solved state, not "no product"', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue({ available: false, products: [], process_units: [] } as never)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  mount()
  await vi.waitFor(() => expect(screen.queryByText('Reading the products…')).toBeNull())
  expect(screen.queryByTestId('products-empty')).toBeNull()
  expect(screen.queryByTestId('products-tab')).toBeNull()
})

it('the figure carries the hub tile\'s sentence as its hint', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(NH3_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  vi.mocked(resultsApi.getLcoa).mockResolvedValue(lcoa(612.4))
  mount()
  await screen.findByText('Cost of ammonia')
  expect(screen.getByTestId('products-NH3 bus-cost').getAttribute('title')).toBe(
    'Levelised cost of the ammonia this design produces, per tonne: its fixed cost, variable cost, '
    + 'electricity and hydrogen at their prices, over the tonnes made.')
})

it('averageOutput and runningShare are unit changes of read figures, null when a figure is missing', () => {
  expect(averageOutput(product('b', 'H2', 24), 24)).toEqual({ value: '1000.0', unit: 'kg/h' })
  expect(averageOutput(product('b', 'NH3', 1), 24)).toEqual({ value: '1.0', unit: 't/d' })
  expect(averageOutput(product('b', 'NH3', 1), null)).toBeNull()
  // two uneven periods (backend test_two_uneven_periods...): 240 t over 90 weighted hours = 64.0 t/d
  expect(averageOutput(product('b', 'NH3', 240), 90)).toEqual({ value: '64.0', unit: 't/d' })
  expect(runningShare(unit('u', 'b', 3, 12))).toBe(25)
  expect(runningShare(unit('u', 'b', null, 12))).toBeNull()
})

it('a failed process view says "not available", never a blank or a zero', async () => {
  vi.mocked(resultsApi.getProcessView).mockRejectedValue(new Error('409'))
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(null)
  mount()
  expect((await screen.findByTestId('products-unavailable')).textContent).toBe('The process view could not be read. Try again in a moment.')
})

it('a failed LCOH read shows the hydrogen cost as a failed read with the reason, never 0', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(H2_VIEW)
  vi.mocked(resultsApi.getLcoh).mockRejectedValue(new Error('404'))
  mount()
  await vi.waitFor(() => expect(screen.getByTestId('products-H2 bus-cost').textContent).toContain('The hydrogen cost (LCOH) could not be read. Try again in a moment.'))
  expect(screen.getByTestId('products-H2 bus-cost').getAttribute('data-state')).toBe('read_failed')
  expect(screen.getByTestId('products-H2 bus-cost').textContent).not.toMatch(/€\s0(\.0+)?\/kg/)
  expect(screen.getByTestId('products-H2 bus-made').textContent).toContain('240')
})

it('names the electrolysers that never run under the hydrogen cost that includes them', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(H2_VIEW)
  const runs = { name: 'runs', carrier: 'electrolysis', p_nom_opt_mw: 5, efficiency: 0.7, capex_eur_per_year: 1000, capex_eur: 1000,
    vom_cost_eur: 0, electricity_cost_eur: 0, h2_produced_mwh: 100, lcoh_eur_per_mwh_h2: 10, lcoh_eur_per_kg_h2: 0.33 }
  const idle = { ...runs, h2_produced_mwh: 0, lcoh_eur_per_mwh_h2: null, lcoh_eur_per_kg_h2: null }
  vi.mocked(resultsApi.getLcoh).mockResolvedValue({ ...lcoh(4.2561), rows: [runs, { ...idle, name: 'spare' }, { ...idle, name: 'free', capex_eur: 0 }] })
  mount()
  expect((await screen.findByTestId('products-lcoh-idle')).textContent)
    .toBe('The cost of hydrogen includes the fixed cost of electrolysers that are built but never run: spare.')
})

it('no hydrogen produced (lcoh total null) says so, never 0 €/kg', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(H2_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue({ rows: [], total: null, currency: 'EUR' })
  mount()
  await vi.waitFor(() => expect(screen.getByTestId('products-H2 bus-cost').textContent).toContain('no hydrogen produced by an electrolyser'))
  expect(screen.getByTestId('products-H2 bus-cost').textContent).not.toMatch(/€\s[\d.]+\/kg/)
})

it('the cost basis is the server\'s: by_period listed reads across all periods, absent reads the modelled year', async () => {
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(H2_VIEW)
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(lcoh(4.2561, [period(2030), period(2040)]))
  const first = mount()
  await vi.waitFor(() => expect(screen.getByTestId('products-H2 bus-cost').textContent).toContain('Across all investment periods.'))
  expect(screen.getByTestId('products-H2 bus-cost').textContent).not.toContain('For the modelled year')
  first.unmount()
  vi.mocked(resultsApi.getLcoh).mockResolvedValue(lcoh(4.2561))
  mount()
  await vi.waitFor(() => expect(screen.getByTestId('products-H2 bus-cost').textContent).toContain('For the modelled year.'))
  expect(screen.getByTestId('products-H2 bus-cost').textContent).not.toContain('Across all')
})
