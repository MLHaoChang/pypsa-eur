// The Results → Adequacy tab (plan v2 §3, the recorded IA split [S13]).
//
// ★ THE MOUNT INVARIANT MOVED HERE. It used to live on LostLoadTab
// ("mounts the MC panel in the no-lost-load branch" / "…in the data branch
// too") and encoded the lesson that a reliable system is EXACTLY where the
// adequacy surfaces must still render: the tab whose early return fired on
// zero lost load was hiding the studies precisely when the plan had
// succeeded. The surfaces have moved, so the invariant moves with them — and
// it is stronger here, because this tab has NO early return at all.
//
// ★ Bite for the whole block: add any early return to AdequacyTab.tsx gated on
// the adequacy report (or on a solve existing) — the no-data tests below go
// red while the data tests stay green, which is the exact regression.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi, simulationApi } from '../../api/simulation'
import AdequacyTab from './AdequacyTab'
import { CORRECTED_REASON } from '../../utils/correctedStudy'
import { studyVerdictLine } from './studyVerdict'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getAdequacy: vi.fn(), getCopt: vi.fn(),
      getFrontier: vi.fn(), startFrontier: vi.fn(),
      getMc: vi.fn(), startMc: vi.fn(), getElccCandidates: vi.fn(),
      getCouplingLoop: vi.fn(), startCouplingLoop: vi.fn(),
      abortCouplingLoop: vi.fn(), getReserveMargin: vi.fn(),
      getMarginLoop: vi.fn(), startMarginLoop: vi.fn(),
      abortMarginLoop: vi.fn(),
      getEhStudy: vi.fn(), startEhStudy: vi.fn(), abortEhStudy: vi.fn(),
      getEhReferenceDesign: vi.fn(), getEhReview: vi.fn(),
      getEhRedundancy: vi.fn(), getEhLevers: vi.fn(),
      getEhDtc: vi.fn(), getEhDtcPlanning: vi.fn(),
    },
    simulationApi: { ...actual.simulationApi, getStatus: vi.fn() },
  }
})

const ADEQUACY = {
  engine: 'lp_proxy', fidelity: 'deterministic_scenario',
  target: {
    basis: 'energy', binding: 'voll', zone_field_populated: true,
    system: { cap_mwh: 23.76, achieved_ens_mwh: 0, achieved_shed_hours: 0 },
    zones: [],
  },
  metrics: { ens_mwh: 0, shed_hours: 0 },
  energy: { involuntary_mwh: 0, demand_response_mwh: 0 },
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

// Shape-accurate to `sanitize_reserve_margin_payload`'s output.
const RESERVE_MARGIN = {
  margin: 0.15, horizon_wide: true,
  by_period: [{
    period: 'ALL', peak_mw: 150, required_mw: 172.5, firm_mw: 180,
    margin_achieved: 0.2, met: true, binding: false, n_peak_hours: 1,
    peak_snapshots: ['2030-01-01 00:00:00'],
    max_achievable_mw: 220, max_achievable_unbounded: false,
  }],
  assets: [{
    name: 'coal_a', period: 'ALL', kind: 'generator', capacity_mw: 100,
    derate: 0.9, basis: 'EFORd', source: 'asset', extendable: false,
    firm_mw: 90, energy_limited: false,
  }],
  derating_bases: { EFORd: 1 },
}

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  // The NO-DATA state is the default: every adequacy surface serves 204 before
  // anything has been run, and this tab must render in full anyway.
  vi.mocked(simulationApi.getStatus).mockReset().mockResolvedValue({ running: false, status: 'completed' } as never)
  vi.mocked(resultsApi.getAdequacy).mockReset().mockResolvedValue(null as never)
  vi.mocked(resultsApi.getCopt).mockReset().mockResolvedValue(null as never)
  vi.mocked(resultsApi.getFrontier).mockReset().mockResolvedValue(null as never)
  vi.mocked(resultsApi.startFrontier).mockReset().mockResolvedValue({} as never)
  vi.mocked(resultsApi.getMc).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startMc).mockReset().mockResolvedValue({ status: 'running' })
  vi.mocked(resultsApi.getElccCandidates).mockReset()
    .mockResolvedValue({ assets: [], max_assets: 10 })
  vi.mocked(resultsApi.getCouplingLoop).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startCouplingLoop).mockReset()
    .mockResolvedValue({ status: 'running' })
  vi.mocked(resultsApi.abortCouplingLoop).mockReset()
    .mockResolvedValue({ status: 'done', aborting: false })
  // The MARGIN loop is a SECOND study surface with its own record and its own
  // 204: nothing has been run, and the tab must mount it anyway.
  vi.mocked(resultsApi.getMarginLoop).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startMarginLoop).mockReset()
    .mockResolvedValue({ status: 'running' })
  vi.mocked(resultsApi.abortMarginLoop).mockReset()
    .mockResolvedValue({ status: 'done', aborting: false })
  vi.mocked(resultsApi.getEhStudy).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startEhStudy).mockReset()
    .mockResolvedValue({ status: 'running', study: 'eh_study' })
  vi.mocked(resultsApi.abortEhStudy).mockReset()
    .mockResolvedValue({ status: 'done', aborting: false })
  vi.mocked(resultsApi.getEhReferenceDesign).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhRedundancy).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhLevers).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhDtc).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhDtcPlanning).mockReset().mockResolvedValue(null)
  // The firm-capacity readout serves 204 before any margin-set solve, and the
  // tab must still mount it — that is the invariant this file exists for.
  vi.mocked(resultsApi.getReserveMargin).mockReset().mockResolvedValue(null)
})

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}><AdequacyTab /></QueryClientProvider>)
}

