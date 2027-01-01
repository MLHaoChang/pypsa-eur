// Sequential-MC panel + the three-engine comparison table (spec §5).
//
// Every ★ block below is a bite-checked test: the docstring names the broken
// variant it must fail against, and the variant was applied to McPanel.tsx and
// demonstrated RED before this file was allowed to go green.
//
// Conventions copied from FmeaTab.test.tsx / LostLoadTab.test.tsx: the api
// module is `vi.mock`ed (this suite has no msw), the component is rendered
// inside a fresh QueryClient with retry off, and fixtures use the REAL backend
// key names (services/adequacy/mc.py §2.5, services/adequacy/elcc.py `_row`).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { goal } from '../../test/fixtures/reliabilityGoal'
import { resultsApi } from '../../api/simulation'
import { EDITED_TEXT } from '../hubDesign/cards/ResultsCard'
import {
  McPanel, blockerMessage, ciRange, loleStatement, elccShare, capMessage,
  elccSize, elccShareBase, mcGoalText, drawsNote, withConditions,
} from './McPanel'
import type {
  McMetrics, McStatus, ElccRow, ElccCandidatesPayload,
  ElccPortfolioBlock,
} from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getMc: vi.fn(), startMc: vi.fn(), getElccCandidates: vi.fn(),
      abortMc: vi.fn(),
      getAdequacy: vi.fn(), getCopt: vi.fn(), getMaintenance: vi.fn(),
    },
  }
})

// The draws are the project's one stored goal (W3b-R): shown read-only, never
// sent; the backend fills them.
const getReliabilityGoal = vi.fn()
vi.mock('../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/flow')>()
  return { ...actual, getReliabilityGoal: (...a: unknown[]) => getReliabilityGoal(...a) }
})

// Verbatim copy of services/adequacy/mc.py's MC_WARNING_V1. It lives in the
// FIXTURE and not in the component: the panel must render whatever the payload
// carries, so a backend re-wording ships without a frontend edit.
const MC_WARNING_V1 =
  'Sequential MC results rest on ONE weather realisation (the modelled '
  + "horizon's profiles — no inter-annual variability); unit outages are drawn "
  + 'INDEPENDENT of one another (no common-mode or cold-snap-correlated '
  + 'derating); and demand response is EXCLUDED as a resource (DSR slacks are '
  + 'excluded as slacks here, but in the LP they serve demand — so part of any '
  + 'MC-vs-LP-proxy gap is a missing resource, not foresight).'

const METRICS: McMetrics = {
  lole_hours: 9.3241,
  lole_ci: [9.1123, 9.5432],
  eue_mwh: 412.55,
  eue_ci: [388.12, 436.98],
  by_period: {},
  n_samples: 500,
  converged: true,
  time_basis: 'hours_per_year',
  horizon_years: 1.0,
  resolution_floor_h: 0.002,
  warning: MC_WARNING_V1,
}

const ELCC: ElccRow[] = [
  {
    kind: 'generator', name: 'CCGT-1', nameplate_mw: 400,
    elcc_mw: 312.5, elcc_share: 0.78125, status: 'ok', reason: null,
    baseline_lole_h: 9.3241, baseline_lole_ci: [9.1123, 9.5432],
  },
  {
    kind: 'storage_unit', name: 'Battery-A', nameplate_mw: 100,
    elcc_mw: null, elcc_share: null, status: 'unidentifiable',
    reason: 'baseline LOLE 0.0008 h is at or below the resolution floor of '
      + '500 draws — no credit is identifiable',
    baseline_lole_h: 0.0008, baseline_lole_ci: [0, 0.002],
  },
  {
    kind: 'vre', name: 'Wind-North', nameplate_mw: 250,
    elcc_mw: null, elcc_share: null, status: 'not_bracketed',
    reason: "a firm block of 250 MW — the asset's full nameplate — does not "
      + 'restore the baseline LOLE of 9.324 h',
    baseline_lole_h: 9.3241, baseline_lole_ci: [9.1123, 9.5432],
  },
]

const DONE: McStatus = {
  status: 'done',
  result: {
    engine: 'mc', fidelity: 'sequential_mc',
    metrics: METRICS, elcc: ELCC, warning: MC_WARNING_V1,
  },
  error: null, started_at: 1, finished_at: 2,
}

/** Phase 12c: the portfolio block, verbatim key names (services/adequacy/
 *  portfolio.py portfolio_block). Two periods: one priced, one a no-op. */
const PORTFOLIO_OK: ElccPortfolioBlock = {
  status: 'ok', reason: null,
  population: {
    members: [
      { kind: 'vre', name: 'Wind-North', capacity_mw: 250 },
      { kind: 'generator', name: 'Hydro-1', capacity_mw: 60 },
    ],
    unbuilt: ['Solar-Unbuilt'], n_vre: 1, n_generator: 1,
  },
  margin_available: true,
  periods: [
    { period: '2030', nameplate_mw: 280, elcc_mw: 130.25, elcc_share: 0.4652,
      status: 'ok', reason: null, baseline_lole_h: 4.5, baseline_lole_ci: [4.1, 4.9],
      credit_gross_mw: 171.5, credit_net_mw: 88.25 },
    { period: '2035', nameplate_mw: 0, elcc_mw: null, elcc_share: null,
      status: 'no_contribution',
      reason: 'the group is available nowhere in this period',
      baseline_lole_h: 2.0, baseline_lole_ci: [1.8, 2.2],
      credit_gross_mw: 0, credit_net_mw: null },
  ],
  load_basis: 'lp',
}
const PORTFOLIO_REFUSED: ElccPortfolioBlock = {
  ...PORTFOLIO_OK, status: 'activity_mismatch',
  reason: 'the margin and the engines disagree about who is present: wind has no margin row in 2030',
  periods: [],
}
function withPortfolio(block: ElccPortfolioBlock): McStatus {
  return { ...DONE, result: { ...DONE.result!, elcc_portfolio: block } }
}

const ADEQUACY = {
  engine: 'lp_proxy', fidelity: 'deterministic_scenario',
  target: {
    basis: 'energy', binding: 'voll', zone_field_populated: true,
    system: { cap_mwh: 23.76, achieved_ens_mwh: 12.3, achieved_shed_hours: 4 },
    zones: [],
  },
  metrics: { ens_mwh: 12.3, shed_hours: 4 },
  energy: { involuntary_mwh: 12.3, demand_response_mwh: 0 },
}
const COPT = {
  engine: 'copt', fidelity: 'analytic_convolution',
  metrics: {
    lole_hours: 24, eue_mwh: 1080, lolp_max: 1,
    time_basis: 'hours_per_year', horizon_years: 1,
  },
  fleet: { units: 3, must_take: 0, delta_mw: 1 },
  voll_eur_per_mwh: 4000, per_mode: [],
}

/**
 * GET /results/mc/elcc_candidates, verbatim key names
 * (routers/results.py get_mc_elcc_candidates / services/adequacy/elcc.py
 * elcc_candidates). Sorted by nameplate descending, ties by name — the order
 * the backend guarantees, so the picker renders it as it arrives.
 */
const CANDIDATES: ElccCandidatesPayload = {
  assets: [
    { kind: 'vre', name: 'Wind-North', nameplate_mw: 160 },
    { kind: 'generator', name: 'CCGT-1', nameplate_mw: 60 },
    { kind: 'storage_unit', name: 'Battery-A', nameplate_mw: 50 },
  ],
  max_assets: 10,
}

