import { resultsEvidenceApi } from '../../api/resultsEvidence'
import { downloadCSV } from './shared'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, fireEvent, cleanup, waitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ChartSpec } from '../../api/reports'
import { resetReportCharts } from './reportCharts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import LoadFlow from './LoadFlow'
import { displayedResultsApi } from '../../api/displayedResults'
import { nk } from '../../utils/queryKeys'
import { findKpiValue } from '../../test/kpi'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getAcPfStatus: vi.fn(), getLineResults: vi.fn(), getTransformerResults: vi.fn(),
      getPrices: vi.fn(), getEmissions: vi.fn(), getCarrierKpis: vi.fn(),
      getLineDuals: vi.fn(), getUnitCommitment: vi.fn(), getLosses: vi.fn(),
      getVoltages: vi.fn(), getLineReactive: vi.fn(), getTransformerReactive: vi.fn(),
      getPriceDrivers: vi.fn(), getEhTemplate: vi.fn(),
    },
  }
})

vi.mock('./shared', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./shared')>()
  return { ...actual, downloadCSV: vi.fn(actual.downloadCSV) }
})
vi.mock('../../api/resultsEvidence', () => ({ resultsEvidenceApi: { loadflow: vi.fn() } }))

// The CO₂ section reads the Emissions tab's bound view (A5.2 S3b); it carries
// what the mocked route returns.
vi.mock('../../api/displayedResults', async () => {
  const { resultsApi } = await import('../../api/simulation')
  return {
    displayedResultsApi: {
      emissions: vi.fn(() => resultsApi.getEmissions().then(data => data && { status: 'ok', data, binding: { version: 1, project_id: 'p', scope: 'current', view: 'emissions', data_sha256: 'a'.repeat(64) } })),
    },
  }
})
vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getSnapshots: vi.fn(), getLines: vi.fn(), getTransformers: vi.fn(), getBuses: vi.fn(),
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
  useUIStore.setState({ currentProject: 'Demo', resultSource: 'lopf' })
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({ status: 'ok', binding: { version: 1, project_id: 'project-1', project_name: 'Demo', scope: 'current', source: 'lopf', window_from: 0, window_to: 0, input_sha256: 'b'.repeat(64), data_sha256: 'a'.repeat(64) }, rows: [{ name: 'Line 1', class: 'Line', basis: 'active_power_proxy', util_pct: 42.424, rating_pct: 42.424, mean_util_pct: 42.424, peak_flow: 424.24, mean_flow: 424.24, peak_at: '2026-01-01', h_at_limit: 0, h_over_limit: 0, rating: { value: 1000, basis: 'configured' }, s_max_pu: { min: 1, max: 1 } }] })
  const emptyTs = { index: [], columns: [], data: [] }
  vi.mocked(resultsApi.getEhTemplate).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getAcPfStatus).mockReset().mockResolvedValue({ available: false })
  // Single line, single snapshot: max(|p0|) over one point equals that
  // point regardless of the exact peak-flow aggregation implementation.
  vi.mocked(resultsApi.getLineResults).mockReset().mockResolvedValue({
    index: ['2026-01-01T00:00:00'], columns: ['Line 1'], data: [[424.24]],
  })
  vi.mocked(resultsApi.getTransformerResults).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getPrices).mockReset().mockResolvedValue(emptyTs)
  // Full getEmissions shape (api/simulation.ts:260-306) — `client.get<{...}>`
  // carries an explicit generic, so the mock is checked against the whole
  // interface, not just `total_tCO2`/`by_carrier`. Every field below beyond
  // those two is an inert default: `emissions` is only read inside the
  // `SHOW_RETIRED_SECTIONS && emissions && (...)` block (LoadFlow.tsx:610),
  // and `SHOW_RETIRED_SECTIONS` is the literal `false as boolean` (:35), so
  // that whole branch is dead at runtime — nothing under it, including
  // `by_generator`/`cap`/`caps`/`is_multi_period`/`by_period`, ever reaches
  // the DOM regardless of value.
  vi.mocked(resultsApi.getEmissions).mockReset().mockResolvedValue({
    total_tCO2: 0, by_carrier: [], by_generator: [],
    cap: { active: false }, caps: [], is_multi_period: false, by_period: [],
  })
  // Real shape is `{ rows: Array<...> } | null` (api/simulation.ts:243-256),
  // not a bare array — `client.get<{rows:...}>` carries an explicit generic.
  // LoadFlow.tsx reads `carrierKpis.rows.length` unconditionally at :708; a
  // bare `[]` is truthy but has no `.rows`, so it would throw
  // `TypeError: Cannot read properties of undefined (reading 'length')`
  // during render. `rows: []` keeps the guard falsy (section doesn't
  // render) without touching anything this test asserts on.
  vi.mocked(resultsApi.getCarrierKpis).mockReset().mockResolvedValue({ rows: [] })
  // Real shape is `{ rows, total_congestion_rent_eur, n_snapshots, note? }`
  // (api/simulation.ts:221-238), not a TSPayload — `client.get<{...}>` again
  // carries an explicit generic. LoadFlow.tsx reads `lineDuals.rows.length`
  // unconditionally at :779; the TSPayload `emptyTs` shape has no `.rows`
  // and would crash the same way as carrierKpis above. `rows: []` keeps the
  // section hidden; `total_congestion_rent_eur`/`n_snapshots` are inert
  // (only read inside that now-untaken branch).
  vi.mocked(resultsApi.getLineDuals).mockReset().mockResolvedValue({
    rows: [], total_congestion_rent_eur: 0, n_snapshots: 0,
  })
  // Real shape is `{ generators, status_grid, n_committable, note? }`
  // (api/simulation.ts:205-217), not a TSPayload. LoadFlow.tsx reads
  // `ucResults.n_committable > 0` at :852 — a TSPayload's `.n_committable`
  // is `undefined`, and `undefined > 0` is `false` (no crash), but the
  // shape still fails `tsc` against the explicit generic. `n_committable: 0`
  // keeps the section hidden; `generators: []`/`status_grid: null` are inert.
  vi.mocked(resultsApi.getUnitCommitment).mockReset().mockResolvedValue({
    generators: [], status_grid: null, n_committable: 0,
  })
  // Real shape is `{ enabled, total_mwh, peak_mw, total_demand_mwh,
  // loss_pct_of_demand, by_branch }` (api/simulation.ts:373-380). Unlike the
  // three mocks above, this section renders UNCONDITIONALLY ("Always
  // rendered when a solved network is available", LoadFlow.tsx:968) and
  // reads `lossesData.total_mwh.toLocaleString(...)` etc. with no optional
  // chaining (:982-986) — a TSPayload `emptyTs` has no `.total_mwh` and
  // would crash on `undefined.toLocaleString`. All-zero/false values render
  // as "0.00 MWh" / "0.00 MW" / "0.000 %", none of which collide with the
  // "424.24 MW" string this test asserts on.
  vi.mocked(resultsApi.getLosses).mockReset().mockResolvedValue({
    enabled: false, total_mwh: 0, peak_mw: 0, total_demand_mwh: 0,
    loss_pct_of_demand: 0, by_branch: [],
  })
  vi.mocked(resultsApi.getVoltages).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getLineReactive).mockReset().mockResolvedValue(emptyTs)
  vi.mocked(resultsApi.getTransformerReactive).mockReset().mockResolvedValue(emptyTs)
  // Real shape is `{ threshold, total_above_threshold, truncated, rows }`
  // (api/simulation.ts:320-330), not a bare array. The consuming section
  // (:1606) is itself gated by `SHOW_RETIRED_SECTIONS && priceTS` and so is
  // dead at runtime regardless of this value, but the explicit generic on
  // `client.get<{...}>` still fails `tsc` against a bare `[]`. All-zero/
  // empty values are inert either way.
  vi.mocked(resultsApi.getPriceDrivers).mockReset().mockResolvedValue({
    threshold: 2000, total_above_threshold: 0, truncated: false, rows: [],
  })
  vi.mocked(networkApi.getSnapshots).mockReset().mockResolvedValue({
    count: 1, snapshots: ['2026-01-01T00:00:00'], weightings: [], ts_start: null, ts_end: null,
    can_sample_weeks: false,
  })
  // Full Line shape (api/types.ts:8-23) — `getLines` is typed `Line[]` via
  // an explicit generic. `lineStats` (LoadFlow.tsx:195-227) reads only
  // `name`/`bus0`/`bus1`/`s_nom` off each row (plus `s_nom_opt` through an
  // `as unknown as {...}` cast the production code already applies for a
  // PyPSA column the `Line` interface doesn't declare — no fixture-side
  // cast needed since we simply omit the optional field). `peak`, which
  // `kpis.peakFlow` is built from, comes entirely from the mocked
  // `getLineResults` time series above, not from any of these fields. The
  // rest are inert PyPSA defaults nothing in this test's render path reads.
  vi.mocked(networkApi.getLines).mockReset().mockResolvedValue([
    {
      name: 'Line 1', bus0: 'Bus 0', bus1: 'Bus 1', length: 0, r: 0, x: 0, b: 0,
      s_nom: 1000, s_nom_extendable: false, s_nom_min: 0, s_nom_max: null,
      capital_cost: 0, fom_cost: 0, overnight_cost: null, discount_rate: null,
      carrier: 'AC', build_year: 0, lifetime: null,
    },
  ])
  vi.mocked(networkApi.getTransformers).mockReset().mockResolvedValue([])
  // Full Bus shape (api/types.ts:1-4) — `getBuses` is typed `Bus[]` via an
  // explicit generic. Nothing in this test's render path reads beyond
  // `name`/`v_nom`/`carrier` (busStats / voltage tables key off `priceTS`
  // and `voltagesTS`, both empty here); the rest are inert defaults.
  vi.mocked(networkApi.getBuses).mockReset().mockResolvedValue([
    { name: 'Bus 0', v_nom: 380, carrier: 'AC', x: 0, y: 0, country: '', unit: '', control: 'PQ', sub_network: '' },
  ])
})

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <LoadFlow />
    </QueryClientProvider>,
  )
}

