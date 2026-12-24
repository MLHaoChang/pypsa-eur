import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'
import { ResultsFilterProvider } from './filterContext'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import Dispatch, { linkFlowTotals, type LinkPort } from './Dispatch'
import {
  buildMultiPeriodWindowFixture, COLUMNS, WINDOW, TIMESTEPS_PER_PERIOD,
} from './__fixtures__/multiPeriodWindow'
import { findAllKpiValues, getKpiValueWithin } from '../../test/kpi'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getCostBreakdown: vi.fn(),
      getGeneratorResults: vi.fn(),
      getCurtailment: vi.fn(),
      getStorageResults: vi.fn(),
      getStorageDispatchResults: vi.fn(),
      getStoreDispatchResults: vi.fn(),
      getStoreEnergyResults: vi.fn(),
      getLoadResults: vi.fn(),
      getLinkResults: vi.fn(),
      getLostLoad: vi.fn(),
      getEconomicsByCarrier: vi.fn(),
    },
  }
})

// The tab reads its eleven parts as one bound view (A5.2 S3b-2); it carries
// what the mocked routes return for the same source and window, and answers
// null when none of the series the tab counts as solved has data, as the view does.
vi.mock('../../api/displayedResults', async () => {
  const { resultsApi } = await import('../../api/simulation')
  const dispatch = vi.fn(async (source?: 'lopf' | 'ac_pf', range?: { from: number; to: number }) => {
    const [cost_breakdown, generators, curtailment, storage, storage_dispatch, store_dispatch,
      store_energy, loads, links, lost_load, economics_by_carrier] = await Promise.all([
      resultsApi.getCostBreakdown(), resultsApi.getGeneratorResults(source, range),
      resultsApi.getCurtailment(range), resultsApi.getStorageResults(source, range),
      resultsApi.getStorageDispatchResults(source, range), resultsApi.getStoreDispatchResults(source, range),
      resultsApi.getStoreEnergyResults(source, range), resultsApi.getLoadResults(source, range),
      resultsApi.getLinkResults(source, range), resultsApi.getLostLoad(range), resultsApi.getEconomicsByCarrier(),
    ])
    if ([generators, storage, storage_dispatch, store_dispatch, store_energy, loads].every(p => p == null)) return null
    return {
      status: 'ok',
      data: { cost_breakdown, generators, curtailment, storage, storage_dispatch, store_dispatch,
        store_energy, loads, links, lost_load, economics_by_carrier },
      binding: { version: 1, project_id: 'p', scope: 'current', view: 'dispatch', source: source ?? 'lopf',
        window_from: range?.from ?? null, window_to: range?.to ?? null, data_sha256: 'a'.repeat(64) },
    }
  })
  return { displayedResultsApi: { dispatch } }
})

// The error toast is spied: the source_not_available tests below send the
// read through the real client and its interceptor.
vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn(), dismiss: vi.fn(), loading: vi.fn() }),
  toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn(), dismiss: vi.fn(), loading: vi.fn() }),
}))

vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getBuses: vi.fn(), getGenerators: vi.fn(), getStorageUnits: vi.fn(),
      getStores: vi.fn(), getLoads: vi.fn(), getLinks: vi.fn(),
      listVintageResults: vi.fn(), getSnapshots: vi.fn(), getInvestmentPeriods: vi.fn(),
    },
  }
})