/** An axios-shaped rejection, exactly as the client interceptor re-throws it. */
function httpError(status: number, detail: string) {
  const e = new Error(`Request failed with status code ${status}`) as Error & {
    response?: { status: number; data: { detail: string } }
  }
  e.response = { status, data: { detail } }
  return e
}

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  getReliabilityGoal.mockReset().mockResolvedValue(goal({ mc_draws: [250, 'stored'] }))
  vi.mocked(resultsApi.getMc).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startMc).mockReset().mockResolvedValue({ status: 'running' })
  vi.mocked(resultsApi.getAdequacy).mockReset().mockResolvedValue(null as never)
  vi.mocked(resultsApi.getCopt).mockReset().mockResolvedValue(null as never)
  vi.mocked(resultsApi.getMaintenance).mockReset().mockResolvedValue({ windows: [] } as never)
  vi.mocked(resultsApi.getElccCandidates).mockReset().mockResolvedValue(CANDIDATES)
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><McPanel /></QueryClientProvider>)
}

/** The panel ships collapsed, like FrontierPanel; open it before asserting. */
async function openPanel() {
  const user = userEvent.setup()
  renderPanel()
  await user.click(await screen.findByTestId('mc-toggle'))
  return user
}

describe('maintenance windows on hours that stand for the year (E4-10)', () => {
  it('says before the run how often it simulates, and nothing without the note', async () => {
    await openPanel()
    expect(screen.queryByTestId('mc-maintenance-note')).toBeNull()
    cleanup()
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue({ simulation_note: 'The simulation runs up to 3 times.' } as never)
    await openPanel()
    expect((await screen.findByTestId('mc-maintenance-note')).textContent)
      .toBe('Maintenance windows: The simulation runs up to 3 times.')
    expect(screen.getByTestId('mc-maintenance-note').className).not.toContain('text-warn')
    expect((screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('turns the run off when the study cannot run with the windows, and says why', async () => {
    const why = "The study can't run with these windows: they make 41 different copies."
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue({ simulation_note: why, simulation_refused: true } as never)
    await openPanel()
    expect((await screen.findByTestId('mc-maintenance-note')).className).toContain('text-warn')
    const run = screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement
    expect(run.disabled).toBe(true)
    expect(run.title).toBe(why)
    expect(run.getAttribute('aria-describedby')).toBe('mc-maintenance-note')
  })
})

// ── pure helpers ────────────────────────────────────────────────────────────

describe('ciRange', () => {
  // ★ Bite: `ciRange` rewritten to `mean ± half-width`.
  it('renders an interval as a RANGE, never as ±', () => {
    const s = ciRange([9.1123, 9.5432], 'h')
    expect(s).toBe('9.11–9.54 h')
    expect(s).not.toContain('±')
  })

  it('is silent when the engine reported no interval', () => {
    expect(ciRange(null, 'h')).toBeNull()
  })

  // An asymmetric interval is exactly why ± is banned: it would print a
  // half-width that belongs to neither bound.
  it('keeps both bounds of an asymmetric interval', () => {
    expect(ciRange([0.1, 4.9], 'MWh')).toBe('0.1–4.9 MWh')
  })
})

describe('loleStatement', () => {
  // ★ Bite: `loleStatement` always returns `${lole_hours} ${unit}` — the
  // all-clear case then reads as a bare "0 h", claiming a precision 500 draws
  // cannot support.
  it('states the resolution floor rather than a bare zero when nothing shed', () => {
    const s = loleStatement({ ...METRICS, lole_hours: 0, lole_ci: [0, 0] })
    expect(s).toMatch(/<\s*0\.002 h/)
    expect(s).not.toMatch(/^0 h/)
  })

  it('says the resolution is unknown rather than printing "< null h"', () => {
    const s = loleStatement({
      ...METRICS, lole_hours: 0, lole_ci: [0, 0], resolution_floor_h: null,
    })
    expect(s).not.toMatch(/null/)
    expect(s).toMatch(/unknown resolution/i)
  })

  it('renders a non-zero LOLE with the basis-carrying unit', () => {
    expect(loleStatement(METRICS)).toBe('9.32 h/yr')
  })
})

describe('blockerMessage', () => {
  // ★ Bite: the 409 handler discards the server detail and stores 'busy'.
  it('surfaces the server detail that NAMES the blocking study', () => {
    expect(blockerMessage(httpError(409, 'a frontier study is running — wait for it to finish')))
      .toMatch(/frontier study/)
  })

  it('falls back to the transport message when there is no detail', () => {
    expect(blockerMessage(new Error('Network Error'))).toBe('Network Error')
  })
})

describe('elccShare', () => {
  it('renders a share as a percentage, and refuses a missing one', () => {
    expect(elccShare(0.78125)).toBe('78.1%')
    expect(elccShare(null)).toBeNull()
  })
})

// ── the panel ───────────────────────────────────────────────────────────────

describe('McPanel', () => {
  it('renders a finished study fetched on mount, without pressing Run', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    expect(await screen.findByTestId('mc-metrics')).toBeTruthy()
    expect(screen.getByTestId('mc-lole').textContent).toMatch(/9\.32 h\/yr/)
    expect(resultsApi.startMc).not.toHaveBeenCalled()
  })

  // ★ Bite: `ciRange` rewritten to `mean ± half-width` (same variant as the
  // pure test above, checked here at the rendered surface).
  it('renders BOTH intervals as ranges with the sample count beside them', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    const lole = await screen.findByTestId('mc-lole-ci')
    expect(lole.textContent).toMatch(/9\.11–9\.54 h/)
    expect(lole.textContent).toMatch(/n=500/)
    const eue = screen.getByTestId('mc-eue-ci')
    expect(eue.textContent).toMatch(/388\.12–436\.98 MWh/)
    expect(eue.textContent).toMatch(/n=500/)
    expect(screen.getByTestId('mc-metrics').textContent).not.toContain('±')
  })

  // ★ Bite: `loleStatement` always returns the plain value ("0 h").
  it('renders the all-clear case as a resolution-floor statement', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: { ...DONE.result!, metrics: { ...METRICS, lole_hours: 0, lole_ci: [0, 0] } },
    })
    await openPanel()
    expect((await screen.findByTestId('mc-lole')).textContent).toMatch(/<\s*0\.002 h/)
  })

  it('renders the standing warning FROM THE PAYLOAD, all three clauses', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    const w = (await screen.findByTestId('mc-warning')).textContent ?? ''
    expect(w).toMatch(/ONE weather realisation/)                  // clause 1
    expect(w).toMatch(/INDEPENDENT of one another/)               // clause 2
    expect(w).toMatch(/demand response is EXCLUDED as a resource/) // clause 3
  })

  // The warning must not be a component constant: a re-worded backend
  // constant has to reach the user without a frontend edit.
  it('renders whatever warning the payload carries, not a hardcoded string', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE, result: { ...DONE.result!, warning: 'REWORDED-BY-BACKEND' },
    })
    await openPanel()
    expect((await screen.findByTestId('mc-warning')).textContent)
      .toMatch(/REWORDED-BY-BACKEND/)
  })

  // Phase 12d: the MC result carries the same activity disclosure as the COPT.
  it('renders the activity chip from the result payload, and none when nothing is masked', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: { ...DONE.result!, activity: {
        by_period: { '2030': { inactive: ['new'], partial: [] }, '2035': { inactive: [], partial: [] } },
        note: 'The engines mask assets by build year, lifetime and the active flag, as the LP and the reserve margin do — 2030: 1 inactive (new).',
      } },
    })
    await openPanel()
    const chip = await screen.findByTestId('mc-activity-note')
    expect(chip.textContent).toBe('1 inactive in 2030')
    expect(chip.getAttribute('title')).toMatch(/1 inactive \(new\)/)
  })
  // Phase 12h disclosures (whole-branch review, M9).
  it('renders the fold chip from the result payload, and none when both lists are empty', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: { ...DONE.result!,
        folded_units: [{ name: 'nuc', folded_constant: 0.8, source: 'static' }],
        deterministic_units: ['nuc', 'hydro'] },
    })
    await openPanel()
    const chip = await screen.findByTestId('mc-fold-note')
    expect(chip.textContent).toBe('1 static CF folded · 2 includes outages')
    expect(chip.getAttribute('title')).toMatch(/nuc × 0\.8/)
    expect(chip.getAttribute('title')).toMatch(/nuc, hydro/)
    cleanup()
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE, result: { ...DONE.result!, folded_units: [], deterministic_units: [] },
    })
    await openPanel()
    await screen.findByTestId('mc-metrics')
    expect(screen.queryByTestId('mc-fold-note')).toBeNull()
  })
  it('renders the RAM provenance chip from units_provenance + ram_note', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: {
        ...DONE.result!,
        units_provenance: [
          { name: 'lib_gas', rate_source: 'carrier_default',
            library_citation: 'NERC GADS (illustrative)' },
          { name: 'typed_gas', rate_source: 'asset' },
        ],
        storage_provenance: [
          { name: 'bat', rate_source: 'carrier_default', library_citation: 'NERC' },
        ],
        ram_note: 'Rate library + provenance only — not full RAM/CMMS; planned-outage calendars deferred.',
      },
    })
    await openPanel()
    const chip = await screen.findByTestId('mc-ram-note')
    expect(chip.textContent).toBe('1 library · 1 asset · storage 1 library')
    expect(chip.getAttribute('title')).toMatch(/lib_gas: from the library \(NERC/)
    expect(chip.getAttribute('title')).toMatch(/not full RAM\/CMMS/)
  })

  it('shows no RAM chip on a pre-P7 result', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    await screen.findByTestId('mc-metrics')
    expect(screen.queryByTestId('mc-ram-note')).toBeNull()
  })

  it('shows no activity chip on a pre-phase result or a null note', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    await screen.findByTestId('mc-metrics')
    expect(screen.queryByTestId('mc-activity-note')).toBeNull()
  })

  // ★ Bite: the 409 handler shows a generic "busy" instead of the detail.
  it('names the blocker when a start is refused with 409', async () => {
    vi.mocked(resultsApi.startMc).mockRejectedValue(
      httpError(409, 'a frontier study is running — wait for it to finish'))
    const user = await openPanel()
    await user.click(screen.getByRole('button', { name: /run study/i }))
    const msg = await screen.findByTestId('mc-blocked')
    expect(msg.textContent).toMatch(/frontier study is running/)
    expect(msg.textContent).not.toMatch(/^busy$/i)
  })

  it('polls after a successful start and renders the finished study', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValueOnce(null).mockResolvedValue(DONE)
    const user = await openPanel()
    await user.click(screen.getByRole('button', { name: /run study/i }))
    await waitFor(() => expect(resultsApi.startMc).toHaveBeenCalled())
    expect((await screen.findByTestId('mc-lole')).textContent).toMatch(/9\.32/)
  })

  it('disables the Run button while a study is running', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(
      { status: 'running', result: null, error: null, started_at: 1 })
    await openPanel()
    const btn = await screen.findByRole('button', { name: /sampling/i })
    expect((btn as HTMLButtonElement).disabled).toBe(true)
  })

  it('surfaces a failed study\'s error rather than an empty panel', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      status: 'failed', result: null,
      error: 'nothing to sample: no electrical generator carries resolvable occurrence data',
      started_at: 1, finished_at: 2,
    })
    await openPanel()
    expect((await screen.findByTestId('mc-error')).textContent)
      .toMatch(/nothing to sample/)
  })

  it('shows the goal\'s draws read-only and sends none: the backend fills them', async () => {
    const user = await openPanel()
    expect(screen.queryByLabelText(/draws/i)).toBeNull()
    await waitFor(() => expect(screen.getByTestId('mc-goal-values').textContent).toBe(
      'allowed shortfall not set · first look at 500 draws, then more until it is clear whether the goal is met (without a goal: until the estimate\'s spread is under 5 %), up to 256,000'))
    expect(screen.getByTestId('mc-goal-change').textContent).toBe('Change in Scenarios & optimisation ›')
    await user.click(screen.getByRole('button', { name: /run study/i }))
    await waitFor(() => expect(resultsApi.startMc).toHaveBeenCalledWith({}))
  })

  it('"Change in Scenarios & optimisation ›" opens Solver settings › Reliability in Expert, with a way back', async () => {
    useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'results', flowReturn: null,
      solverBlockRequest: null })
    const user = await openPanel()
    await user.click(await screen.findByTestId('mc-goal-change'))
    expect(useUIStore.getState()).toMatchObject({ uiMode: 'expert', activeSlidePanel: 'simparams',
      activeSection: 'scenarios', solverBlockRequest: 'goal' })
    expect(useUIStore.getState().flowReturn).toMatchObject({ mode: 'expert', panel: 'results' })
  })
})