// The "AC power flow was not part of this run" pill (Run again, W10 R2) is also "Not modelled".
const lossesPills = (els: HTMLElement[]) => els.filter(e => !e.closest('[data-testid="loadflow-run-again"]'))

it('renders a distinctive peak-flow KPI sourced from a single mocked line/snapshot', async () => {
  renderPage()
  // KPI tiles round to the R1 standard (3 s.f.), so the tile shows 424 MW.
  const match = await findKpiValue('424 MW')
  expect(match).toBeTruthy()
})

// ── Result states (UX overhaul S2) ──────────────────────────────────────────
it('says losses were not modelled instead of showing 0 MWh, and links to Solver settings', async () => {
  // The default fixture has `enabled: false` — transmission_losses was off.
  // One section-level state, not three identical tiles.
  const { queryAllByText, queryByText, getByRole } = renderPage()
  await waitFor(() => expect(lossesPills(queryAllByText('Not modelled')).length).toBe(1))
  expect(queryByText('Total energy lost')).toBeNull()
  expect(document.querySelector('[data-kpi-value="0 MWh"]')).toBeNull()
  getByRole('button', { name: 'Turn on in Solver settings' }).click()
  expect(useUIStore.getState().activeSlidePanel).toBe('simparams')
})

it('shows real loss figures when losses were modelled, including a computed zero', async () => {
  vi.mocked(resultsApi.getLosses).mockResolvedValue({
    enabled: true, total_mwh: 0, peak_mw: 0, total_demand_mwh: 100,
    loss_pct_of_demand: 0, by_branch: [],
  })
  const { queryAllByText } = renderPage()
  await findKpiValue('0 MWh')
  expect(lossesPills(queryAllByText('Not modelled'))).toHaveLength(0)
})

