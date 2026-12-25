import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ChartSpec } from '../../api/reports'
import { resetReportCharts } from './reportCharts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import AggregatedOverview, { isPartialPayload } from './AggregatedOverview'
import type { WeightCtx, SnapshotWeightRow } from './shared'
import { getKpiValueWithin } from '../../test/kpi'

// A fixed-size chart, so recharts draws its axes in jsdom (its
// ResponsiveContainer measures 0 × 0 there and renders nothing).
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>()
  const { cloneElement } = await import('react')
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width?: number; height?: number }> }) =>
      cloneElement(children, { width: 600, height: 220 }),
  }
})

// The tab reads its six whole-horizon parts as one bound view (A5.2 S3b-2);
// it carries what the mocked routes return, called with no window, and answers
// null with none of generators, loads and cost breakdown, as the view does.
vi.mock('../../api/displayedResults', async () => {
  const { resultsApi } = await import('../../api/simulation')
  const overview = vi.fn(async () => {
    const [generators, storage_dispatch, loads, curtailment, lost_load, cost_breakdown] = await Promise.all([
      resultsApi.getGeneratorResults(), resultsApi.getStorageDispatchResults(), resultsApi.getLoadResults(),
      resultsApi.getCurtailment(), resultsApi.getLostLoad(), resultsApi.getCostBreakdown(),
    ])
    if (generators == null && loads == null && cost_breakdown == null) return null
    return {
      status: 'ok',
      data: { generators, storage_dispatch, loads, curtailment, lost_load, cost_breakdown },
      binding: { version: 1, project_id: 'p', scope: 'current', view: 'overview', data_sha256: 'a'.repeat(64) },
    }
  })
  return { displayedResultsApi: { overview } }
})

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getGeneratorResults: vi.fn(),
      getStorageDispatchResults: vi.fn(),
      getLoadResults: vi.fn(),
      getCurtailment: vi.fn(),
      getLostLoad: vi.fn(),
      getCostBreakdown: vi.fn(),
    },
  }
})

vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getGenerators: vi.fn(),
      getStorageUnits: vi.fn(),
      getLoads: vi.fn(),
    },
  }
})

vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../../utils/chartPng', () => ({
  svgToPngBlob: vi.fn().mockResolvedValue(new Blob(['png'], { type: 'image/png' })),
}))
const reportApi = vi.hoisted(() => ({ listReportCharts: vi.fn(), addReportChart: vi.fn(), removeReportChart: vi.fn() }))
vi.mock('../../api/reports', async () => ({
  ...(await vi.importActual<typeof import('../../api/reports')>('../../api/reports')),
  ...reportApi,
}))

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(resultsApi.getGeneratorResults).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'],
    columns: ['ThermalGen'],
    data: [[424.24]],
  })
  vi.mocked(resultsApi.getStorageDispatchResults).mockReset().mockResolvedValue({
    index: [], columns: [], data: [],
  })
  vi.mocked(resultsApi.getLoadResults).mockReset().mockResolvedValue({
    index: [], columns: [], data: [],
  })
  vi.mocked(resultsApi.getCurtailment).mockReset().mockResolvedValue({
    index: [], columns: [], data: [],
  })
  // Full getLostLoad shape (api/simulation.ts:357-367): `total_mwh` /
  // `total_cost_eur` / `voll_eur_per_mwh` are required alongside the
  // index/columns/data TS payload, not optional. With `data: []`,
  // AggregatedOverview.tsx's `lostLoadTotals` (:128-134) takes the
  // `ts.data.length === 0` branch and reads `total_mwh`/`total_cost_eur`
  // straight off this object (defaulting to 0 via `?? 0` either way, so 0
  // here is a no-op versus the previous under-typed fixture, not a value
  // change); `voll_eur_per_mwh` only feeds `economicsBars`' VOLL-per-period
  // calc, which this test never asserts on.
  vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
    index: [], columns: [], data: [],
    total_mwh: 0, total_cost_eur: 0, voll_eur_per_mwh: 0,
  })
  // Full CostBreakdown shape (api/simulation.ts:62-110). AggregatedOverview.tsx's
  // OPEX section reads `cost.by_component.filter(...)` directly in the JSX
  // render path (AggregatedOverview.tsx:527, no optional chaining, not
  // behind a click handler). A `{ total: 0 }` stub leaves `by_component`
  // `undefined`, and `undefined.filter(...)` throws `TypeError` during
  // render, failing this test before the assertion ever runs. Every field is
  // populated so the render path that reads them doesn't crash.
  vi.mocked(resultsApi.getCostBreakdown).mockReset().mockResolvedValue({
    capex: 0, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
    opex: 0, total: 0, curtailment_cost: 0,
    storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
    by_component: [], by_carrier: [], by_period: [],
  })
  // Full Generator shape (api/types.ts:33-55) — 29 fields, not just the 4
  // this test cares about. AggregatedOverview.tsx and shared.tsx read only
  // `name`, `carrier` (both preserved from the original fixture) and
  // `curtailment_cost` (via an `as unknown as` cast, AggregatedOverview.tsx:150,378)
  // off a Generator row; every other field below is an inert PyPSA-default /
  // "no constraint" value that nothing in the render path consumes, so
  // filling them in to satisfy the interface cannot change any value this
  // test's assertion depends on. `curtailment_cost: 0` also matches the
  // previous fixture's behaviour exactly: the field was `undefined` before,
  // and `curtailmentCost`'s guard (`c && Number.isFinite(c) && c > 0`,
  // AggregatedOverview.tsx:151/379) was already short-circuiting it to
  // unused regardless.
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
  vi.mocked(networkApi.getLoads).mockReset().mockResolvedValue([])
})