// ── the ELCC table ──────────────────────────────────────────────────────────

describe('McPanel ELCC table', () => {
  // ★ Bite: non-ok rows render "—" and drop the reason.
  it('renders one row per asset, with refusals carrying their reason', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    const table = await screen.findByTestId('elcc-table')
    expect(table.querySelectorAll('tbody tr').length).toBe(3)

    // status "ok" → the number and the share
    const ok = screen.getByTestId('elcc-row-CCGT-1').textContent ?? ''
    expect(ok).toMatch(/312\.5/)
    expect(ok).toMatch(/78\.1%/)

    // refusals are DATA: the reason stands where the number would be
    const unid = screen.getByTestId('elcc-row-Battery-A').textContent ?? ''
    expect(unid).toMatch(/at or below the resolution floor/)
    expect(unid).toMatch(/unidentifiable/)

    const nb = screen.getByTestId('elcc-row-Wind-North').textContent ?? ''
    expect(nb).toMatch(/does not restore the baseline LOLE/)
    expect(nb).toMatch(/not.bracketed/)
  })

  it('never leaves a refused row blank', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    await screen.findByTestId('elcc-table')
    for (const name of ['Battery-A', 'Wind-North']) {
      const cell = screen.getByTestId(`elcc-verdict-${name}`)
      expect((cell.textContent ?? '').trim().length).toBeGreaterThan(10)
    }
  })

  it('says under the credits that their baseline ranges leave rare outages out', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!,
      metrics: { ...METRICS, rare_outages: [{ name: 'grid_import' }] } } })
    await openPanel()
    expect((await screen.findByTestId('elcc-rare-outages')).textContent)
      .toBe('Rare outages are not in the baseline ranges of this table, so their upper ends can be too low.')
  })

  it('says that loads apart make the baseline too low, and nothing of rare outages', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!,
      metrics: { ...METRICS, rare_outages: [{ name: 'camp / hall', kind: 'separated parts' }] } } })
    await openPanel()
    expect((await screen.findByTestId('elcc-loads-apart')).textContent)
      .toBe('Some supply can\'t reach every load, so the baseline shortfalls of this table can be too low.')
    expect(screen.queryByTestId('elcc-rare-outages')).toBeNull()
  })

  it('says what generators that fail to start as often as the worst ones do', async () => {
    const text = 'With generators that fail to start as often as the worst ones measured, 19 h/yr are expected.'
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!,
      metrics: { ...METRICS, worst_starts: { lole_h_per_year: 19, text } } } })
    await openPanel()
    expect((await screen.findByTestId('mc-worst-starts')).textContent).toBe(text)
    expect(screen.getByTestId('elcc-worst-starts').textContent)
      .toBe('These credits use the assumed chance that a generator fails to start, not the worst one measured.')
  })

  it('shows neither line on starts where the result holds no text', async () => {
    const no = { text: { a: 1 } } as never
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!,
      metrics: { ...METRICS, worst_starts: no, starts_made: no } } })
    await openPanel()
    await screen.findByTestId('elcc-worst-starts')
    expect(screen.queryByTestId('mc-worst-starts')).toBeNull()
    expect(screen.queryByTestId('mc-starts-made')).toBeNull()
  })

  it('says how often each generator starts', async () => {
    const text = 'Starts a year in this simulation: “diesel” 320.'
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!,
      metrics: { ...METRICS, starts_made: { per_year: { diesel: 320 }, text } } } })
    await openPanel()
    expect((await screen.findByTestId('mc-starts-made')).textContent).toBe(text)
  })

  it('states that credits do not add up', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    expect((await screen.findByTestId('elcc-non-additivity')).textContent)
      .toMatch(/marginal.*last-in|last-in.*marginal/i)
  })
})