it('hides the transmission-losses card, and its Solver settings advice, on a network without branches', async () => {
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({ status: 'unavailable', unavailable_kind: 'no_ac_branches', message: 'This network has no lines or transformers.' })
  vi.mocked(networkApi.getLines).mockResolvedValue([])
  vi.mocked(resultsApi.getLineResults).mockResolvedValue({ index: [], columns: [], data: [] } as never)
  const { findAllByText, queryByRole, queryByText } = renderPage()
  expect((await findAllByText('Not applicable')).length).toBe(1)
  expect(queryByText('Transmission losses')).toBeNull()
  expect(queryByRole('button', { name: 'Turn on in Solver settings' })).toBeNull()
})

it('says branch loading does not apply when the network has no lines or transformers', async () => {
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({ status: 'unavailable', unavailable_kind: 'no_ac_branches', message: 'This network has no lines or transformers.' })
  vi.mocked(networkApi.getLines).mockResolvedValue([])
  vi.mocked(resultsApi.getLineResults).mockResolvedValue({ index: [], columns: [], data: [] } as never)
  const { findAllByText, queryByText } = renderPage()
  expect((await findAllByText('Not applicable')).length).toBe(1)
  expect(document.querySelector('[data-state="not_applicable"]')?.textContent).toMatch(/no lines/i)
  expect(queryByText('Peak flow')).toBeNull()
})

// ── D3 rows 6–7: the lines table and top-loaded chart ───────────────────────
it('does not repeat "Lines (0)" or "No data." under the no-lines statement', async () => {
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({ status: 'unavailable', unavailable_kind: 'no_ac_branches', message: 'No AC lines or transformers in this network.' })
  vi.mocked(networkApi.getLines).mockResolvedValue([])
  vi.mocked(resultsApi.getLineResults).mockResolvedValue({ index: [], columns: [], data: [] } as never)
  const { findAllByText, queryByText } = renderPage()
  expect((await findAllByText('Not applicable')).length).toBe(1)
  expect(queryByText(/^Lines \(/)).toBeNull()
  expect(queryByText('No data.')).toBeNull()
  expect(queryByText('No line flow time-series.')).toBeNull()
})

it('says line flows have not run when the network has lines but no solved flows', async () => {
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({ status: 'unavailable', unavailable_kind: 'not_solved', message: 'Line flows and loading come from a solve. Run one to see them.' })
  vi.mocked(resultsApi.getLineResults).mockResolvedValue(null as never)
  const { findByText, queryByText } = renderPage()
  expect(await findByText('Not run yet')).toBeTruthy()
  expect(queryByText('No data.')).toBeNull()
  expect(queryByText('No line flow time-series.')).toBeNull()
  expect(queryByText(/^Lines \(0\)/)).toBeNull()
})

it('Run again is the header Run, through the gate; without AC power flow it says so and links to Solver settings', async () => {
  const before = useUIStore.getState().runSolveRequest
  const { findByTestId, getByTestId } = renderPage()
  const btn = await findByTestId('loadflow-run-again-btn')
  expect(btn.textContent).toBe('Run again')
  expect(btn.getAttribute('title')).toContain('whole solve')
  btn.click()
  expect(useUIStore.getState().runSolveRequest).toBe(before + 1)
  expect(getByTestId('loadflow-run-again').textContent).toContain('AC power flow was not part of this run')
  getByTestId('loadflow-switch-on-acpf').click()
  expect(useUIStore.getState().activeSlidePanel).toBe('simparams')
})

it('Run again is disabled for a viewer, with the view-only reason, and sends no run request', async () => {
  useUIStore.getState().setProjectAccess({ my_access: 'view', owner_email: 'o@x.org' })
  try {
    const before = useUIStore.getState().runSolveRequest
    const { findByTestId } = renderPage()
    const btn = await findByTestId('loadflow-run-again-btn') as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    expect(btn.getAttribute('title')).toContain('Ask its owner for edit access')
    expect(btn.getAttribute('title')).not.toContain('another user')
    btn.click()
    expect(useUIStore.getState().runSolveRequest).toBe(before)
  } finally {
    useUIStore.getState().setProjectAccess({ my_access: 'edit' })
  }
})

const NO_BRANCHES = { status: 'unavailable', unavailable_kind: 'no_ac_branches', message: 'This network has no lines or transformers.' } as const

it('on a hub with no lines or transformers, only the Not applicable reason shows, and a Grid study link', async () => {
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ id: 'dc', name: 'DC', recommended_archetype: 'dc' } as never)
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue(NO_BRANCHES)
  const { findByTestId, queryByTestId, getByTestId, findAllByText } = renderPage()
  const link = await findByTestId('loadflow-open-grid-study')
  expect(link.textContent).toBe('Grid checks are in Grid study ›')
  expect((await findAllByText('Not applicable')).length).toBe(1)
  expect(queryByTestId('loadflow-switch-on-acpf')).toBeNull()
  expect(getByTestId('loadflow-run-again').textContent).not.toContain('Not modelled')
  expect(getByTestId('loadflow-run-again').textContent).not.toContain('switched on')
  expect(getByTestId('loadflow-run-again-btn').getAttribute('title')).not.toContain('switched on')
  link.click()
  expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
})