function renderOverview() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  // weightCtx is normally assembled by the AggregatedResultsBody wrapper in
  // Results.tsx (:483-500), which is not exported and cannot be imported —
  // this fixture matches the exact shape that wrapper builds, with a single
  // snapshot at weight 1 so the KPI's weighted sum equals the raw mocked
  // dispatch value.
  // `name` is not a `SnapshotWeightRow` field. `_snapshotWeightRow`
  // (shared.tsx:181-195) treats a row with neither `snapshot` nor `timestep`
  // set as a positional match, so `name` is inert regardless — it's kept
  // here only because a real weightings row would carry the snapshot's ISO
  // under some key. Typed via intersection (the sanctioned form used at
  // CapacityExpansion.test.tsx:84 for `lineWithOptimalSize`) so the extra
  // field narrows this local fixture rather than widening `SnapshotWeightRow`
  // or being silenced with a forbidden `as never`.
  const snapshotWeightRow: SnapshotWeightRow & { name: string } = {
    name: '2026-01-01T00:00:00', objective: 1, generators: 1, stores: 1,
  }
  const weightCtx: WeightCtx = {
    snapshots: ['2026-01-01T00:00:00'],
    snapshotPeriods: undefined,
    snapshotWeights: [snapshotWeightRow],
    periodWeights: undefined,
  }
  return render(
    <QueryClientProvider client={client}>
      <AggregatedOverview weightCtx={weightCtx} />
    </QueryClientProvider>,
  )
}

it('renders a distinctive thermal generation value sourced from the mocked results API', async () => {
  renderOverview()
  // Traced against AggregatedOverview.tsx directly (not left to the
  // executor): `kpis.thermal` (:100-101) is
  // `weightedSum(gensTS, groupCols.thermal, weightCtx, fullRange, 'generators')`.
  // `groupCols.thermal` contains 'ThermalGen' because `generatorGroup('gas')`
  // (shared.tsx:24-26, backed by utils/carriers.ts `isRenewableCarrier`)
  // classifies carrier "gas" as Thermal, not Renewables. `fullRange` is the
  // single mocked row (AggregatedOverview.tsx:73-76, `{from: 0, to: 0}` for
  // a 1-row TS). The fixture's lone
  // `snapshotWeights` row has no `snapshot`/`timestep` key, so
  // `_snapshotWeightRow` (shared.tsx:181-195) takes its positional-match
  // branch and returns it; `generators: 1` makes the weight multiplier
  // exactly 1, and no `snapshotPeriods` entry exists to add a period-years
  // factor. So `kpis.thermal === 424.24` unweighted, and
  // `fmtEnergy(424.24, 2)` (shared.tsx:481-488) renders "424.24 MWh"
  // verbatim (424.24 is >= 1 and < 1000, so no unit rescale).
  //
  // `kpis.totalGen` (thermal + renewable, and renewable is 0 here since
  // there is no renewable generator in the fixture) evaluates to the SAME
  // 424.24 and the "Total generation" KPI card renders an IDENTICAL
  // "424.24 MWh" string. A document-wide text search on that substring
  // therefore matches two elements and `findByText` throws. Scope the
  // query to the "Thermal" KPI card specifically — each KPI is a `label`
  // div followed by a sibling `value` div inside one wrapping card div
  // (shared.tsx `KPI`, :653-692) — rather than searching the whole document.
  const thermalLabel = await screen.findByText('Thermal')
  const card = thermalLabel.parentElement as HTMLElement
  // KPI tiles round to the R1 standard (3 s.f.), so the tile shows 424 MWh.
  expect(getKpiValueWithin(card, '424 MWh')).toBeTruthy()
})