// ── walkthrough asset-investment 01, 07: the goal verdict, sizes ──────────

describe('withConditions', () => {
  const taken = ', if the 40 MW of “gas” are one unit (assumed)'
  it('goes on after a clause and stands on the goal after whole sentences', () => {
    expect(withConditions('Target met: at or under the 3 h/yr goal', taken, 3))
      .toBe(`Target met: at or under the 3 h/yr goal${taken}`)
    expect(withConditions('Not decided: it depends. Do this.', taken, 3))
      .toBe(`Not decided: it depends. Do this. Goal: 3 h a year${taken}.`)
    expect(withConditions('Not decided: it depends.', '', 3)).toBe('Not decided: it depends.')
  })
})

describe('mcGoalText', () => {
  const g = { target_lole_h: 3, target_source: 'stored' as const, confident: true,
    settle_draws: null, settle_reason: null }
  it('says that only one of the two battery results meets the goal, never "at or under"', () => {
    const settle_reason = "the goal is met by only one of the two results, with and without the batteries' help"
    expect(mcGoalText({ ...g, verdict: 'not_confident', confident: false, settle_reason, undecided_by_battery: true }))
      .toBe(`Reliability goal not decided: ${settle_reason}.`)
  })
  it('says that the goal depends on how full the storage starts, never "at or under"', () => {
    const settle_reason = 'with empty storage at the start the goal is missed, with full storage it is met, and the repair time of “big” is too long to tell which is right'
    expect(mcGoalText({ ...g, verdict: 'not_confident', confident: false, settle_reason, undecided_by_start: true }))
      .toBe(`Reliability goal not decided: ${settle_reason}.`)
  })
  it('names the verdict against the goal in the loops\' words', () => {
    expect(mcGoalText({ ...g, verdict: 'pass' })).toBe('Reliability goal reached: at or under the 3 h/yr goal')
    expect(mcGoalText({ ...g, verdict: 'miss' })).toBe('Reliability goal not reached: above the 3 h/yr goal')
    expect(mcGoalText({ ...g, verdict: 'miss', store_order: 'with the fullest battery used first; another order can give fewer hours short' }))
      .toBe('Reliability goal not reached: above the 3 h/yr goal, with the fullest battery used first; another order can give fewer hours short')
    const late = { period: '2035', years: 5, lole_h_per_year: 4, lole_ci_h_per_year: [3.5, null] as [number, null], verdict: 'miss' as const }
    expect(mcGoalText({ ...g, verdict: 'miss', stages: [late], worst_stage: late, store_order: 'with the fullest battery used first' }))
      .toBe('Reliability goal not reached in 2035: 4 h/yr, with the fullest battery used first. The goal is 3 h/yr in every period.')
    expect(mcGoalText({ ...g, verdict: 'not_confident', confident: false, settle_draws: 4200 }))
      .toBe('Reliability goal not decided: at or under the 3 h/yr goal, but not by enough to call it a pass; '
        + 'about 4,200 draws would settle it')
    expect(mcGoalText({ ...g, verdict: 'not_confident', confident: false, settle_reason: 'Too small.', withheld: 'Too small.' }))
      .toBe('Reliability goal not decided: at or under the 3 h/yr goal, but not a pass. Too small.')
    // A plan with several periods names the same reason, and more draws would not settle it.
    const low = { ...late, lole_h_per_year: 1, verdict: 'not_confident' as const }
    expect(mcGoalText({ ...g, verdict: 'not_confident', confident: false, stages: [low], worst_stage: low, settle_draws: 4200, withheld: 'Too small.' }))
      .toBe('Reliability goal not decided in 2035: 1 h/yr, but not a pass. Too small. The goal is 3 h/yr in every period.')
    // A goal nobody set: the same words; the panel marks it with the chip.
    expect(mcGoalText({ ...g, verdict: 'miss', target_source: 'default' }))
      .toBe('Reliability goal not reached: above the 3 h/yr goal')
  })
})

describe('drawsNote', () => {
  const m = { n_samples: 4000, converged: false } as never as McMetrics
  const g = { target_lole_h: 3, target_source: 'stored' as const, verdict: 'miss' as const, confident: false,
    settle_draws: null, settle_reason: null, range_h: [5, null] as [number, null] }
  it('says what ended the drawing, once', () => {
    expect(drawsNote({ ...m, converged: true, precise: true })).toBeNull()
    expect(drawsNote({ ...m, precise: false })).toBe('The figure is less precise than asked: 4,000 draws are the most there are')
    expect(drawsNote({ ...m, precise: false, stopped: true })).toBe('Stopped after 4,000 draws')
    expect(drawsNote(m, { ...g, stopped: true })).toBe('Stopped after 4,000 draws')
    // The goal's own words say it already.
    expect(drawsNote(m, { ...g, verdict: 'not_confident', undecided: 'Reliability goal not decided: stopped', stopped: true })).toBeNull()
    expect(drawsNote(m, g)).toBeNull()
  })
  it('keeps the old words for a run from before', () => {
    expect(drawsNote(m)).toContain('draw cap reached')
    expect(drawsNote(m, { ...g, range_h: undefined })).toContain('draw cap reached')
  })
})

describe('elccSize', () => {
  it('says a vre figure is its peak and puts the installed MW beside it', () => {
    // A solve's size is what the solve chose, not something installed (GK B3 (3) 2).
    expect(elccSize({ kind: 'vre', nameplate_mw: 4.85 }, { mw: 6, basis: 'p_nom_opt' }))
      .toBe('6 MW sized by the last solve · 4.85 MW peak')
    expect(elccSize({ kind: 'vre', nameplate_mw: 4.85 }, { mw: 6, basis: 'p_nom' }))
      .toBe('6 MW installed · 4.85 MW peak')
    expect(elccSize({ kind: 'vre', nameplate_mw: 4.85 })).toBe('4.85 MW peak')
    expect(elccSize({ kind: 'generator', nameplate_mw: 60 }, { mw: 99, basis: 'p_nom' })).toBe('60 MW')
  })
  it('says a sizable unit no solve built is not built, and drops a size it cannot read (GK A 30 A6)', () => {
    expect(elccSize({ kind: 'vre', nameplate_mw: 0 }, { mw: 0, basis: 'not_built' }))
      .toBe('not built by the solve · 0 MW peak')
    expect(elccSize({ kind: 'vre', nameplate_mw: 4.85 }, { mw: null, basis: 'p_nom' })).toBe('4.85 MW peak')
    expect(elccShareBase('vre')).toBe('of peak')
    expect(elccShareBase('storage_unit')).toBe('of nameplate')
  })
})