it('on a non-hub with no lines or transformers, the statement shows with no switch or Grid study link', async () => {
  vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue(NO_BRANCHES)
  const { findAllByText, queryByTestId, getByTestId } = renderPage()
  expect((await findAllByText('Not applicable')).length).toBe(1)
  expect(queryByTestId('loadflow-open-grid-study')).toBeNull()
  expect(queryByTestId('loadflow-switch-on-acpf')).toBeNull()
  expect(getByTestId('loadflow-run-again').textContent).not.toContain('Not modelled')
})

it('on a hub whose network has branches, today\'s switch link stays', async () => {
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ id: 'dc', name: 'DC', recommended_archetype: 'dc' } as never)
  const { findByTestId, queryByTestId } = renderPage()
  await findByTestId('loadflow-switch-on-acpf')
  expect(queryByTestId('loadflow-open-grid-study')).toBeNull()
})

it('Guided shows Branch loading with the assistant branch highlighted, as Expert does', async () => {
  useUIStore.setState({ uiMode: 'guided', resultsHighlight: { component: 'Line', name: 'Line 1' } })
  renderPage()
  const row = await waitFor(() => {
    const r = document.querySelector('[data-branch-row][data-branch-name="Line 1"]')
    expect(r).not.toBeNull()
    return r as HTMLElement
  })
  expect(screen.getByTestId('branch-loading')).toBeTruthy()
  expect(row.getAttribute('aria-current')).toBe('true')
  expect(screen.queryByRole('button', { name: 'Show in Expert >' })).toBeNull()
  expect(useUIStore.getState().uiMode).toBe('guided')
  useUIStore.setState({ uiMode: 'expert', resultsHighlight: null })
})

it.each([
  ['all unknown', { known_converged_count: 0, unknown_count: 4 }, 'Unknown / 4', 'PyPSA did not report convergence for 4 of 4 snapshots: their AC values are not checked. Re-run Stage 2, or use the LOPF results.'],
  ['mixed', { known_converged_count: 2, unknown_count: 1 }, '2 / 4 · 1 unknown', 'PyPSA did not report convergence for 1 of 4 snapshots: their AC values are not checked. Re-run Stage 2, or use the LOPF results.'],
] as const)('AA-12: AC PF status shows unknown convergence (%s) as unknown, never as converged', async (_case, counts, kpi, note) => {
  const oks = counts.unknown_count === 4 ? [null, null, null, null] : [true, true, false, null]
  const list = oks.map((ok, i) => ({ snapshot: `2026-01-01T0${i}:00:00`, period: null, ok }))
  vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({
    available: true, slack_bus_used: 'B1', stripped_voll_slacks: [],
    converged_list: list, converged_per_snapshot: Object.fromEntries(list.map(r => [r.snapshot, r.ok])),
    converged_count: null, total_snapshots: 4, ...counts,
  })
  const { findByText, queryByText } = renderPage()
  expect(await findKpiValue(kpi)).toBeTruthy()
  expect(await findByText(note)).toBeTruthy()
  expect(queryByText('All snapshots converged.')).toBeNull()
  if (counts.unknown_count === 4) expect(queryByText(/non-converged snapshot/)).toBeNull()
  else expect(await findByText('1 non-converged snapshot')).toBeTruthy()
})

it.each([
  [[], 'Flat start'],
  [['T1'], '1 phase-shifting transformer'],
  [['T1', 'T2', 'T3', 'T4', 'T5', 'T6'], '6 phase-shifting transformers'],
])('AC PF status shows the seed (%j) as %s', async (seededBy, shown) => {
  vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({
    available: true, slack_bus_used: 'B1', stripped_voll_slacks: [], seeded_by: seededBy,
    converged_list: [], converged_per_snapshot: {}, converged_count: 4,
    total_snapshots: 4, known_converged_count: 4, unknown_count: 0,
  } as never)
  renderPage()
  expect(await screen.findByText(shown)).toBeTruthy()
})