/** Every study surface this tab is responsible for hosting, in tab order.
 *  `margin-loop-panel` joined in Phase 9: the SECOND lever on the same
 *  coupled search — it drives the planning reserve margin instead of the
 *  energy cap, has its own record and its own 204, and mounts on exactly the
 *  same terms as the rest, including before anything has been run.
 *  `reserve-margin-panel` joined the list in Phase 8: it is a STANDARD
 *  readout, so it is hosted above the studies that are read against it, and
 *  it mounts on the same terms as the rest — including in the 204 state, its
 *  ordinary condition before anything has been solved with a margin. */
const PANELS = [
  'reserve-margin-panel', 'frontier-panel', 'mc-panel', 'loop-panel',
  'margin-loop-panel', 'eh-reference-design-panel',
] as const

describe('AdequacyTab — the ★ mount invariant, no-data state', () => {
  it('mounts EVERY adequacy panel when nothing has been run', async () => {
    renderTab()
    for (const id of PANELS) {
      expect(await screen.findByTestId(id)).toBeTruthy()
    }
  })

  it('says a target has not been set rather than rendering an empty tab', async () => {
    renderTab()
    const line = await screen.findByTestId('adequacy-no-target')
    expect((line.textContent ?? '').length).toBeGreaterThan(30)
    // W3b-R: the ENS target lives in the one reliability goal editor.
    expect(screen.getByTestId('adequacy-no-target-goal').textContent).toBe('reliability goal ›')
  })
})