// Count draws of the dispatch group charts (transparent wrapper: the real chart
// still renders).
const chartDraws = vi.hoisted(() => ({ count: 0 }))
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>()
  const counted = <P extends object>(C: React.ComponentType<P>) =>
    (props: P) => { chartDraws.count += 1; return <C {...props} /> }
  return { ...actual, AreaChart: counted(actual.AreaChart as never), LineChart: counted(actual.LineChart as never) }
})

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  const emptyTs = { index: [], columns: [], data: [] }
  // Full CostBreakdown shape (api/simulation.ts:62-110). Dispatch.tsx's own
  // hidden OPEX block reads `cost.by_component.map(...)` directly in the
  // render path with no optional chaining, falling back to it only when
  // `periodEntry?.by_component` is absent (Dispatch.tsx:1310-1311) — which
  // it is here since `filter.selectedPeriod` defaults to `null`. A
  // `{ total: 0 }` stub leaves `by_component` `undefined` and throws
  // `TypeError` during render, same failure mode as AggregatedOverview.tsx.
  vi.mocked(resultsApi.getCostBreakdown).mockReset().mockResolvedValue({
    capex: 0, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
    opex: 0, total: 0, curtailment_cost: 0,
    storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
    by_component: [], by_carrier: [], by_period: [],
  })
  vi.mocked(resultsApi.getGeneratorResults).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'], columns: ['ThermalGen'], data: [[424.24]],
  })
  vi.mocked(resultsApi.getCurtailment).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getStorageResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getStorageDispatchResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getStoreDispatchResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getStoreEnergyResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getLoadResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getLinkResults).mockReset().mockResolvedValue(emptyTs)
  // Full getLostLoad shape (api/simulation.ts:357-367): `total_mwh` /
  // `total_cost_eur` / `voll_eur_per_mwh` are required alongside the
  // index/columns/data TS payload, not optional. With `data: []`,
  // Dispatch.tsx's `lostLoadTotals` (:643-661) takes the `ts.data.length
  // === 0` branch and reads `total_mwh`/`total_cost_eur` straight off this
  // object (defaulting to 0 via `?? 0` either way, so 0 here is a no-op
  // versus the brief's under-typed literal, not a value change); neither
  // field feeds `kpis.thermal`/`kpis.totalGen`, which this test asserts on.
  vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
    index: [], columns: [], data: [],
    total_mwh: 0, total_cost_eur: 0, voll_eur_per_mwh: 0,
  })
  // Real shape is `{ by_carrier?: Record<...> }` (api/simulation.ts:337-350);
  // Dispatch.tsx reads it as `econByCarrier?.by_carrier` (:1594, :1681).
  vi.mocked(resultsApi.getEconomicsByCarrier).mockReset().mockResolvedValue({})
  // Full Bus shape (api/types.ts:1-4). `busCarrierGroups` (Dispatch.tsx:397-455)
  // and `busCarrier` (:788-794) read only `name` and `carrier` off each row
  // (via a local `Array<{ name: string; carrier?: string }>` cast); the
  // remaining fields below are inert defaults that nothing in the render
  // path this test exercises consumes.
  vi.mocked(networkApi.getBuses).mockReset().mockResolvedValue([
    {
      name: 'Bus 0', v_nom: 380, carrier: 'AC', x: 0, y: 0,
      country: '', unit: '', control: 'PQ', sub_network: '',
    },
  ])
  // Full Generator shape (api/types.ts:33-55) — 29 fields, not just the 4
  // this test cares about. `groupCols` (Dispatch.tsx:299-307), which feeds
  // `kpis.thermal`/`kpis.totalGen` via `weightedSum`, reads only `name` and
  // `carrier`; `curtailmentCost` (:703-719) reads `curtailment_cost` but
  // short-circuits to 0 before ever looking at it because `curtailTS` is
  // `emptyTs` (`ts.data.length === 0`, :705). Every other field below is an
  // inert PyPSA-default / "no constraint" value that nothing in this test's
  // render path consumes, so filling them in to satisfy the interface
  // cannot change any value the assertion depends on.
  vi.mocked(networkApi.getGenerators).mockReset().mockResolvedValue([
    {
      name: 'ThermalGen', bus: 'Bus 0', carrier: 'gas', p_nom: 100,
      p_nom_extendable: false, p_nom_min: 0, p_nom_max: null,
      p_min_pu: 0, p_max_pu: 1, control: 'PQ',
      marginal_cost: 0, capital_cost: 0, fom_cost: 0,
      overnight_cost: null, discount_rate: null, curtailment_cost: 0,
      efficiency: 1, committable: false,
      ramp_limit_up: null, ramp_limit_down: null,
      start_up_cost: 0, shut_down_cost: 0, min_up_time: 0, min_down_time: 0,
      e_sum_min: null, e_sum_max: null,
      build_year: 0, lifetime: null, unit: 'MW',
    },
  ])
  vi.mocked(networkApi.getStorageUnits).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getStores).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getLoads).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getLinks).mockReset().mockResolvedValue([])
  // Real shape is `{ results: Record<class, Record<name, {...}>> }`
  // (api/network.ts:201-207).
  vi.mocked(networkApi.listVintageResults).mockReset().mockResolvedValue({ results: {} })
  vi.mocked(networkApi.getSnapshots).mockReset().mockResolvedValue({
    count: 1, snapshots: ['2026-01-01T00:00:00'], weightings: [], ts_start: null, ts_end: null,
    can_sample_weeks: false,
  })
  vi.mocked(networkApi.getInvestmentPeriods).mockReset().mockResolvedValue({ periods: [], weightings: [] })
})