describe('AC PF figures that leave something out', () => {
  const status = {
    available: true, slack_bus_used: 'B1', stripped_voll_slacks: [], converged_list: [],
    converged_per_snapshot: {}, converged_count: 3, total_snapshots: 4, known_converged_count: 3, unknown_count: 0,
  }
  const losses = (solved: number) => ({
    enabled: true, by_branch: [],
    total_mwh: solved ? 7.95 : null, peak_mw: solved ? 2.65 : null,
    total_demand_mwh: solved ? 180 : null, loss_pct_of_demand: solved ? 4.416 : null,
    hours: { total: 4, solved, left_out: [{ snapshot: '2030-01-01T03:00:00', period: null }] },
  })
  const load = (solved: number) => vi.mocked(resultsApi.getLosses).mockImplementation(async source =>
    (source === 'ac_pf' ? losses(solved) : { ...losses(4), total_mwh: 9, hours: null }) as never)

  it('names the snapshots without a solution and draws no comparison with the LP', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue(status as never)
    load(3)
    renderPage()
    expect(await screen.findByText(/The AC figures cover 3 of 4 snapshots\. No solution for .*03:00/)).toBeTruthy()
    expect(screen.queryByText(/Approximation error/)).toBeNull()
  })

  it('compares with the LP when every snapshot has a solution', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue(status as never)
    load(4)
    renderPage()
    expect(await screen.findByText(/Approximation error/)).toBeTruthy()
    expect(screen.queryByText(/The AC figures cover/)).toBeNull()
  })

  it('shows no loss figures when no snapshot has a solution', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue(status as never)
    load(0)
    renderPage()
    expect(await screen.findByText(/No loss figures: the AC power flow found no solution for any of the 4 snapshots\. Check the resistance, reactance and rated voltage of the lines and transformers\./)).toBeTruthy()
  })

  it('says what the flow did that the optimisation did not', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: { hours: 1, peak_mw: 5, carried_mw: 0 }, no_balance: 0,
      above_rating: [{ generator: 'Gen 1', hours: 2, worst_mw: 15.02, limit_mw: 15 }],
      balancing: [{ generator: 'Gen 1', max_mw: 0.7 }, { generator: 'Gen 2', max_mw: -0.3 }],
      without_generator: [{ bus: 'Site', buses: 3, max_mw: 0.4 }],
      single_buses: ['Ward', 'Hall'],
    } } as never)
    renderPage()
    expect(await screen.findByText(/left load unserved in 1 snapshot, up to 5 MW/)).toBeTruthy()
    expect(screen.getByText(/“Gen 1” runs above its limit in 2 snapshots: 15\.02 MW, limit 15 MW\. It balances the network and also supplies the losses, which add up to 0\.7 MW to the optimised plan\. Switch on transmission losses in the solver settings and solve again, or give it a higher limit\./)).toBeTruthy()
    expect(screen.queryByText(/“Gen 1” balances the flow/)).toBeNull() // one line for one generator
    expect(screen.getByText(/The 3 buses around “Site” have no generator of their own.*at “Site”/)).toBeTruthy()
    expect(screen.getByText(/“Gen 2” balances the flow: −0\.3 MW against the optimisation at most/)).toBeTruthy()
    expect(screen.getByText(/Only links reach “Ward”, “Hall”\. The flow assumes the voltage there/)).toBeTruthy()
  })

  it('names the machines beyond their reactive limits, and those without any', async () => {
    load(4)
    const empty = { unserved: null, no_balance: 0, balancing: [], above_rating: [], without_generator: [], single_buses: [] }
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: { ...empty, reactive: {
      beyond: [
        { bus: 'North', generators: ['Gen 1'], hours: 2, worst_mvar: 113.004, limit_mvar: 40, side: 'max', balances: true },
        { bus: 'South', generators: ['Gen 2', 'Gen 3'], hours: 1, worst_mvar: -16.5, limit_mvar: -6, side: 'min', balances: false },
      ],
      at_limit: [{ bus: 'B1', generators: ['Gen 4'], hours: 3, limit_mvar: 20, side: 'max', worst_pu: 0.96149, set_pu: 1.01 }],
      unsettled: 1,
      not_stated: ['A', 'B', 'C', 'D', 'E', 'F'],
    } } } as never)
    renderPage()
    expect(await screen.findByText("The voltage at “North” can't be held in 2 snapshots: “Gen 1” would have to give 113 Mvar at worst, and its maximum is 40 Mvar, so the real voltage there is lower than shown.")).toBeTruthy()
    expect(screen.getByText(/“Gen 2” and “Gen 3” would have to take in 16\.5 Mvar, and their minimum is −6 Mvar, .* higher than shown\.$/)).toBeTruthy()
    expect(screen.getByText("In 1 snapshot the app found no flow that keeps every machine within its reactive limits, so it is shown without the limits. The bus that balances the grid always holds its voltage, whatever its limits. If a voltage moves too far: correct the machine's limits if it can do more, or add equipment for reactive power there, a capacitor where the voltage falls, a reactor where it rises.")).toBeTruthy()
    expect(screen.getByText('The voltage at “B1” falls to 0.961 p.u. at worst instead of 1.01 in 3 snapshots: “Gen 4” stands at its maximum of 20 Mvar.')).toBeTruthy()
    expect(screen.getByText(/^No full reactive limits are stated for “A”, “B”, “C”, “D”, “E” and 1 more\./)).toBeTruthy()
    cleanup()
    // Six machines on one bus, six such buses: the list folds, and what to do still stands below it.
    const beyond = [1, 2, 3, 4, 5, 6].map(i => ({ bus: `Bus ${i}`, generators: ['A', 'B', 'C', 'D', 'E', 'F'], hours: 1, worst_mvar: -9, limit_mvar: 0, side: 'min', balances: false }))
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: { ...empty, reactive: { beyond, at_limit: [], unsettled: 1, not_stated: [] } } } as never)
    renderPage()
    expect((await screen.findByText(/at “Bus 1” can't be held/)).textContent).toContain('“D”, “E” and 1 more would have to take in 9 Mvar')
    expect(screen.queryByText(/at “Bus 6” can't be held/)).toBeNull()
    expect(screen.getByText(/reactive power there: a reactor where the voltage is too high\.$/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '(1 more) Show all' }))
    expect(screen.getByText(/at “Bus 6” can't be held/)).toBeTruthy()
    cleanup()
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: { ...empty, no_balance: 2, reactive: null } } as never)
    renderPage()
    expect(await screen.findByText(/record is incomplete/)).toBeTruthy()
    expect(screen.queryByText(/reactive limits/)).toBeNull()
  })

  it('puts a moved voltage outside 0.95 to 1.05 p.u. first and in the warning colour, and tells close ones apart', async () => {
    const at = (bus: string, worst_pu: number, set_pu: number) => ({ bus, generators: ['G'], hours: 1, limit_mvar: 0, side: 'min', worst_pu, set_pu })
    const empty = { unserved: null, no_balance: 0, balancing: [], above_rating: [], without_generator: [], single_buses: [] }
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: { ...empty, reactive: { beyond: [], unsettled: 0, not_stated: [],
      at_limit: [at('B1', 1.0104, 1.01), at('B2', 1.05, 1.0), at('B3', 1.02, 1.0), at('B4', 1.03, 1.0), at('B5', 1.04, 1.0), at('B6', 1.0899, 1.0499)] } } } as never)
    renderPage()
    const bad = await screen.findByText('The voltage at “B6” rises to 1.09 p.u. instead of 1.05 in 1 snapshot: “G” stands at its minimum of 0 Mvar. This is outside 0.95 to 1.05 p.u.')
    const fine = screen.getByText('The voltage at “B1” rises to 1.0104 p.u. instead of 1.01 in 1 snapshot: “G” stands at its minimum of 0 Mvar.')
    expect(bad.className).toContain('text-warn')
    expect(fine.className).not.toContain('text-warn')
    expect(bad.compareDocumentPosition(fine) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByText(/^If a voltage moves too far: .* there, a reactor where the voltage rises\.$/)).toBeTruthy()
  })

  it('marks a voltage that the machines cannot hold, in the table and the CSV', async () => {
    const row = { hours: 1, worst_mvar: 9, limit_mvar: 5, generators: ['G'], balances: true }
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: null, no_balance: 0, balancing: [], above_rating: [], without_generator: [], single_buses: [],
      reactive: { beyond: [{ ...row, bus: 'B1', side: 'max' }, { ...row, bus: 'B2', side: 'max' }, { ...row, bus: 'B2', side: 'min' }], at_limit: [], unsettled: 0, not_stated: [] },
    } } as never)
    vi.mocked(resultsApi.getVoltages).mockResolvedValue({ index: ['2030-01-01T00:00:00'], columns: ['B1', 'B2', 'B3'], data: [[1.01, 1.02, 0.99]] } as never)
    renderPage()
    expect((await screen.findByText('(real voltage lower than shown)')).closest('td')!.textContent).toContain('B1')
    expect(screen.getByText('(real voltage different)').closest('td')!.textContent).toContain('B2')
    const section = screen.getByText(/Bus voltage · AC PF \(3\)/).closest('section')!
    fireEvent.click(within(section).getAllByRole('button', { name: /CSV/ })[0])
    expect(vi.mocked(downloadCSV).mock.calls.at(-1)![2].map(r => r.at(-1))).toEqual(['real voltage lower than shown', 'real voltage different', ''])
  })

  it('does not advise transmission losses that are already on', async () => {
    load(4)
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: null, no_balance: 0, balancing: [], without_generator: [], single_buses: [],
      above_rating: [{ generator: 'Gen 1', hours: 1, worst_mw: 16, limit_mw: 15 }],
    } } as never)
    renderPage()
    expect(await screen.findByText(/supplies the losses\. Give it a higher limit\./)).toBeTruthy()
    expect(screen.queryByText(/Switch on transmission losses/)).toBeNull()
  })

  it('shows an assumed voltage as assumed, and leaves it out of the chart and the CSV', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: null, no_balance: 0, balancing: [], without_generator: [], above_rating: [], single_buses: ['Ward', 'Hall'],
    } } as never)
    vi.mocked(resultsApi.getVoltages).mockResolvedValue({
      index: ['2030-01-01T00:00:00'], columns: ['B1', 'Ward', 'Hall'], data: [[0.98, 1, 1.02]],
    } as never)
    renderPage()
    expect(await screen.findByText('1.0 (assumed)')).toBeTruthy()
    expect(screen.getByText('1.02 (assumed)')).toBeTruthy()
    expect(screen.getAllByText('0.9800')).toHaveLength(3)
    const section = screen.getByText(/Bus voltage · AC PF \(3\)/).closest('section')!
    fireEvent.click(within(section).getAllByRole('button', { name: /CSV/ })[0])
    const rows = vi.mocked(downloadCSV).mock.calls.at(-1)![2]
    expect(rows.map(row => [row[0], ...row.slice(3)])).toEqual([
      ['B1', '0.98000', '0.98000', '0.98000', ''], ['Ward', '', '', '', ''], ['Hall', '', '', '', '']])
  })

  it('says what of the unserved load the flow still carries, and when that cannot be told', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: { hours: 1, peak_mw: 20, carried_mw: 15 }, no_balance: 2, balancing: [], above_rating: [],
      without_generator: [{ bus: 'Site', buses: 2, max_mw: null }], single_buses: [],
    } } as never)
    renderPage()
    expect(await screen.findByText(/up to 20 MW\. The flow still carries up to 15 MW of it, because links take that power/)).toBeTruthy()
    expect(screen.queryByText(/only the load that was served/)).toBeNull()
    expect(screen.getByText(/^In 2 snapshots the optimisation's record is incomplete, so the app can't tell how much load it left unserved\./)).toBeTruthy()
    expect(screen.getByText(/The flow balances them at “Site”\.$/)).toBeTruthy()
  })

  it.each([
    ['no list at all', {}],
    ['one list missing', { unserved: null, no_balance: 3, above_rating: [], balancing: [], without_generator: [] }],
  ])('shows stored notes that lack fields as no notes: %s', async (_name, notes) => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes } as never)
    load(3)
    renderPage()
    expect(await screen.findByText(/The AC figures cover 3 of 4 snapshots/)).toBeTruthy()
    expect(screen.queryByText(/record is incomplete/)).toBeNull()
  })

  it('names the snapshots left out that have a time, and counts the others', async () => {
    const row = { snapshot: null, period: null, ok: false }
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, converged_list: [row] } as never)
    vi.mocked(resultsApi.getLosses).mockResolvedValue({ ...losses(2), hours: { total: 4, solved: 2,
      left_out: [{ snapshot: null, period: null }, { snapshot: '2030-01-01T03:00:00', period: null }] } } as never)
    renderPage()
    expect(await screen.findByText(/No solution for .*03:00.* and 1 more/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'unknown time' })).toHaveProperty('disabled', true)
  })

  it('folds a long list of notes', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ ...status, notes: {
      unserved: null, no_balance: 0, balancing: [], without_generator: [], single_buses: [],
      above_rating: Array.from({ length: 7 }, (_, i) => ({ generator: `G${i}`, hours: 1, worst_mw: 2, limit_mw: 1 })),
    } } as never)
    renderPage()
    expect(await screen.findByText(/“G4” runs above/)).toBeTruthy()
    expect(screen.queryByText(/“G5” runs above/)).toBeNull()
    fireEvent.click(screen.getByText('(2 more) Show all'))
    expect(screen.getByText(/“G6” runs above/)).toBeTruthy()
  })

  it('says why there are no AC results when the flow failed', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ available: false, failed: 'no slack bus' } as never)
    renderPage()
    expect(await screen.findByText(/The AC power flow failed: no slack bus\. There are no AC results/)).toBeTruthy()
    expect(screen.getByText(/not affected\. Correct the cause and run it again\./)).toBeTruthy()
    // It ran, so nothing says that it was not part of the run.
    expect(screen.queryByText('AC power flow was not part of this run.')).toBeNull()
  })

  it('points to the log when the reason names no cause', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({
      available: false, failed: 'an internal error; the solver log has the details', failed_internally: true } as never)
    vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({
      status: 'unavailable', unavailable_kind: 'ac_pf_not_available', message: 'said in the box' } as never)
    renderPage()
    expect(await screen.findByText(/^The AC power flow stopped on an internal error, so there are no AC results\. The optimisation's results are not affected\. Run it again; if it fails again, the solver log names the cause\.$/)).toBeTruthy()
    expect(screen.queryByText(/the solver log has the details/)).toBeNull()
    await waitFor(() => expect(screen.queryByText(/Loading matching load-flow evidence/)).toBeNull())
    expect(screen.queryByText(/said in the box/)).toBeNull() // said once
  })

  it('keeps the box when no flow has run', async () => {
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ available: false } as never)
    vi.mocked(resultsEvidenceApi.loadflow).mockResolvedValue({
      status: 'unavailable', unavailable_kind: 'ac_pf_not_available', message: 'said in the box' } as never)
    renderPage()
    expect(await screen.findByText(/said in the box/)).toBeTruthy()
  })
})