describe('McPanel goal verdict', () => {
  it('shows the run\'s verdict against the goal and the installed wind size', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: {
        ...DONE.result!,
        goal: { target_lole_h: 3, target_source: 'default', verdict: 'miss', confident: false,
          settle_draws: null, settle_reason: null },
        elcc_installed: { 'Wind-North': { mw: 6, basis: 'p_nom' } },
      },
    })
    await openPanel()
    expect((await screen.findByTestId('mc-goal-verdict')).textContent)
      .toMatch(/^Reliability goal not reached: above the 3 h\/yr goal Assumed/)
    // The shared AssumedChip, its source as visible words (UX 2).
    expect(screen.getByTestId('mc-goal-assumed').dataset.state).toBe('assumed')
    expect(screen.getByTestId('mc-goal-assumed-source').textContent).toBe('site type default')
    expect(screen.getByTestId('mc-fleet-note').textContent).toBe(
      'Samples the network as it stands: an asset a solve sizes counts at the last solve\'s size, '
      + 'and as 0 MW until a solve builds it; the Guided verdict uses the sized design.')
    expect(screen.getByTestId('elcc-size-Wind-North').textContent).toMatch(/6 MW installed · .* MW peak/)
  })

  it('assumed failure data: the server\'s sentence with the goal, the figure and what is left out', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: {
        ...DONE.result!,
        goal: { target_lole_h: 3, target_source: 'stored', verdict: 'not_confident', confident: false,
          settle_draws: null, settle_reason: 'it depends on assumed failure data' },
        assumed_ranges: { text: 'Reliability goal not decided. It depends on “Mill 1”.', figure: '1 h a year in the good case, 9 in the bad case',
          notes: ['A note.'] },
        no_failure_data: { names: ['Solar'], text: '“Solar” has no failure data.' },
      },
    })
    await openPanel()
    expect((await screen.findByTestId('mc-goal-verdict')).textContent)
      .toBe('Reliability goal not decided. It depends on “Mill 1”. Goal: 3 h a year.')
    expect(screen.getByTestId('mc-assumed-figure').textContent)
      .toBe('Shortfall: 1 h a year in the good case, 9 in the bad case.')
    expect(screen.getByTestId('mc-assumed-data').textContent).toBe('“Solar” has no failure data.A note.')
  })

  it('a branch without a second way stands under the verdict (E4-13)', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: {
        ...DONE.result!,
        goal: { target_lole_h: 3, target_source: 'stored', verdict: 'pass', confident: true,
          settle_draws: null, settle_reason: null, feeds_note: 'The goal is met even with “t1” out.' },
      },
    })
    await openPanel()
    const note = await screen.findByTestId('mc-feeds-note')
    expect(note.textContent).toBe('The goal is met even with “t1” out.')
    // Right under the verdict, before what the run samples.
    expect(note.previousElementSibling).toBe(screen.getByTestId('mc-goal-verdict'))
    expect(note.nextElementSibling).toBe(screen.getByTestId('mc-fleet-note'))
  })

  it('supply without failure data holds the goal back: said once, as the verdict', async () => {
    const text = 'Reliability goal not decided. The goal is reached if “Solar” never fails, but it has no failure data.'
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: {
        ...DONE.result!,
        goal: { target_lole_h: 3, target_source: 'stored', verdict: 'not_confident', confident: false,
          settle_draws: null, settle_reason: 'some supply has no failure data' },
        no_failure_data: { names: ['Solar'], text, holds: true },
      },
    })
    await openPanel()
    expect((await screen.findByTestId('mc-goal-verdict')).textContent).toBe(`${text} Goal: 3 h a year.`)
    expect(screen.queryByTestId('mc-assumed-data')).toBeNull()
  })

  it('a finished run states its own draws, not the defaults (GK B3 (3) 3)', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE,
      result: { ...DONE.result!, draws: { first_batch: 400, max: 1600, cov_target: 0.025 } },
    })
    await openPanel()
    await waitFor(() => expect(screen.getByTestId('mc-goal-values').textContent).toBe(
      'allowed shortfall not set · MC draws 400 first, then more until the estimate\'s spread is under 2.5 %, up to 1,600'))
  })

  it('an undecided run says why in the study\'s words, a missed one has no upper end (E4-32)', async () => {
    const goal = { target_lole_h: 3, target_source: 'stored' as const, confident: false, settle_draws: null, settle_reason: null }
    expect(mcGoalText({ ...goal, verdict: 'not_confident', undecided: 'Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.' })).toBe('Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.')
    expect(ciRange([12, null], 'h/yr')).toBe('above 12 h/yr')
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...DONE.result!, elcc_draws: 2000 } })
    await openPanel()
    expect((await screen.findByTestId('elcc-own-run')).textContent).toMatch(/a simulation of its own, with 2,000 draws/)
  })

  it('shows where the drawing stands while it runs', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ status: 'running', result: null, error: null,
      drawing: { draws: 4000, expected_draws: 16000, limit_draws: 256000, seconds_left: 40, seconds_left_at_most: 700 } })
    await openPanel()
    expect((await screen.findByTestId('mc-drawing')).textContent).toMatch(/4,000 draws so far.*decided at 16,000/)
  })

  it('shows no verdict when no goal applies', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    await screen.findByTestId('elcc-table')
    expect(screen.queryByTestId('mc-goal-verdict')).toBeNull()
    expect(screen.queryByTestId('mc-fleet-note')).toBeNull()
  })
})

// ── the cross-engine comparison table ───────────────────────────────────────