function renderPage(selectedPeriod: number | null = null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod }}>
        <Dispatch />
      </ResultsFilterProvider>
    </QueryClientProvider>,
  )
}

it('renders a distinctive thermal dispatch value sourced from the mocked results API', async () => {
  renderPage()
  // Traced against Dispatch.tsx directly. `hasResults` (:1162-1163) is true
  // (gensTS is non-null), so the component clears its "no solved network"
  // early return. Default `view` state is 'dispatch' (:1169) and
  // `effectiveMode` (useSeasonalViewMode, shared.tsx:912-956) falls back to
  // 'timeframe' because a single mocked snapshot can't satisfy
  // `weeklyAvailable`/`monthlyAvailable` — so the branch at :1631
  // (`busCarrierGroups.length <= 1 ? <DispatchStack .../> : ...`) renders
  // the legacy single-stack layout, not `CarrierKpiPanel` (our one-bus
  // fixture makes `busCarrierGroups.length === 1`). `CarrierKpiPanel` is
  // therefore never mounted and contributes no text.
  //
  // The only place the mocked 424.24 value surfaces as text is the legacy
  // "System dispatch" KPI strip at :1230, wrapped in
  // `<section style={{display: 'none'}}>` (the code comment there says this
  // was "REMOVED" in favour of per-carrier panels, but the JSX is still
  // mounted — only visually hidden). `kpis.thermal` (:730) is
  // `weightedSum(gensTS, groupCols.thermal, weightCtx, range, 'generators')`;
  // `range` (:490, via `resolveRange`) is `{from: 0, to: 0}` for the single
  // mocked row and the default (no `ResultsFilterProvider`) filter context.
  // `weightCtx` comes from `useWeightCtx(refTs)` (shared.tsx:153-174), whose
  // OWN internal query resolves our mocked `getSnapshots().weightings: []`
  // — an empty array — so `effectiveWeightAt` (shared.tsx:230) never enters
  // its weighting branch and the multiplier is 1. So
  // `kpis.thermal === 424.24` unweighted, rendering "424.24 MWh"
  // (`fmtEnergy`, shared.tsx:481-488) at the "Thermal" KPI card (:1258).
  // `kpis.totalGen` (thermal + renewable, renewable = 0) evaluates to the
  // SAME 424.24 and renders an IDENTICAL "424.24 MWh" string at the
  // "Total generation" card (:1260) — inside the SAME hidden section.
  //
  // Testing Library's `getByText`/`findByText` do not filter on CSS
  // visibility, so both hidden nodes are still queryable — but because
  // there are two of them, a single-result query (`findByText`) throws
  // "multiple elements". Use `findAllByText` (which permits >1 match) and
  // assert the literal computed string is present at least once, rather
  // than trying to disambiguate a duplicate produced by an already-hidden,
  // marked-for-removal legacy section.
  // findAllByText already throws if zero elements match, so a bare
  // toBeGreaterThan(0) is vacuous — it can never fail and leaves the count
  // unpinned. Empirically confirmed (by walking each match up to its KPI
  // card container) that the 2 matches are the "Thermal" and "Total
  // generation" cards (:1258/:1260) — two genuinely distinct render sites,
  // not one node counted twice.
  // KPI tiles round to the R1 standard (3 s.f.), so the tile shows 424 MWh.
  const matches = await findAllKpiValues('424 MWh')
  expect(matches.length).toBe(2)
})