describe('AdequacyTab — the ★ mount invariant, data state', () => {
  beforeEach(() => {
    vi.mocked(resultsApi.getAdequacy).mockResolvedValue(ADEQUACY as never)
    vi.mocked(resultsApi.getCopt).mockResolvedValue(COPT as never)
    vi.mocked(resultsApi.getReserveMargin).mockResolvedValue(RESERVE_MARGIN as never)
  })

  it('mounts EVERY adequacy panel when the studies have data', async () => {
    renderTab()
    for (const id of PANELS) {
      expect(await screen.findByTestId(id)).toBeTruthy()
    }
  })

  it('hosts the achieved-vs-target chips and the COPT screening chips', async () => {
    renderTab()
    expect(await screen.findByTestId('adequacy-chips')).toBeTruthy()
    expect(await screen.findByTestId('copt-chips')).toBeTruthy()
    expect(screen.queryByTestId('adequacy-no-target')).toBeNull()
  })

  // The full hosting order the plan records, chips included: what BOUND comes
  // first, because every study below it is read against that answer.
  it('renders the chips above the panels, in the recorded order', async () => {
    renderTab()
    // The panels mount SYNCHRONOUSLY (that is the invariant above), so waiting
    // on one of them would not wait at all — the chips are the only part of
    // this tab gated on a resolved query, so they are what the order test has
    // to await before reading the tree.
    await screen.findByTestId('adequacy-chips')
    await screen.findByTestId('copt-chips')
    const html = document.body.innerHTML
    const seq = [
      'adequacy-chips', 'copt-chips', 'reserve-margin-panel', 'frontier-panel',
      'mc-panel', 'loop-panel', 'margin-loop-panel', 'eh-reference-design-panel',
    ]
    const idx = seq.map(id => html.indexOf(`data-testid="${id}"`))
    expect(Math.min(...idx)).toBeGreaterThan(-1)
    for (let i = 1; i < idx.length; i++) {
      expect(idx[i]).toBeGreaterThan(idx[i - 1])
    }
  })
})

describe('AdequacyTab ordering', () => {
  // The reading order is the ANALYSIS order: what bound, then the screening
  // beside it, then the frontier, then the sampler, then the loop that drives
  // the sampler's verdict back into the plan.
  it('renders the panels in the order the plan records', async () => {
    renderTab()
    await screen.findByTestId('eh-reference-design-panel')
    const body = document.body
    const order = PANELS.map(
      id => body.innerHTML.indexOf(`data-testid="${id}"`))
    expect(order[0]).toBeGreaterThan(-1)
    for (let i = 1; i < order.length; i++) {
      expect(order[i]).toBeGreaterThan(order[i - 1])
    }
  })
})