// ── "Add to report" on the bus-voltage chart ────────────────────────────────
describe('bus voltage chart · report', () => {
  // 28 days (one 12:00 stamp each) in every season: weekly and monthly are both available.
  const stamps = [1, 4, 7, 10].flatMap(m => Array.from({ length: 28 }, (_, d) =>
    `2026-${String(m).padStart(2, '0')}-${String(d + 1).padStart(2, '0')}T12:00:00`))
  beforeEach(() => {
    try { localStorage.clear() } catch { /* ignore */ }
    resetReportCharts()
    reportApi.listReportCharts.mockReset().mockResolvedValue({ charts: [], limit: 12 })
    reportApi.addReportChart.mockReset().mockImplementation(async (_p: string, spec: ChartSpec) => ({
      id: 'chart-0123456789abcdef', created_at: 't', earlier_solve: false, ...spec,
    }))
    useUIStore.setState({ currentProject: 'demo' })
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({
      available: true, slack_bus_used: 'Bus 0', stripped_voll_slacks: [],
      converged_list: [], converged_per_snapshot: {}, converged_count: stamps.length,
      total_snapshots: stamps.length, known_converged_count: stamps.length, unknown_count: 0,
    } as never)
    vi.mocked(resultsApi.getLineResults).mockResolvedValue({
      index: stamps, columns: ['Line 1'], data: stamps.map(() => [100]),
    })
    vi.mocked(resultsApi.getVoltages).mockResolvedValue({
      index: stamps, columns: ['Bus 0'], data: stamps.map((_, i) => [1 + 0.01 * (i % 5)]),
    })
    vi.mocked(networkApi.getSnapshots).mockResolvedValue({
      count: stamps.length, snapshots: stamps, weightings: [], ts_start: null, ts_end: null,
      can_sample_weeks: false,
    })
  })

  async function pick(mode: string) {
    renderPage()
    const frame = (await screen.findByRole('heading', { name: 'Bus voltage over time' })).closest('[data-chart-frame]') as HTMLElement
    await waitFor(() => expect((screen.getByRole('button', { name: 'Monthly' }) as HTMLButtonElement).disabled).toBe(false))
    await userEvent.click(screen.getByRole('button', { name: mode }))
    await userEvent.click(within(frame).getByRole('button', { name: 'Add to report' }))
    await waitFor(() => expect(reportApi.addReportChart).toHaveBeenCalled())
    const spec = reportApi.addReportChart.mock.calls.at(-1)![1] as ChartSpec
    cleanup()
    reportApi.addReportChart.mockClear()
    return spec
  }

  it('saves the seasonal chart with a season column', async () => {
    const spec = await pick('Weekly')
    expect(spec.view).toBe('load-flow')
    expect(spec.figure).toBe('bus_voltage_weekly')
    expect(spec.columns![0]).toBe('season')
    expect(spec.rows!.length).toBeGreaterThan(0)
  })
  it('weekly, monthly and full timeframe are three figures', async () => {
    const w = await pick('Weekly')
    const m = await pick('Monthly')
    const t = await pick('Full timeframe')
    expect(t.figure).toBe('bus_voltage_hourly')
    expect(t.columns).toEqual(['snapshot', 'Bus 0'])
    expect(t.rows!.length).toBeGreaterThan(0)
    expect(new Set([w.figure, m.figure, t.figure]).size).toBe(3)
  })
})