describe('EngineComparison', () => {
  it('has one row per engine even when none has run', async () => {
    await openPanel()
    const t = await screen.findByTestId('engine-comparison')
    expect(t).toBeTruthy()
    for (const e of ['lp_proxy', 'copt', 'mc']) {
      expect(screen.getByTestId(`cmp-row-${e}`)).toBeTruthy()
    }
  })

  it('renders an em-dash titled "not run" for an engine with no result', async () => {
    vi.mocked(resultsApi.getAdequacy).mockResolvedValue(ADEQUACY as never)
    await openPanel()
    const cell = await screen.findByTestId('cmp-value-mc')
    expect(cell.textContent).toContain('—')
    expect(cell.getAttribute('title')).toMatch(/not run/i)
  })

  it('renders each engine\'s own metric when that engine has produced one', async () => {
    vi.mocked(resultsApi.getAdequacy).mockResolvedValue(ADEQUACY as never)
    vi.mocked(resultsApi.getCopt).mockResolvedValue(COPT as never)
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    expect((await screen.findByTestId('cmp-value-lp_proxy')).textContent).toMatch(/12\.3/)
    expect(screen.getByTestId('cmp-value-copt').textContent).toMatch(/1080/)
    const mc = screen.getByTestId('cmp-value-mc').textContent ?? ''
    expect(mc).toMatch(/412\.55/)
    expect(mc).toMatch(/388\.12–436\.98/)   // the +CI column requirement
  })

  it('reads a plan over several years per year in the COPT row and the simulated one', async () => {
    const over = (r: object, lole: number, extra = {}) => ({ ...r, metrics: { ...(r as { metrics: object }).metrics,
      time_basis: 'hours_per_horizon', horizon_years: 4, eue_mwh: 1200, lole_hours: lole, ...extra } })
    vi.mocked(resultsApi.getCopt).mockResolvedValue(over(COPT, 50) as never)
    const mc = (lole: number, extra: object) => ({ ...DONE, result: over(DONE.result!, lole, extra) }) as never
    vi.mocked(resultsApi.getMc).mockResolvedValue(mc(40, { eue_ci: [1000, 1400], lole_ci: [36, 44] }))
    await openPanel()
    await screen.findByText(/300 MWh\/yr on average.*storage not counted/)
    expect(screen.getByTestId('cmp-value-copt').textContent).toBe('EUE 300 MWh/yr on average (1,200 MWh over 4 years)'
      + ' · LOLE 12.5 h/yr on average (50 h over 4 years), storage not counted')
    expect(screen.getByTestId('cmp-value-mc').textContent).toContain('EUE 300 MWh/yr on average (1,200 MWh over 4 years)'
      + ', 95% CI 250–350 MWh/yr · LOLE 10 h/yr on average (40 h over 4 years), 95% CI 9–11 h/yr')
    cleanup()
    // With a goal the hours carry the range that decided it; a missed goal's is open at the top.
    const goal = { ...DONE.result!.goal, target_lole_h: 3, verdict: 'miss', range_h: [36, null] }
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: { ...over(DONE.result!, 40, { lole_ci: [36, null] }), goal } } as never)
    await openPanel()
    await screen.findByText(/300 MWh\/yr on average.*storage not counted/)
    expect(screen.getByTestId('cmp-value-mc').textContent).toContain('(40 h over 4 years), range above 9 h/yr')
    expect(screen.getByTestId('mc-lole-ci').textContent).toContain('Range above 36 h')
    cleanup()
    // No hour short in any draw: below what the draws can resolve, never 0.
    vi.mocked(resultsApi.getMc).mockResolvedValue(mc(0, { resolution_floor_h: 2, eue_ci: null, lole_ci: null }))
    await openPanel()
    await screen.findByText(/300 MWh\/yr on average.*storage not counted/)
    expect(screen.getByTestId('cmp-value-mc').textContent).toContain('LOLE < 0.5 h/yr on average (< 2 h over 4 years)')
  })

  // ★ Bite: the header tooltip is emptied (title dropped), so the table reads
  // as three unrelated numbers — apples to oranges.
  it('states the metric alignment in the header tooltip', async () => {
    await openPanel()
    const th = await screen.findByTestId('cmp-metric-header')
    const tip = th.getAttribute('title') ?? ''
    expect(tip).toMatch(/ENS[\s\S]*EUE/)
    expect(tip).toMatch(/shed-hours[\s\S]*LOLE/)
  })

  it('renders the COPT storage cell as a STRUCTURAL dash, not a "no"', async () => {
    await openPanel()
    const cell = await screen.findByTestId('cmp-storage-copt')
    expect(cell.textContent).toContain('—')
    expect(cell.textContent?.toLowerCase()).not.toContain('no')
    expect(cell.getAttribute('title')).toMatch(/convolution/i)
    expect(cell.getAttribute('title')).toMatch(/storage/i)
  })

  it('marks the MC and the LP proxy as storage-aware', async () => {
    await openPanel()
    expect((await screen.findByTestId('cmp-storage-mc')).textContent?.toLowerCase())
      .toMatch(/yes/)
    expect(screen.getByTestId('cmp-storage-lp_proxy').textContent?.toLowerCase())
      .toMatch(/yes/)
  })

  it('records that only the LP proxy sees DSR as a resource', async () => {
    await openPanel()
    expect((await screen.findByTestId('cmp-dsr-lp_proxy')).textContent?.toLowerCase())
      .toMatch(/yes/)
    expect(screen.getByTestId('cmp-dsr-mc').textContent?.toLowerCase()).toMatch(/no/)
    expect(screen.getByTestId('cmp-dsr-copt').textContent?.toLowerCase()).toMatch(/no/)
  })

  it('names each engine\'s foresight and time basis', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    expect((await screen.findByTestId('cmp-foresight-lp_proxy')).textContent)
      .toMatch(/perfect/i)
    expect(screen.getByTestId('cmp-foresight-mc').textContent).toMatch(/none|chronolog/i)
    expect(screen.getByTestId('cmp-basis-mc').textContent).toMatch(/hours_per_year|h\/yr/)
  })
})

// ── the ELCC asset picker ───────────────────────────────────────────────────
//
// The gap this closes: the panel above renders an ELCC table, but until the
// picker landed `elcc_assets` was API-only — a user could read a credit table
// they had no way to ask for. Requesting one meant knowing an asset's name AND
// its ELCC kind, and the kind is a property of the OCCURRENCE DATA (an
// outage-bearing "generator" vs a must-take "vre"), not of anything the
// network editor shows.

describe('capMessage', () => {
  // ★ Bite: the component hardcodes 10 as the cap instead of reading
  // `max_assets` off the payload.
  it('names the cap it was given, whatever the backend chose', () => {
    expect(capMessage(2)).toMatch(/\b2\b/)
    expect(capMessage(2)).not.toMatch(/10/)
    expect(capMessage(4)).toMatch(/\b4\b/)
  })
})

describe('McPanel ELCC picker', () => {
  it('fetches the candidates when the panel is opened and lists each one', async () => {
    await openPanel()
    await waitFor(() => expect(resultsApi.getElccCandidates).toHaveBeenCalled())
    const picker = await screen.findByTestId('elcc-picker')
    const text = picker.textContent ?? ''
    // Every row says name · kind · nameplate, so the kind distinction the
    // request needs is visible rather than guessed.
    expect(text).toMatch(/Wind-North/)
    expect(text).toMatch(/vre/)
    expect(text).toMatch(/160/)
    expect(text).toMatch(/CCGT-1/)
    expect(text).toMatch(/generator/)
    expect(text).toMatch(/Battery-A/)
    expect(text).toMatch(/storage_unit/)
    expect(text).toMatch(/50/)
  })

  // ★ Bite: send `elcc_assets` as bare names (`['Wind-North', …]`) instead of
  // {kind, name} pairs.
  //
  // The name alone is NOT the asset: kind decides the removal semantics
  // (exclude a sampled unit by position / drop a store from dispatch / un-net
  // a must-take profile) and hence which list the backend's `_resolve` scans.
  // A bare name is a 422 at best and, for a name that exists in two roles, the
  // wrong credit at worst.
  it('sends the selected assets as {kind, name} pairs', async () => {
    const user = await openPanel()
    await screen.findByTestId('elcc-picker')
    await user.click(screen.getByTestId('elcc-candidate-Wind-North'))
    await user.click(screen.getByTestId('elcc-candidate-Battery-A'))
    await user.click(screen.getByRole('button', { name: /run study/i }))
    await waitFor(() => expect(resultsApi.startMc).toHaveBeenCalledWith({
      elcc_assets: [
        { kind: 'vre', name: 'Wind-North' },
        { kind: 'storage_unit', name: 'Battery-A' },
      ],
    }))
  })

  // ★ Bite: hardcode 10 as the cap instead of reading `max_assets`.
  //
  // The cap is a PRODUCT decision that lives in services/adequacy/elcc.py
  // (MAX_ELCC_ASSETS) and the endpoint ships it in the payload for exactly
  // this reason. A frontend copy of it drifts the day the backend re-tunes the
  // budget, and the drift is silent in the permissive direction: the picker
  // lets a user tick ten assets and the POST comes back 422.
  it('stops selection at the cap the PAYLOAD names, and says so', async () => {
    vi.mocked(resultsApi.getElccCandidates).mockResolvedValue(
      { ...CANDIDATES, max_assets: 2 })
    const user = await openPanel()
    await screen.findByTestId('elcc-picker')
    await user.click(screen.getByTestId('elcc-candidate-Wind-North'))
    await user.click(screen.getByTestId('elcc-candidate-CCGT-1'))

    const third = await screen.findByTestId('elcc-candidate-Battery-A')
    expect((third as HTMLInputElement).disabled).toBe(true)
    // …and the two that ARE selected stay clickable, or the user cannot
    // change their mind without reloading.
    expect((screen.getByTestId('elcc-candidate-Wind-North') as HTMLInputElement)
      .disabled).toBe(false)

    const msg = (await screen.findByTestId('elcc-cap-message')).textContent ?? ''
    expect(msg).toMatch(/\b2\b/)
    expect(msg).not.toMatch(/10/)
  })

  // ★ Bite: render nothing when the candidates list is empty.
  //
  // An empty list is an ANSWER — the backend serves 200 with `[]`, never 204 —
  // and the reason is actionable: occurrence data is what makes a generator
  // sampleable, and a user who has not entered any can go and enter it. A bare
  // empty box reads as a broken panel.
  it('explains an empty candidates list rather than rendering an empty box', async () => {
    vi.mocked(resultsApi.getElccCandidates).mockResolvedValue(
      { assets: [], max_assets: 10 })
    await openPanel()
    const line = await screen.findByTestId('elcc-no-candidates')
    expect(line.textContent).toMatch(/no eligible assets/i)
    expect(line.textContent).toMatch(/outage data/i)
    expect((line.textContent ?? '').length).toBeGreaterThan(40)
    expect(screen.queryByTestId('elcc-candidate-Wind-North')).toBeNull()
  })

  // A bare default run must stay bare: `elcc_assets: []` is not the same
  // request as no key at all — the backend's default is "no ELCC study", and
  // sending an empty list documents an intent the user never expressed.
  it('sends no elcc_assets key at all when nothing is selected', async () => {
    const user = await openPanel()
    await screen.findByTestId('elcc-picker')
    await user.click(screen.getByRole('button', { name: /run study/i }))
    await waitFor(() => expect(resultsApi.startMc).toHaveBeenCalled())
    const body = vi.mocked(resultsApi.startMc).mock.calls[0][0] as Record<string, unknown>
    expect(Object.prototype.hasOwnProperty.call(body, 'elcc_assets')).toBe(false)
    expect(body).toEqual({})
  })
})