// isPartialPayload is the tripwire for the one mistake this whole plan exists
// to prevent: AggregatedOverview computes whole-horizon totals over
// `fullRange`, at 13 sites. If a future edit ever converts one of its
// getters to a ranged call, the backend starts returning a `range` key, and
// without this guard the tab would silently report a WINDOW total under a
// whole-horizon label — numbers that look right and are wrong. Today it's
// unreachable (this tab's getters take no range argument, so `range` is
// never present), which is exactly why it needs a direct unit test rather
// than relying on a live payload to exercise it.
describe('isPartialPayload', () => {
  it('is false for an unranged payload — the normal case', () => {
    expect(isPartialPayload([{ index: [], columns: [], data: [] }])).toBe(false)
  })

  it('is false for a payload that is ranged but complete', () => {
    const ts = {
      index: [], columns: [], data: [],
      range: { from: 0, to: 47, total: 48, complete: true, capped: false },
    }
    expect(isPartialPayload([ts])).toBe(false)
  })

  it('is TRUE for a windowed payload', () => {
    // The regression this guards: converting AggregatedOverview's getters to
    // ranged calls would otherwise turn its horizon KPIs into window totals
    // under horizon labels, silently.
    const ts = {
      index: [], columns: [], data: [],
      range: { from: 0, to: 719, total: 26280, complete: false, capped: false },
    }
    expect(isPartialPayload([ts])).toBe(true)
  })

  it('is TRUE if ANY payload is windowed', () => {
    const whole = { index: [], columns: [], data: [] }
    const part = {
      index: [], columns: [], data: [],
      range: { from: 0, to: 0, total: 100, complete: false, capped: false },
    }
    expect(isPartialPayload([whole, null, part, undefined])).toBe(true)
  })

  it('ignores null and undefined payloads', () => {
    expect(isPartialPayload([null, undefined])).toBe(false)
  })
})

// FIX 2 (results-tabs-window final review, Important): the tripwire at
// AggregatedOverview.tsx (the `partial` const) originally checked only
// [gensTS, loadTS, storPowerTS]. curtailTS and lostLoad also feed `fullRange`
// sums (curtailment energy/cost KPIs + per-period bars; lost-load KPIs +
// per-period VOLL bars) and are exactly the two getters
// (`getCurtailment`/`getLostLoad`) this plan widened to accept an optional
// range — the pair most likely to be converted to a ranged call next. These
// two tests render the full component (not just isPartialPayload in
// isolation) so they exercise the actual array passed at the call site —
// they'd have caught the omission directly.
describe('AggregatedOverview partial-payload guard covers curtailTS and lostLoad', () => {
  it('trips when curtailTS is windowed', async () => {
    vi.mocked(resultsApi.getCurtailment).mockReset().mockResolvedValue({
      index: [], columns: [], data: [],
      range: { from: 0, to: 719, total: 26280, complete: false, capped: false },
    })
    renderOverview()
    expect(await screen.findByText(/reports whole-horizon totals/)).toBeTruthy()
  })

  it('trips when lostLoad is windowed', async () => {
    vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
      index: [], columns: [], data: [],
      total_mwh: 0, total_cost_eur: 0, voll_eur_per_mwh: 0,
      range: { from: 0, to: 719, total: 26280, complete: false, capped: false },
    })
    renderOverview()
    expect(await screen.findByText(/reports whole-horizon totals/)).toBeTruthy()
  })
})