// ── Integer (MIP) solve: price-based carrier KPIs are withheld ──────────────
describe('carrier KPIs on an integer solve', () => {
  const row = (carrier: string, mv: number | null, rev: number | null) => ({
    component: 'Generator', carrier, capacity_mw: 100, energy_mwh: 500,
    capacity_factor_pct: 50, curtailment_mwh: 0, curtailment_pct: 0,
    market_value_eur_per_mwh: mv, revenue_eur: rev,
  })

  it('shows "Not available (integer solve)" for market value and revenue, never 0 or NaN', async () => {
    vi.mocked(resultsApi.getCarrierKpis).mockResolvedValue({
      rows: [row('gas', null, null)], price_limit: 'mip_duals_not_marginal',
    })
    renderPage()
    const tr = (await screen.findByText('gas')).closest('tr')!
    const cells = within(tr).getAllByRole('cell')
    expect(cells[7].textContent).toBe('Not available (integer solve)')
    expect(cells[8].textContent).toBe('Not available (integer solve)')
    expect(tr.textContent).not.toContain('NaN')
  })

  it('shows a dash for a row without a curtailment figure, never 0', async () => {
    vi.mocked(resultsApi.getCarrierKpis).mockResolvedValue({
      rows: [{ ...row('gas', 42.5, 21250), curtailment_mwh: null, curtailment_pct: null }],
    })
    renderPage()
    const cells = within((await screen.findByText('gas')).closest('tr')!).getAllByRole('cell')
    expect([cells[5].textContent, cells[6].textContent]).toEqual(['—', '—'])
  })

  it('writes an empty CSV cell for a withheld figure, not 0', async () => {
    vi.mocked(resultsApi.getCarrierKpis).mockResolvedValue({
      rows: [{ ...row('gas', null, null), curtailment_mwh: null, curtailment_pct: null }], price_limit: 'mip_duals_not_marginal',
    })
    const parts: string[] = []
    const origBlob = globalThis.Blob
    vi.stubGlobal('Blob', class extends origBlob {
      constructor(p: BlobPart[], o?: BlobPropertyBag) { super(p, o); parts.push(String(p[0])) }
    })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    renderPage()
    const section = (await screen.findByText(/Carrier KPIs \(1\)/)).closest('section')!
    await userEvent.click(within(section).getByRole('button', { name: /CSV/ }))
    vi.unstubAllGlobals()
    const csv = parts.find(p => p.startsWith('component,'))!
    expect(csv.split('\r\n')[1]).toMatch(/,,,,\s*$/)
  })

  it('keeps an LP payload\'s numbers as before', async () => {
    vi.mocked(resultsApi.getCarrierKpis).mockResolvedValue({ rows: [row('gas', 42.5, 21250)] })
    renderPage()
    const tr = (await screen.findByText('gas')).closest('tr')!
    const cells = within(tr).getAllByRole('cell')
    expect(cells[7].textContent).toBe('42.50')
    expect(tr.textContent).not.toContain('Not available')
  })
})