// ── Phase 12c: the portfolio block ──────────────────────────────────────────

describe('McPanel portfolio credit', () => {
  // ★ Bite: send `elcc_portfolio: false` (or the key) on an untouched run —
  // the existing "sends the typed draw count" test pins the bare body.
  it('sends elcc_portfolio only when the toggle is ticked', async () => {
    const user = await openPanel()
    await user.click(await screen.findByTestId('elcc-portfolio-toggle'))
    await user.click(screen.getByRole('button', { name: /run study/i }))
    await waitFor(() => expect(resultsApi.startMc).toHaveBeenCalledWith(
      expect.objectContaining({ elcc_portfolio: true })))
  })

  // ★ Bite: render a ratio, or drop the null credit to a blank cell.
  it('renders one row per period with three MW figures and no ratio', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(withPortfolio(PORTFOLIO_OK))
    await openPanel()
    const table = await screen.findByTestId('elcc-portfolio-table')
    expect(table).toBeTruthy()
    const row = screen.getByTestId('elcc-portfolio-row-2030').textContent ?? ''
    expect(row).toMatch(/280 MW/)
    expect(row).toMatch(/130\.25 MW/)
    expect(row).toMatch(/171\.5 MW/)
    expect(row).toMatch(/88\.25 MW/)
    expect(row).not.toMatch(/ratio|corrected|true credit/i)
    const noop = screen.getByTestId('elcc-portfolio-row-2035').textContent ?? ''
    expect(noop).toMatch(/no contribution/)
    expect(noop).toMatch(/available nowhere/)
    // the null net credit is an em dash IN ITS CELL — the reason separator
    // in the verdict cell also carries one, which is why the cell is targeted
    expect(screen.getByTestId('elcc-portfolio-net-2035').textContent).toBe('—')
    expect(screen.getByTestId('elcc-portfolio-gross-2035').textContent).toBe('0 MW')
    const pop = screen.getByTestId('elcc-portfolio-population').textContent ?? ''
    expect(pop).toMatch(/2 members: Wind-North, Hydro-1/)
    expect(pop).toMatch(/unbuilt, not priced: Solar-Unbuilt/)
    expect(screen.queryByTestId('elcc-portfolio-status')).toBeNull()
    expect(screen.getByTestId('elcc-portfolio-standards').textContent).toMatch(
      /Two standards, neither a correction of the other/)
  })

  // ★ Bite: render a refusal as an empty block.
  it('renders a refusal with the engine\'s reason and no table', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(withPortfolio(PORTFOLIO_REFUSED))
    await openPanel()
    const status = await screen.findByTestId('elcc-portfolio-status')
    expect(status.textContent).toMatch(/disagree about who is present/)
    expect(status.textContent).toMatch(/wind has no margin row in 2030/)
    expect(screen.queryByTestId('elcc-portfolio-table')).toBeNull()
  })

  it('renders nothing for a study that did not ask for the portfolio', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    await openPanel()
    await screen.findByTestId('elcc-table')
    expect(screen.queryByTestId('elcc-portfolio')).toBeNull()
  })
})


// ── Phase 12e: the abort, and what a stopped study says on screen ──────────
//
// Shipped-code review, finding 14: the three abort buttons and the two states
// they produce (`status: "aborted"`, and a truncated portfolio block) had no
// frontend test at all. The engine work is worth nothing if the panel renders
// a stopped study as a finished one.

describe('McPanel — aborting a run', () => {
  // ★ Bite: drop the `running &&` guard so the button is always mounted, or
  // wire `onClick` to `run.mutate`. Either way this fails.
  it('offers Abort only while the study is running, and calls the abort route', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    const first = renderPanel()
    await userEvent.setup().click(await screen.findByTestId('mc-toggle'))
    await screen.findByTestId('elcc-table')
    expect(screen.queryByTestId('mc-abort')).toBeNull()
    first.unmount()
    cleanup()

    vi.mocked(resultsApi.getMc).mockResolvedValue(
      { ...DONE, status: 'running', result: null })
    vi.mocked(resultsApi.abortMc).mockResolvedValue(undefined as never)
    const user = await openPanel()
    await user.click(await screen.findByTestId('mc-abort'))
    await waitFor(() => expect(resultsApi.abortMc).toHaveBeenCalledTimes(1))
  })

  it('says why a finished study states no hours, and not as an error', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, result: null, not_decided: 'Reliability goal not decided: a reason.' })
    await openPanel()
    const note = await screen.findByTestId('mc-not-decided')
    expect(note.textContent).toBe('Reliability goal not decided: a reason.')
    expect(screen.queryByTestId('mc-error')).toBeNull()
  })

  // ★ Bite: render nothing for `status: "aborted"`. A stopped study then looks
  // exactly like a finished one — same metrics, same table — and the ELCC rows
  // that never ran read as absent-because-nothing-to-say rather than
  // absent-because-never-priced.
  it('says a stopped study is stopped, and says it only then', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(DONE)
    const first = renderPanel()
    await userEvent.setup().click(await screen.findByTestId('mc-toggle'))
    await screen.findByTestId('elcc-table')
    expect(screen.queryByTestId('mc-aborted')).toBeNull()
    first.unmount()
    cleanup()

    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, status: 'aborted' })
    await openPanel()
    const note = (await screen.findByTestId('mc-aborted')).textContent ?? ''
    expect(note).toMatch(/stopped/i)
    expect(note).toMatch(/absent, not zero/i)
  })

  it('says a study stopped in its first batch has no result', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(
      { ...DONE, status: 'aborted', result: null, error: 'stopped' })
    await openPanel()
    expect((await screen.findByTestId('mc-aborted')).textContent)
      .toBe('Stopped before the first batch of draws finished, so there is no result.')
    expect(screen.queryByTestId('mc-error')).toBeNull()
  })

  // ★ Bite: render nothing for `truncated`. It is a BOOLEAN beside the status,
  // so an `ok` block can be truncated — and a short `periods` list with no note
  // reads as a fleet that simply has fewer periods.
  it('says a truncated portfolio block was cut short, not that it has fewer periods', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue(withPortfolio(PORTFOLIO_OK))
    const first = renderPanel()
    await userEvent.setup().click(await screen.findByTestId('mc-toggle'))
    await screen.findByTestId('elcc-portfolio')
    expect(screen.queryByTestId('elcc-portfolio-truncated')).toBeNull()
    first.unmount()
    cleanup()

    vi.mocked(resultsApi.getMc).mockResolvedValue(
      withPortfolio({ ...PORTFOLIO_OK, truncated: true,
                      periods: [PORTFOLIO_OK.periods[0]] }))
    await openPanel()
    // `status` is still `ok`, so nothing but the truncation flag can say this.
    expect(screen.queryByTestId('elcc-portfolio-status')).toBeNull()
    const note = (await screen.findByTestId('elcc-portfolio-truncated')).textContent ?? ''
    expect(note).toMatch(/stopped before every period was priced/i)
    expect(note).toMatch(/never evaluated, not evaluated at zero/i)
  })
})