// ── linkFlowTotals on a windowed payload ────────────────────────────────────
// Production change under test: the per-port link-flow loop inside
// `CarrierKpiPanel` (now `linkFlowTotals`) read `snapshotWeights[row]`
// positionally, with no snapshot-name or period check at all. `snapshotWeights`
// always covers the FULL horizon (/api/network/snapshots takes no from/to)
// while `row` is window-relative on a `?from=17520&to=26279` payload — so
// every link flow was multiplied by the FIRST investment period's weight
// instead of its own. Routing the loop through `effectiveWeightAt` (shared.tsx)
// makes it resolve by (period, timestep) like `weightedSum` already did.
//
// Fixture is the real payload shape: 3 periods × 8,760 snapshots, 12 columns,
// weight rows {period, timestep, objective, stores, generators}, non-uniform
// weights that differ per period for the same timestep.
const fx = buildMultiPeriodWindowFixture()

// Every column is a link touching this carrier at two ports: bus0 (coeff -1,
// consumption) and bus1 (coeff = efficiency, production). Deterministic
// per-column efficiency so no port cancels another out.
const PORTS: Map<string, LinkPort[]> = new Map(
  COLUMNS.map((c, i) => [c, [{ coeff: -1 }, { coeff: 0.9 + i * 0.01 }]] as const),
)

it('linkFlowTotals: a windowed link payload matches the same rows of the whole horizon', () => {
  const windowed = linkFlowTotals(
    fx.windowed, PORTS, { from: 0, to: TIMESTEPS_PER_PERIOD - 1 }, fx.ctxWindow,
  )
  const wholeSlice = linkFlowTotals(fx.whole, PORTS, WINDOW, fx.ctxWhole)
  // Non-degenerate: both directions carry real energy.
  expect(wholeSlice.linkGen).toBeGreaterThan(0)
  expect(wholeSlice.linkOutflow).toBeGreaterThan(0)
  expect(windowed.linkGen).toBeCloseTo(wholeSlice.linkGen, 6)
  expect(windowed.linkOutflow).toBeCloseTo(wholeSlice.linkOutflow, 6)
})

it('linkFlowTotals: whole-horizon totals are unchanged (positional == keyed here)', () => {
  const all = linkFlowTotals(
    fx.whole, PORTS, { from: 0, to: fx.whole.data.length - 1 }, fx.ctxWhole,
  )
  // Independent recomputation: on a WHOLE-horizon payload the row index IS the
  // absolute snapshot index, so the positional read is correct and the keyed
  // read must agree with it exactly.
  let gen = 0, out = 0
  for (let row = 0; row < fx.whole.data.length; row++) {
    const sw = fx.wholeWeights[row]
    const pw = fx.periodWeights.find(p => p.period === fx.whole.periods![row])
    const w = (sw.generators ?? 1) * (pw?.years ?? 1)
    for (let i = 0; i < COLUMNS.length; i++) {
      const p0 = fx.whole.data[row][i]
      for (const port of PORTS.get(COLUMNS[i])!) {
        const contrib = port.coeff * p0
        if (contrib > 0) gen += contrib * w
        else if (contrib < 0) out += -contrib * w
      }
    }
  }
  expect(all.linkGen).toBeCloseTo(gen, 4)
  expect(all.linkOutflow).toBeCloseTo(out, 4)
})

// A1.7: a shed series whose VOLL is unknown has an unknown cost ('—'), not €0.
it('shows the lost-load cost as — when the VOLL is unknown', async () => {
  vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'], columns: ['Bus 0'], data: [[42]],
    total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
  })
  renderPage()
  const label = await screen.findByText('Lost-load cost')
  expect(getKpiValueWithin(label.parentElement as HTMLElement, '—')).toBeTruthy()
})