describe('withheld prices on an integer solve (assistant-assurance 17, 2b)', () => {
  it('reads a MIP\'s withheld prices as none: the tab still renders, with no NaN', async () => {
    const withheld = { status: 'unavailable', reason: 'mip_duals_not_marginal' }
    vi.mocked(resultsApi.getPrices).mockResolvedValue(withheld)
    vi.mocked(resultsApi.getPriceDrivers).mockResolvedValue(withheld as never)
    const { container } = renderPage()
    expect(await findKpiValue('424 MW')).toBeTruthy()
    expect(container.textContent).not.toContain('NaN')
    expect(container.textContent).not.toContain('mip_duals_not_marginal')
  })
})

describe('the CO₂ line reads the Emissions tab\'s bound view (A5.2 S3b, UX 31)', () => {
  function renderWith() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = render(<QueryClientProvider client={client}><LoadFlow /></QueryClientProvider>)
    return { client, ...view }
  }

  it('uses exactly the Emissions tab\'s query key, so the two share one fetch', async () => {
    const { client } = renderWith()
    await waitFor(() => expect(client.getQueryData(nk('Demo', 'results', 'displayed', 'emissions'))).toBeTruthy())
    expect(displayedResultsApi.emissions).toHaveBeenCalled()
    expect(client.getQueryData(nk('Demo', 'results', 'emissions'))).toBeUndefined()
  })

  it('a failed read hides the line and never shows a no-cap or €0/t reading', async () => {
    vi.mocked(resultsApi.getEmissions).mockRejectedValue(new Error('500'))
    const { client, container } = renderWith()
    await waitFor(() => expect(client.getQueryState(nk('Demo', 'results', 'displayed', 'emissions'))?.status).toBe('error'))
    expect(screen.queryByText('CO₂ emissions')).toBeNull()
    expect(container.textContent).not.toMatch(/no cap|€\s?0(\.0+)?\s?\/\s?t|0\.00 €\/tCO₂/i)
  })
})