describe('McPanel — edited since the study (LC-41)', () => {
  afterEach(() => { cleanup() })

  it.each([
    [true, true],
    [false, false],
    [null, false],
    [undefined, false],
  ])('edited_since_study %s -> banner shown: %s', async (flag, shown) => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, edited_since_study: flag } as never)
    renderPanel()
    await screen.findByTestId('mc-panel')
    await waitFor(() => expect(vi.mocked(resultsApi.getMc)).toHaveBeenCalled())
    if (shown) {
      expect((await screen.findByTestId('mc-edited')).textContent).toBe(EDITED_TEXT)
    } else {
      expect(screen.queryByTestId('mc-edited')).toBeNull()
    }
  })

  // dc-expert 02: the backend's sentence takes the line's place, never beside it.
  it.each([
    ['other', true, 'Sequential MC (earlier state)', true],
    ['unknown', false, 'Sequential MC (state not recorded)', false],
    ['unknown', true, 'Sequential MC (state not recorded)', true],
  ] as const)('a run of another solve (%s, edited %s) says so and is not aligned with the COPT',
    async (solve_match, edited, label, amber) => {
      vi.mocked(resultsApi.getMc).mockResolvedValue({
        ...DONE, edited_since_study: edited, solve_match, solve_note: 'The backend sentence.' } as never)
      vi.mocked(resultsApi.getCopt).mockResolvedValue(COPT as never)
      await openPanel()
      const notice = await screen.findByText('The backend sentence.')
      expect(notice.dataset.testid).toBe('mc-edited')
      expect(notice.className.includes('text-warn')).toBe(amber)
      expect(screen.queryByText(EDITED_TEXT)).toBeNull()
      expect(screen.getByTestId('cmp-row-mc').textContent).toContain(label)
      for (const id of ['cmp-metric-header', 'cmp-value-header', 'cmp-metric-lp_proxy', 'cmp-metric-copt',
        'cmp-metric-mc']) {
        expect(screen.getByTestId(id).getAttribute('title')).toBeNull()
      }
    })

  // UX (59): the sentence compares two results, so it waits for both.
  it.each([
    ['no COPT result, another solve', null, DONE.result, true, 'The stale sentence.'],
    ['no COPT result, edited, no other solve', null, DONE.result, true, undefined],
    ['no COPT result, not edited', null, DONE.result, false, undefined],
    ['no Monte Carlo figures', COPT, null, true, 'The stale sentence.'],
  ] as const)('%s: never the comparison sentence', async (_, copt, result, edited, stale_note) => {
    vi.mocked(resultsApi.getCopt).mockResolvedValue(copt as never)
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE, result, edited_since_study: edited, solve_match: stale_note ? 'other' : 'unknown', solve_note: 'The backend sentence.', stale_note } as never)
    await openPanel()
    await waitFor(() => expect(screen.getByTestId('cmp-value-copt').textContent === '—').toBe(copt === null))
    await waitFor(() => expect(screen.getByTestId('cmp-row-mc').textContent).toContain(stale_note ? '(earlier state)' : '(state not recorded)'))
    expect(screen.queryByTestId('mc-edited')?.textContent).toBe(stale_note ?? (edited ? EDITED_TEXT : undefined))
    expect(screen.queryByText('The backend sentence.')).toBeNull()
  })

  it('a run that is out of date for its own reason says that reason, not the solve sentence', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE, edited_since_study: true, out_of_date_note: 'The server reason.',
      solve_match: 'unknown', solve_note: 'The backend sentence.' } as never)
    vi.mocked(resultsApi.getCopt).mockResolvedValue(COPT as never)
    await openPanel()
    await waitFor(() => expect(screen.getByTestId('cmp-row-mc').textContent).toContain('(state not recorded)'))
    await waitFor(() => expect(screen.getByTestId('mc-edited').textContent).toBe('Out of date: The server reason.'))
    expect(screen.queryByText('The backend sentence.')).toBeNull()
  })

  // Nor beside the "earlier state" sentence: the study may have run again since that run.
  it.each([[null, undefined, true], [COPT, undefined, false], [null, 'Run it again.', false]])('names what the run leaves out only when nothing above does (%#)',
    async (copt, stale_note, shown) => {
      vi.mocked(resultsApi.getCopt).mockResolvedValue(copt as never)
      vi.mocked(resultsApi.getMc).mockResolvedValue({
        ...DONE, stale_note, left_out: { state: 'not_loaded', units: [], text: 'Units may be missing.' } } as never)
      await openPanel()
      await waitFor(() => expect(screen.getByTestId('cmp-value-copt').textContent === '—').toBe(copt === null))
      await waitFor(() => expect(screen.getByTestId('cmp-value-mc').textContent).toMatch(/EUE/))
      expect(screen.queryByTestId('mc-left-out')?.textContent).toBe(shown ? 'Units may be missing.' : undefined)
    })

  it('a run of the solve shown is named and aligned as before', async () => {
    vi.mocked(resultsApi.getMc).mockResolvedValue({ ...DONE, edited_since_study: false } as never)
    await openPanel()
    expect((await screen.findByTestId('cmp-row-mc')).textContent).toMatch(/^Sequential MCEUE/)
    expect(screen.queryByTestId('mc-edited')).toBeNull()
    expect(screen.getByTestId('cmp-metric-header').getAttribute('title')).toMatch(/apples to oranges/)
  })
})


describe('McPanel: a site side that was assumed (E4-14)', () => {
  it('stands beside the goal verdict and under the figure', async () => {
    const row = {
      link: 'tie', site_bus: 'hub', grid_bus: 'grid', site_mark: 'hub', grid_mark: 'grid', site_critical: [], grid_critical: [], hub_study_differs: false,
      text: 'This figure takes “hub” as the site.',
    }
    vi.mocked(resultsApi.getMc).mockResolvedValue({
      ...DONE, result: { ...DONE.result, metrics: { ...METRICS, site_assumed: [row] },
        goal: { target_lole_h: 3, verdict: 'miss', settle_draws: null, target_source: 'stored' } } } as never)
    await openPanel()
    expect((await screen.findByTestId('mc-goal-verdict')).textContent)
      .toBe('Reliability goal not reached: above the 3 h/yr goal, with “hub” taken as the site')
    expect(screen.getByTestId('site-assumed').textContent).toContain(row.text)
  })
})