// A1.7: a null lost-load total or VOLL is unknown — '—', never 0.
describe('AggregatedOverview lost-load KPIs with unknown totals', () => {
  const kpi = async (label: string) =>
    ((await screen.findByText(label)).parentElement as HTMLElement)

  it('shows — for the cost of a shed series whose VOLL is unknown', async () => {
    vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
      index: ['2026-01-01T00:00:00'], columns: ['Bus 0'], data: [[42]],
      total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
    })
    renderOverview()
    expect(getKpiValueWithin(await kpi('Lost load'), '42.0 MWh')).toBeTruthy()
    expect(getKpiValueWithin(await kpi('Lost-load cost'), '—')).toBeTruthy()
  })

  it('shows — for null totals on an empty series', async () => {
    vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
      index: [], columns: [], data: [],
      total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
    })
    renderOverview()
    expect(getKpiValueWithin(await kpi('Lost load'), '—')).toBeTruthy()
    expect(getKpiValueWithin(await kpi('Lost-load cost'), '—')).toBeTruthy()
  })
})

// UX review: "—" is explained once on the page, and labelled where it shows.
describe('AggregatedOverview explains a value this solve did not record', () => {
  it('labels each — and shows the note once', async () => {
    vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
      index: [], columns: [], data: [],
      total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: null,
    })
    renderOverview()
    expect((await screen.findAllByTestId('not-recorded-note')).length).toBe(1)
    expect(screen.getByTestId('not-recorded-note').textContent).toBe('—: not recorded by this solve')
    expect(screen.getAllByLabelText('Not recorded by this solve').length).toBe(2)
  })

  it('shows no note when every lost-load figure is recorded', async () => {
    renderOverview()
    await screen.findByText('Lost-load cost')
    expect(screen.queryByTestId('not-recorded-note')).toBeNull()
  })
})

// UX review: a chart whose VOLL bars are left out says so, never silently.
describe('AggregatedOverview economics chart with an unknown VOLL', () => {
  function mockCostAndShed(voll: number | null) {
    vi.mocked(resultsApi.getCostBreakdown).mockReset().mockResolvedValue({
      capex: 1000, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
      opex: 500, total: 1500, curtailment_cost: 0,
      storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
      by_component: [], by_carrier: [], by_period: [],
    })
    vi.mocked(resultsApi.getLostLoad).mockReset().mockResolvedValue({
      index: ['2026-01-01T00:00:00'], columns: ['Bus 0'], data: [[42]],
      total_mwh: null, total_cost_eur: null, voll_eur_per_mwh: voll,
    })
  }

  it('keeps its axes and says the VOLL bars were left out', async () => {
    mockCostAndShed(null)
    const { container } = renderOverview()
    expect(await screen.findByText('VOLL bars left out: VOLL not recorded by this solve.')).toBeTruthy()
    expect(container.querySelector('.recharts-xAxis')).not.toBeNull()
    expect(container.querySelector('.recharts-yAxis')).not.toBeNull()
    // Neither the subtitle nor the legend offers a VOLL series to look for.
    expect(screen.getByText('CAPEX · OPEX')).toBeTruthy()
    expect(container.querySelector('.recharts-legend-wrapper')?.textContent).not.toMatch(/VOLL/)
  })

  it('says nothing about VOLL when it is recorded', async () => {
    mockCostAndShed(4000)
    const { container } = renderOverview()
    await screen.findByText('Economics · system cost per period')
    expect(screen.queryByTestId('economics-voll-not-recorded')).toBeNull()
    expect(screen.getByText('CAPEX · OPEX · VOLL')).toBeTruthy()
    expect(container.querySelector('.recharts-legend-wrapper')?.textContent).toMatch(/VOLL/)
  })
})