describe('AdequacyTab — Reports button (WP7b)', () => {
  it('navigates to the Reports panel with generation pre-armed', async () => {
    useUIStore.setState({ activeSlidePanel: null, reportGenerateRequest: false })
    const user = userEvent.setup()
    renderTab()
    await user.click(await screen.findByTestId('adequacy-open-reports'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('reports')   // Hand-off › Reports (R6)
    expect(useUIStore.getState().reportGenerateRequest).toBe(true)
    useUIStore.getState().clearReportGenerateRequest()
    expect(useUIStore.getState().reportGenerateRequest).toBe(false)
  })
})

// Microgrid walkthrough 17: the study's verdict leads the page, in the Summary's words (studyVerdictLine,
// which SummaryTab.test.tsx pins on the Reliability row).
describe('the study verdict row', () => {
  const STUDY = { status: 'done', archetype: 'off_grid', edited_since_study: false, report: {
    sections: { certification: { payload: {
      verdict: 'fail', lole_h_per_year: 87.6, horizon_years: 18, lole_ci: [1121.4, 1947.6], target_lole_h: 3,
    } } },
  } }
  const REVIEW = { status: 'ok', stale: false, findings: [], summary: { verdict: 'fail', mc_lole_h_per_year: 87.6, target_lole_h: 3 } }
  const show = (study: object | null = STUDY, review: object | Promise<unknown> = REVIEW) => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(study as never)
    vi.mocked(resultsApi.getEhReview).mockReset().mockImplementation(() => Promise.resolve(review) as never)
    vi.mocked(resultsApi.getCopt).mockResolvedValue(COPT as never)
    renderTab()
  }

  it('shows the shared line, the yearly range and a next step above everything else', async () => {
    show()
    const line = await screen.findByText('Reliability goal not reached: expected shortfall 87.6 h/yr, goal 3 h/yr, from the study')
    expect(line.textContent).toBe(studyVerdictLine({ review: REVIEW as never, study: STUDY as never, reading: false, failed: false })?.text)
    expect(line.className).toContain('text-danger')
    const detail = screen.getByTestId('adequacy-study-verdict-detail').textContent
    expect(detail).toContain('Likely range 62.3–108.2 h/yr.')
    expect(detail).toContain('Next: tighten the energy target in the reliability goal')
    const chips = await screen.findByTestId('copt-chips')
    expect(line.compareDocumentPosition(chips) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(chips.textContent).toContain('screening, no storage')
    expect(chips.textContent).toContain("This is not the study's verdict.")
  })

  it.each([['pass', 'Reliability goal reached', 'text-accent'], ['inconclusive', 'Reliability goal not decided', 'text-warn']])(
    'a %s verdict gets the row too', async (verdict, word, tone) => {
      show(STUDY, { ...REVIEW, summary: { ...REVIEW.summary, verdict } })
      expect((await screen.findByText(new RegExp(`^${word}: expected shortfall`))).className).toContain(tone)
    })

  it.each([
    ['an edited network', { ...STUDY, edited_since_study: true }, { ...REVIEW, stale: true }, 'from the study (out of date)'],
    ['a later dispatch solve', STUDY, { ...REVIEW, stale: true }, 'from the earlier solve'],
  ])('%s is marked as on the Summary', async (_, study, review, words) => {
    show(study, review)
    await waitFor(() => expect(screen.getByTestId('adequacy-study-verdict-line').textContent?.endsWith(words)).toBe(true))
  })

  it('a staged plan names its worst period and the range of that period', async () => {
    const stage = (period: string, lole: number, ci: [number, number]) => (
      { period, years: 5, lole_h_per_year: lole, lole_ci_h_per_year: ci, eue_mwh_per_year: 1, verdict: 'fail' })
    const worst = stage('2035', 120, [100, 140])
    const certification = { ...STUDY.report.sections.certification.payload, stages: [stage('2030', 55, [50, 60]), worst], worst_stage: worst }
    show({ ...STUDY, report: { sections: { certification: { payload: certification } } } },
      { ...REVIEW, summary: { ...REVIEW.summary, worst_stage: worst } })
    expect(await screen.findByText('Reliability goal not reached: expected shortfall 120.0 h/yr in the 2035 period, goal 3 h/yr, from the study')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('adequacy-study-verdict-detail').textContent).toContain('Likely range 100.0–140.0 h/yr.'))
  })

  it('on assumed failure data the row gives the cases and their reason, not one case\'s sampling range', async () => {
    const assumed_ranges = { figure: '2 to 90 h a year', text: 'The failure data of the gas engines is assumed.' }
    show(STUDY, { ...REVIEW, summary: { ...REVIEW.summary, assumed_ranges } })
    expect(await screen.findByText('Reliability goal not reached: expected shortfall: 2 to 90 h a year, on assumed failure data, goal 3 h/yr, from the study')).toBeTruthy()
    const detail = screen.getByTestId('adequacy-study-verdict-detail').textContent
    expect(detail).toMatch(/^The failure data of the gas engines is assumed\. Next: tighten/)
    expect(detail).not.toContain('Likely range')
  })

  const edited = 'The network has been edited since this study. Run the study again to refresh.'
  it.each([
    ['edited', { edited_since_study: true }, edited],
    ['out of date for a cause the app cannot tell', { edited_since_study: null }, 'This study is out of date. Run it again to refresh.'],
  ])('a study %s is to be run again, in place of any other next step', async (_, marks, words) => {
    show({ ...STUDY, ...marks }, { ...REVIEW, stale: true })
    const detail = await screen.findByTestId('adequacy-study-verdict-detail')
    expect(detail.textContent).toBe(`Likely range 62.3–108.2 h/yr. ${words}`)
    expect(detail.className).toContain('text-warn')
  })

  it('a study from the earlier solve keeps its next step', async () => {
    show(STUDY, { ...REVIEW, stale: true })
    const detail = await screen.findByTestId('adequacy-study-verdict-detail')
    expect(detail.textContent).toContain('Next: tighten')
    expect(detail.className).toContain('text-muted')
  })

  it('a study the app has corrected since is to be run again, not acted on', async () => {
    show({ ...STUDY, corrected_since_study: true }, { ...REVIEW, stale: true })
    const detail = await screen.findByTestId('adequacy-study-verdict-detail')
    expect(screen.getByTestId('adequacy-study-verdict-line').textContent).toMatch(/from the study \(out of date\)$/)
    expect(detail.textContent).toContain(CORRECTED_REASON)
    expect(detail.textContent).not.toContain('tighten')
  })

  it('says so while the verdict is read, and when its read failed', async () => {
    show(STUDY, new Promise(() => {}))
    expect(await screen.findByText("Reading the study's verdict…")).toBeTruthy()
    cleanup()
    const boom = Promise.reject(new Error('boom')); boom.catch(() => {})
    show(STUDY, boom)
    expect(await screen.findByText("The study's verdict could not be read")).toBeTruthy()
    expect(screen.getByTestId('adequacy-study-verdict-detail').textContent).toBe('Reload the page.')
  })

  it.each([['without a study', null, REVIEW],
    ['with a study that gave no verdict', STUDY, { ...REVIEW, summary: { ...REVIEW.summary, verdict: null } }]])(
    '%s there is no row and the page reads as before', async (_, study, review) => {
      show(study, review)
      const chips = await screen.findByTestId('copt-chips')
      await waitFor(() => expect(screen.queryByTestId('adequacy-study-verdict')).toBeNull())
      expect(chips.textContent).not.toContain('not the study')
      expect(screen.getByTestId('adequacy-no-target').textContent).toContain('No reliability target was applied to the last solve')
    })

  it('does not say that no target was set under a verdict with a goal', async () => {
    show()
    await waitFor(() => expect(screen.getByTestId('adequacy-no-target').textContent)
      .toContain('The last solve itself had no unserved-energy target, so there is no achieved-vs-target readout for it.'))
    expect(screen.getByTestId('adequacy-no-target-goal')).toBeTruthy()
  })

  it('the link opens the study panel and focuses it, and the panel can be closed and opened again', async () => {
    show()
    const link = await screen.findByTestId('adequacy-study-verdict-open')
    const toggle = screen.getByTestId('eh-reference-design-toggle')
    for (let i = 0; i < 2; i++) {
      expect(toggle.getAttribute('aria-expanded')).toBe('false')
      await userEvent.click(link)
      expect(toggle.getAttribute('aria-expanded')).toBe('true')
      expect(document.activeElement).toBe(toggle)
      await userEvent.click(toggle)
    }
  })
})

describe('AdequacyTab — dispatch without its solve settings', () => {
  const SETTINGS_NOT_KEPT =
    "The settings of this network's last solve are not known. Run the solve again to see this result."
  const statusWith = (solve_settings_kept: boolean) =>
    vi.mocked(simulationApi.getStatus).mockResolvedValue({
      running: false, status: 'idle', dispatch: 'fresh', solve_settings_kept,
    } as never)

  it('says the settings were not kept, never that no target was set', async () => {
    statusWith(false)
    renderTab()
    expect((await screen.findByTestId('adequacy-settings-not-kept')).textContent).toBe(`Not available for this run${SETTINGS_NOT_KEPT}`)
    expect(screen.getAllByText(SETTINGS_NOT_KEPT)).toHaveLength(1)
    expect(screen.queryByTestId('adequacy-no-target')).toBeNull()
  })

  it('a solve whose settings were kept still says that no target was set', async () => {
    statusWith(true)
    renderTab()
    await vi.waitFor(() => expect(simulationApi.getStatus).toHaveBeenCalled())
    expect(await screen.findByTestId('adequacy-no-target')).toBeTruthy()
    expect(screen.queryByTestId('adequacy-settings-not-kept')).toBeNull()
  })
})