// UX review: Dispatch explains "—" once for the whole page, however many
// sections (carrier KPI panel, lost-load chart header) show one.
it('shows one — note for the page when a carrier panel and the lost-load header both show —', async () => {
  vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'], columns: ['Bus 0'], data: [[42]],
    total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
    bus_carriers: { 'Bus 0': 'AC' },
  })
  const flow = { total: 0, by_period: {} }
  vi.mocked(resultsApi.getEconomicsByCarrier).mockReset().mockResolvedValue({
    by_carrier: { gas: {
      revenue_meur: flow, opex_meur: flow, capex_meur: flow,
      dispatch_gwh: flow, lcoe_eur_per_mwh: flow,
    } },
  })
  // A second bus carrier, so Dispatch draws one KPI panel per carrier.
  const [bus] = await networkApi.getBuses()
  vi.mocked(networkApi.getBuses).mockReset().mockResolvedValue([
    bus, { ...bus, name: 'H2 Bus', carrier: 'H2' },
  ])
  vi.mocked(networkApi.getLoads).mockReset().mockResolvedValue([
    { name: 'Demand', bus: 'Bus 0', carrier: 'AC', p_set: 10, q_set: 0, sign: -1 } as never,
    { name: 'H2 demand', bus: 'H2 Bus', carrier: 'H2', p_set: 5, q_set: 0, sign: -1 } as never,
  ])
  vi.mocked(resultsApi.getLoadResults).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'], columns: ['Demand'], data: [[50]],
  })
  renderPage()
  // The carrier panel's lost-load cost is "—" …
  await waitFor(() => expect(
    screen.getAllByText('Lost-load cost').some(l =>
      l.parentElement?.querySelector('[aria-label="Not recorded by this solve"]')),
  ).toBe(true))
  // … and so is the lost-load chart header's cost once it is open (its MWh
  // is summed from the series, so known).
  fireEvent.click((await screen.findAllByTitle(/Toggle a sibling chart of unmet load/))[0])
  await waitFor(() => expect(screen.getByText(/MW unmet per snapshot/)
    .querySelectorAll('[aria-label="Not recorded by this solve"]').length).toBe(1))
  expect(screen.getAllByTestId('not-recorded-note').length).toBe(1)
  expect(screen.queryByText(/\(—: not recorded by this solve\)/)).toBeNull()
})

it('does not redraw the group charts when the page re-renders with the same data', async () => {
  // The app re-renders Results every few seconds while it polls. A full year
  // is 8760 points per chart, so a redraw per poll blocks the tab (ui-modern 06).
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const page = () => (
    <QueryClientProvider client={client}><Dispatch /></QueryClientProvider>
  )
  const { rerender } = render(page())
  await waitFor(() => expect(chartDraws.count).toBeGreaterThan(0))
  await new Promise(r => setTimeout(r, 50))
  const drawn = chartDraws.count
  rerender(page())
  rerender(page())
  expect(chartDraws.count).toBe(drawn)
})

it('reads every part as one bound view at the chosen source and marks its root with it (A5.2)', async () => {
  const { displayedResultsApi } = await import('../../api/displayedResults')
  useUIStore.setState({ resultSource: 'ac_pf' })
  try {
    const { container } = renderPage()
    await waitFor(() => expect(container.querySelector('[data-result-tab="dispatch"]')).toBeTruthy())
    const root = container.querySelector('[data-result-tab="dispatch"]')!
    const binding = JSON.parse(root.getAttribute('data-result-binding')!)
    expect(binding.view).toBe('dispatch')
    expect(binding.source).toBe('ac_pf')
    expect(vi.mocked(displayedResultsApi.dispatch).mock.calls.at(-1)?.[0]).toBe('ac_pf')
    // The bound generators part still renders: the same 424.24 the old route gave.
    expect(vi.mocked(resultsApi.getGeneratorResults)).toHaveBeenCalledWith('ac_pf', undefined)
  } finally {
    useUIStore.setState({ resultSource: 'lopf' })
  }
})

it('a failed read says the dispatch could not be read, never "has not run yet" (UX 31)', async () => {
  vi.mocked(resultsApi.getGeneratorResults).mockRejectedValue(new Error('500'))
  renderPage()
  expect(await screen.findByTestId('dispatch-error')).toBeTruthy()
  expect(screen.getByText(/The dispatch could not be read/)).toBeTruthy()
  expect(screen.queryByText(/has not run yet/)).toBeNull()
})

it('keeps the not-solved branch: no series is "not run", not "could not be read" (UX 31)', async () => {
  vi.mocked(resultsApi.getGeneratorResults).mockResolvedValue(null)
  renderPage()
  expect(await screen.findByText(/has not run yet/)).toBeTruthy()
  expect(screen.queryByTestId('dispatch-error')).toBeNull()
})