// UX review: every "—" on the Overview means "not recorded"; a penalty no
// renewable opted into is "not modelled", with its reason.
describe('AggregatedOverview curtailment penalty tile', () => {
  const tile = async () =>
    (await screen.findByText('Curtailment penalty')).closest('[data-state]') as HTMLElement

  async function withCurtailmentCost(data: number[][]) {
    const [gen] = await networkApi.getGenerators()
    vi.mocked(networkApi.getGenerators).mockReset().mockResolvedValue([
      { ...gen, name: 'PV', carrier: 'solar', curtailment_cost: 50 },
    ])
    vi.mocked(resultsApi.getCurtailment).mockReset().mockResolvedValue({
      index: data.map((_, i) => `2026-01-01T0${i}:00:00`), columns: ['PV'], data,
    })
  }

  it('reads not modelled, with its reason, when no renewable has a curtailment cost', async () => {
    renderOverview()
    const t = await tile()
    expect(t.dataset.state).toBe('not_modelled')
    expect(t.textContent).toContain('No renewable has a curtailment cost set.')
    expect(t.textContent).not.toContain('—')
    expect(screen.queryByTestId('not-recorded-note')).toBeNull()
  })

  it('reads a real zero when the opted-in renewables curtailed nothing', async () => {
    await withCurtailmentCost([[0], [0]])
    renderOverview()
    expect((await tile()).dataset.state).toBe('zero')
    expect(screen.queryByTestId('not-recorded-note')).toBeNull()
  })

  it('reads — with the page note when the curtailment series was not recorded', async () => {
    await withCurtailmentCost([])
    renderOverview()
    const t = await tile()
    expect(t.dataset.state).toBe('ready')
    expect(within(t).getByLabelText('Not recorded by this solve')).toBeTruthy()
    expect((await screen.findAllByTestId('not-recorded-note')).length).toBe(1)
  })
})

// ── "Add to report" on the five per-period charts ───────────────────────────
describe('AggregatedOverview charts · report', () => {
  const idx = ['2026-01-01T00:00:00', '2026-01-01T01:00:00']
  beforeEach(() => {
    resetReportCharts()
    reportApi.listReportCharts.mockReset().mockResolvedValue({ charts: [], limit: 12 })
    reportApi.addReportChart.mockReset().mockImplementation(async (_p: string, spec: ChartSpec) => ({
      id: 'chart-0123456789abcdef', created_at: 't', earlier_solve: false, ...spec,
    }))
    useUIStore.setState({ currentProject: 'demo' })
    vi.mocked(resultsApi.getGeneratorResults).mockResolvedValue({
      index: idx, columns: ['ThermalGen', 'WindGen'], data: [[10, 5], [20, 15]],
    })
    vi.mocked(networkApi.getGenerators).mockResolvedValue([
      { name: 'ThermalGen', carrier: 'gas' }, { name: 'WindGen', carrier: 'wind' },
    ] as never)
    vi.mocked(resultsApi.getCurtailment).mockResolvedValue({ index: idx, columns: ['WindGen'], data: [[1], [2]] })
    vi.mocked(networkApi.getStorageUnits).mockResolvedValue([{ name: 'Bat', carrier: 'battery' }] as never)
    vi.mocked(resultsApi.getStorageDispatchResults).mockResolvedValue({ index: idx, columns: ['Bat'], data: [[3], [-2]] })
    vi.mocked(networkApi.getLoads).mockResolvedValue([{ name: 'L', carrier: 'AC' }] as never)
    vi.mocked(resultsApi.getLoadResults).mockResolvedValue({ index: idx, columns: ['L'], data: [[25], [35]] })
    vi.mocked(resultsApi.getCostBreakdown).mockResolvedValue({
      capex: 1000, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
      opex: 500, total: 1500, curtailment_cost: 0,
      storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
      by_component: [], by_carrier: [], by_period: [],
    })
    vi.mocked(resultsApi.getLostLoad).mockResolvedValue({
      index: [], columns: [], data: [], total_mwh: 0, total_cost_eur: 0, voll_eur_per_mwh: 100,
    })
  })

  /** Press "Add to report" in the frame headed `title` and return the saved spec. */
  async function save(title: string, before?: (frame: HTMLElement) => Promise<void>) {
    renderOverview()
    const frame = (await screen.findByRole('heading', { name: title })).closest('[data-chart-frame]') as HTMLElement
    await before?.(frame)
    await userEvent.click(await within(frame).findByRole('button', { name: 'Add to report' }))
    await waitFor(() => expect(reportApi.addReportChart).toHaveBeenCalled())
    const spec = reportApi.addReportChart.mock.calls.at(-1)![1] as ChartSpec
    cleanup()
    reportApi.addReportChart.mockClear()
    return spec
  }

  it.each([
    ['Economics · system cost per period', 'economics'],
    ['Generation · energy mix per period', 'generation_abs'],
    ['Storage · energy charged & discharged per period', 'storage'],
    ['Renewables · curtailment per period', 'curtailment'],
    ['Load · energy demand per period by carrier', 'load_by_carrier'],
  ])('%s saves with its figure id and a table', async (title, figure) => {
    const spec = await save(title)
    expect(spec.view).toBe('aggregated-overview')
    expect(spec.figure).toBe(figure)
    expect(spec.columns!.length).toBeGreaterThan(1)
    expect(spec.columns![0]).toBe('period')
    expect(spec.rows!.length).toBeGreaterThan(0)
  })

  it('absolute and percent generation are two figures', async () => {
    const title = 'Generation · energy mix per period'
    const abs = await save(title)
    const pct = await save(title, async f => { await userEvent.click(within(f).getByRole('button', { name: '% of total' })) })
    expect(pct.figure).toBe('generation_pct')
    expect(pct.unit).toBe('%')
    expect(abs.figure).not.toBe(pct.figure)
  })
})

describe('AggregatedOverview bound view (A5.2 S3b-2)', () => {
  it('reads the six parts as one bound view with no window and marks its root with it', async () => {
    const { container } = renderOverview()
    await waitFor(() => expect(container.querySelector('[data-result-tab="overview"]')).toBeTruthy())
    const root = container.querySelector('[data-result-tab="overview"]')!
    expect(JSON.parse(root.getAttribute('data-result-binding')!).view).toBe('overview')
    expect(vi.mocked(resultsApi.getGeneratorResults)).toHaveBeenCalledWith()
    expect(vi.mocked(resultsApi.getCurtailment)).toHaveBeenCalledWith()
  })

  it('a failed read says the overview could not be read, never "has not run yet" (UX 31)', async () => {
    vi.mocked(resultsApi.getCostBreakdown).mockRejectedValue(new Error('500'))
    renderOverview()
    expect(await screen.findByTestId('overview-error')).toBeTruthy()
    expect(screen.getByText(/The aggregated overview could not be read/)).toBeTruthy()
    expect(screen.queryByText(/has not run yet/)).toBeNull()
  })

  it('keeps the not-solved branch when nothing is solved, not "could not be read"', async () => {
    vi.mocked(resultsApi.getGeneratorResults).mockResolvedValue(null)
    vi.mocked(resultsApi.getLoadResults).mockResolvedValue(null)
    vi.mocked(resultsApi.getCostBreakdown).mockResolvedValue(null)
    renderOverview()
    expect(await screen.findByText(/has not run yet/)).toBeTruthy()
    expect(screen.queryByTestId('overview-error')).toBeNull()
  })
})

// E1-07: a sampled year's monthly demand charge is scaled to twelve months.
// The assumption stands under the cost figures it is part of.
describe('the demand-charge note', () => {
  const NOTE = 'The monthly demand charge for the full year is estimated from the months covered: January counts 12 times.'
  const withCommercial = (commercial: { demand_charge_note?: string } | null) =>
    vi.mocked(resultsApi.getCostBreakdown).mockResolvedValue({
      capex: 0, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
      opex: 5, total: 5, curtailment_cost: 0,
      storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
      commercial, by_component: [], by_carrier: [], by_period: [],
    })

  it('stands with the operating cost when the solve scaled the charge', async () => {
    withCommercial({ demand_charge_note: NOTE })
    renderOverview()
    expect((await screen.findByTestId('demand-charge-note')).textContent).toBe(NOTE)
  })

  it('is absent when nothing was scaled', async () => {
    withCommercial(null)
    renderOverview()
    await screen.findByText('Operational expenditure (OPEX)')
    expect(screen.queryByTestId('demand-charge-note')).toBeNull()
  })
})