// The bound view read through the real client, its interceptor and an adapter
// that answers with `status` and `detail`, so the toast is the interceptor's own.
async function failRealRead(status: number, detail: unknown) {
  const { displayedResultsApi } = await import('../../api/displayedResults')
  const actual = await vi.importActual<typeof import('../../api/displayedResults')>('../../api/displayedResults')
  const { client } = await import('../../api/client')
  const adapter: import('axios').AxiosAdapter = async (config) => Promise.reject(Object.assign(
    new Error(`Request failed with status code ${status}`),
    { config, response: { status, data: { detail }, headers: {}, config } }))
  vi.mocked(displayedResultsApi.dispatch).mockImplementation((source, range) => {
    const was = client.defaults.adapter
    client.defaults.adapter = adapter
    try { return actual.displayedResultsApi.dispatch(source, range) } finally { client.defaults.adapter = was }
  })
}

const AC_PF_NOT_RUN = 'The AC power flow has not run yet. Run it, or show the LP dispatch.'

it('no AC power flow on record is "not run yet" with the LP switch, never a toast or "could not be read" (UX 31)', async () => {
  const toast = (await import('react-hot-toast')).default
  vi.mocked(toast.error).mockClear()
  await failRealRead(422, { error_kind: 'source_not_available', message: AC_PF_NOT_RUN })
  useUIStore.setState({ resultSource: 'ac_pf' })
  try {
    renderPage()
    expect(await screen.findByText(AC_PF_NOT_RUN)).toBeTruthy()
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(screen.queryByText(/could not be read/)).toBeNull()
    expect(screen.queryByTestId('dispatch-error')).toBeNull()
    expect(vi.mocked(toast.error)).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Show the LP dispatch' }))
    expect(useUIStore.getState().resultSource).toBe('lopf')
  } finally {
    useUIStore.setState({ resultSource: 'lopf' })
    vi.mocked((await import('../../api/displayedResults')).displayedResultsApi.dispatch).mockReset()
  }
})

it('a 500 still toasts and shows the unavailable state (UX 31)', async () => {
  const toast = (await import('react-hot-toast')).default
  vi.mocked(toast.error).mockClear()
  await failRealRead(500, 'Internal Server Error')
  try {
    renderPage()
    expect(await screen.findByTestId('dispatch-error')).toBeTruthy()
    expect(screen.getByText(/The dispatch could not be read/)).toBeTruthy()
    expect(screen.getByText('Read failed')).toBeTruthy()
    expect(screen.queryByText('Not available for this run')).toBeNull()
    expect(vi.mocked(toast.error)).toHaveBeenCalledWith('Internal Server Error', expect.anything())
    expect(screen.queryByText(AC_PF_NOT_RUN)).toBeNull()
  } finally {
    vi.mocked((await import('../../api/displayedResults')).displayedResultsApi.dispatch).mockReset()
  }
})

it('the electrolyser heatmap shows links that make hydrogen, not a fuel cell that draws it', async () => {
  const link = (name: string, bus0: string, bus1: string) => ({ name, bus0, bus1, carrier: 'H2' })
  vi.mocked(networkApi.getBuses).mockResolvedValue([{ name: 'el', carrier: 'AC' }, { name: 'h2', carrier: 'H2' }] as never)
  vi.mocked(resultsApi.getLinkResults).mockResolvedValue({
    index: ['2030-01-01T00:00:00', '2030-01-01T01:00:00'], columns: ['ely', 'cell'], data: [[5, 3], [4, 2]], periods: [2030, 2030] } as never)
  vi.mocked(networkApi.getLinks).mockResolvedValue([link('ely', 'el', 'h2'), link('cell', 'h2', 'el')] as never)
  renderPage(2030)
  await screen.findByText(/Electrolyzer heatmap/)
  cleanup()
  vi.mocked(networkApi.getLinks).mockResolvedValue([link('cell', 'h2', 'el')] as never)
  renderPage(2030)
  await vi.waitFor(() => expect(networkApi.getLinks).toHaveBeenCalledTimes(2))
  await new Promise(r => setTimeout(r, 300))
  expect(screen.queryByText(/Electrolyzer heatmap/)).toBeNull()
})
