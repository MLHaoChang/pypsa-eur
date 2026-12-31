// The Guided Results headline (guided-results 01): reliability, NPV and LCOE
// with their own state, never 0 for a missing figure; one number in one place;
// one line when the figures do not all describe the current design (GK B G1).
import { assumedCases } from '../../results/assumedData'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { financeApi } from '../../../api/finance'
import { campusApi } from '../../../api/campusElectrical'
import { resultsApi, simulationApi, type HeadlineCard, type HeadlineKpis } from '../../../api/simulation'
import { useUIStore } from '../../../store/uiStore'
import { useProjectFlow } from '../../../hooks/useProjectFlow'
import { useResultsOutOfDate } from '../../../hooks/useResultsOutOfDate'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { REPORT, review } from '../testFixtures'
import captured from '../../../test/fixtures/headlineKpis.json'
import { ResultsCard } from './ResultsCard'
import { OUT_OF_DATE_FIGURES_REASON, OUT_OF_DATE_REASON } from '../../../components/ResultsOutOfDate'
import { chartFigure } from '../../../components/charts/chartTheme'
import { HEADLINE_WORDS, headlineFigure } from '../../results/headlineWords'
import { BELOW_FLOOR_PILL, FEEDER_HELD_PILL, LCOE_NO_SOLVE, LCOE_NOT_APPLICABLE, LCOE_UNREAD, mixedSourceNote, ReliabilityBullet } from './ResultsHeadline'

vi.mock('../../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: vi.fn(() => false) }))
vi.mock('../../../hooks/useProjectFlow', () => ({ useProjectFlow: vi.fn() }))
// The front tile runs the Goal's study (DC COH 11); FrontTile.test covers it.
vi.mock('./FrontTile', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./FrontTile')>()), FrontTile: () => null,
}))
vi.mock('../../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi, getInvestmentCase: vi.fn(), getReport: vi.fn() } }
})
vi.mock('../../../api/campusElectrical', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, state: vi.fn(), gfmSettings: vi.fn() } }
})
vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    simulationApi: { ...actual.simulationApi, getStatus: vi.fn() },
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn(), getEhTemplate: vi.fn(),
      getHeadlineKpis: vi.fn(), getProcessView: vi.fn(),
    },
  }
})

/** The captured `/results/headline_kpis` response (GK B G2): the LCOE card as the server sends it. */
const HEADLINE = captured as HeadlineKpis
// A default installation has checked figures switched off, so the captured LCOE card is unavailable;
// a figure is laid over it, in the unit the server's card type names ("<ISO code>/MWh").
const withLcoe = (over: Partial<HeadlineCard>): HeadlineKpis =>
  ({ ...HEADLINE, cards: HEADLINE.cards.map(c => (c.id === 'lcoe' ? { ...c, ...over } : c)) })
const LCOE_READY: Partial<HeadlineCard> = {
  state: 'ready', value: 61.23, unit: 'EUR/MWh', reason: null, formula_id: 'investment-lcoe-real/1',
}
const LCOE = withLcoe(LCOE_READY).cards.find(c => c.id === 'lcoe') as HeadlineCard

beforeEach(() => {
  vi.mocked(useProjectFlow).mockReturnValue({ flow: null } as unknown as ReturnType<typeof useProjectFlow>)
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: 'hubDesign', uiMode: 'guided',
    resultsTabRequest: null, resultsSectionRequest: null, ehReportRequest: false, flowReturn: null })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' })
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
    { status: 'done', archetype: 'weak_flexible', report: REPORT, edited_since_study: false } as never)
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(review())
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(null)
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe(LCOE_READY))
  vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done' } as never)
  vi.mocked(financeApi.getReport).mockResolvedValue({ npv_at_wacc: 4_200_000 } as never)
  vi.mocked(campusApi.state).mockRejectedValue(Object.assign(new Error('409'), { response: { status: 409 } }))
  vi.mocked(simulationApi.getStatus).mockResolvedValue(
    { running: false, status: 'idle', condition: null, objective: 1, solve_time: null, dispatch: 'optimal' } as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ResultsCard /></QueryClientProvider>)
  return userEvent.setup()
}

describe('mixedSourceNote (GK B G1)', () => {
  it('names the out-of-date figures when others are current', () => {
    expect(mixedSourceNote([
      { label: 'Expected shortfall', state: 'ready' },
      { label: 'What the design is worth', state: 'stale' },
      { label: 'LCOE (real)', state: 'stale' },
    ])).toBe('Not all figures describe the current design: What the design is worth and LCOE (real) are out of date.')
    expect(mixedSourceNote([{ label: 'A', state: 'stale' }, { label: 'B', state: 'ready' }]))
      .toBe('Not all figures describe the current design: A is out of date.')
  })
  it('says nothing when all are current, or all are out of date (the card banner says that once)', () => {
    expect(mixedSourceNote([{ label: 'A', state: 'ready' }, { label: 'B', state: 'not_run' }])).toBeNull()
    expect(mixedSourceNote([{ label: 'A', state: 'stale' }, { label: 'B', state: 'stale' }])).toBeNull()
  })
  it('a figure whose freshness is unknown is never counted as current (GK B F1)', () => {
    expect(mixedSourceNote([
      { label: 'Expected shortfall', state: 'ready', freshnessUnknown: true },
      { label: 'LCOE (real)', state: 'ready' },
    ])).toBe('Not all figures describe the current design: Expected shortfall may not be current.')
    expect(mixedSourceNote([
      { label: 'A', state: 'ready', freshnessUnknown: true }, { label: 'B', state: 'stale' },
    ])).toBeNull()
  })
})

describe('Results headline', () => {
  it('shows reliability, the design cost, NPV and LCOE in one row', async () => {
    mount()
    const head = await screen.findByTestId('hub-results-headline')
    // The tile rounds as every KPI tile does; the goal arrives with the review.
    await waitFor(() => expect(within(head).getByTestId('hub-results-reliability').textContent).toContain('the goal is 3 h/yr'))
    expect(within(head).getByTestId('hub-results-reliability').textContent).toContain('12.4')
    expect(within(head).getByTestId('hub-results-cost')).toBeTruthy()
    expect((await within(head).findByTestId('hub-results-npv')).textContent).toMatch(/4\.2/)
    const lcoe = await within(head).findByTestId('hub-results-lcoe')
    // Rounded as Expert's strip rounds it (the shared tile), so the two modes read alike.
    expect(lcoe.textContent).toContain(chartFigure(headlineFigure(LCOE).value).split(' ')[0])
  })

  it('one number, one place: the chapter tiles leave out the figures the headline shows', async () => {
    mount()
    await screen.findByTestId('hub-results-headline')
    expect(await screen.findByTestId('hub-chapter-reliability-headlined')).toBeTruthy()
    expect(screen.getByTestId('hub-chapter-investment-headlined')).toBeTruthy()
    expect(screen.queryByTestId('hub-chapter-reliability-kpi')).toBeNull()
    expect(screen.queryByTestId('hub-chapter-investment-kpi')).toBeNull()
    expect(within(screen.getByTestId('hub-chapters')).queryByText(/12\.38/)).toBeNull()
    // The tiles the headline does not show keep their figure.
    expect(screen.getByTestId('hub-chapter-operation-kpi')).toBeTruthy()
  })

  it('before the study has results, the tiles keep every figure and there is no headline', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null as never)
    mount()
    expect(await screen.findByTestId('hub-chapter-reliability-kpi')).toBeTruthy()
    expect(screen.queryByTestId('hub-results-headline')).toBeNull()
  })

  it.each([
    ['not_run', 'The investment case has not run on this solve.'],
    ['running', 'The investment case is running.'],
    ['unavailable', 'This run cannot give this figure.'],
  ] as const)('an LCOE card in state %s shows its reason, never 0', async (state, reason) => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe({ state, value: null, reason }))
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe(state)
    expect(lcoe.querySelector('[data-kpi-value]')).toBeNull()
    expect(lcoe.textContent).toContain(reason)
    expect(lcoe.textContent).not.toMatch(/\b0(\.00)?\b/)
  })

  it('an NPV the case did not establish reads unavailable with its reason', async () => {
    vi.mocked(financeApi.getReport).mockResolvedValue({ npv_at_wacc: null } as never)
    mount()
    const npv = await screen.findByTestId('hub-results-npv')
    expect(npv.getAttribute('data-state')).toBe('unavailable')
    expect(npv.querySelector('[data-kpi-value]')).toBeNull()
  })

  it('the captured default installation: LCOE unavailable, with the server\'s reason', async () => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(HEADLINE)
    const card = HEADLINE.cards.find(c => c.id === 'lcoe') as HeadlineCard
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe('unavailable')
    expect(lcoe.textContent).toContain(card.reason)
  })

  it('LCOE after an edit that follows a run reads "Out of date", never "Not run yet" (UX ruling (ag))', async () => {
    vi.mocked(useResultsOutOfDate).mockReturnValue(true)
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(null)
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe('stale')
    expect(lcoe.textContent).toContain('Out of date')
    expect(lcoe.textContent).toContain(OUT_OF_DATE_REASON)
    expect(lcoe.textContent).not.toContain(LCOE_NO_SOLVE)
    vi.mocked(useResultsOutOfDate).mockReturnValue(false)
  })

  it("LCOE served from the last run after an edit shows its figure, marked stale (provenance-graph 14)", async () => {
    vi.mocked(useResultsOutOfDate).mockReturnValue(true)
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe({ state: 'ready', value: 61.5, reason: null }))
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe('stale')
    expect(lcoe.querySelector('[data-kpi-value]')).not.toBeNull()
    expect(lcoe.textContent).toContain(OUT_OF_DATE_FIGURES_REASON)
    vi.mocked(useResultsOutOfDate).mockReturnValue(false)
  })

  it.each([
    ['no solve yet (204)', null, 'not_run', LCOE_NO_SOLVE],
    ['the read failed', 'fail', 'read_failed', LCOE_UNREAD],
    ['the read refused (409)', 'refused', 'unavailable', LCOE_UNREAD],
  ] as const)('LCOE with %s is never called not applicable', async (_w, data, state, reason) => {
    if (data === 'fail') vi.mocked(resultsApi.getHeadlineKpis).mockRejectedValue(new Error('500'))
    else if (data === 'refused') vi.mocked(resultsApi.getHeadlineKpis).mockRejectedValue(Object.assign(new Error('409'), { response: { status: 409 } }))
    else vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(data)
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe(state)
    expect(lcoe.textContent).toContain(reason)
    expect(lcoe.textContent).not.toContain(LCOE_NOT_APPLICABLE)
  })

  it('a project type without an LCOE card says so in words, under the label Expert uses', async () => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue({ ...HEADLINE, cards: HEADLINE.cards.filter(c => c.id !== 'lcoe') })
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe('not_applicable')
    expect(lcoe.textContent).toContain(HEADLINE_WORDS.lcoe.label)
    expect(lcoe.textContent).toContain(LCOE_NOT_APPLICABLE)
    expect(lcoe.querySelector('[data-kpi-value]')).toBeNull()
  })

  it('each figure keeps its own state: a stale NPV carries its own mark beside a current study', async () => {
    vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done', report: { stale: true } } as never)
    mount()
    const npv = await screen.findByTestId('hub-results-npv')
    await waitFor(() => expect(npv.getAttribute('data-state')).toBe('stale'))
    expect(screen.getByTestId('hub-results-reliability').getAttribute('data-state')).toBe('ready')
  })

  it('a stale study: the banner is the study figure\'s one mark, the tile only dims', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ stale: true }))
    // Unknown whether it was edited: a solve-only stale with no edit is current (DC-02, below).
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'done', archetype: 'weak_flexible', report: REPORT, edited_since_study: null } as never)
    mount()
    expect(await screen.findByTestId('hub-results-stale')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('hub-results-reliability').textContent).toContain('the goal is 3 h/yr'))
    expect(screen.getByTestId('hub-results-reliability').getAttribute('data-state')).toBe('ready')
  })

  it('a stale LCOE carries its own out-of-date state', async () => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe({ ...LCOE_READY, state: 'stale' }))
    mount()
    const lcoe = await screen.findByTestId('hub-results-lcoe')
    expect(lcoe.getAttribute('data-state')).toBe('stale')
    expect(lcoe.querySelector('[data-kpi-value]')).not.toBeNull()
  })

  it('an edit since the study: the study figure reads out of date beside a current NPV (G1)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'done', archetype: 'weak_flexible', report: REPORT, edited_since_study: true } as never)
    mount()
    expect(await screen.findByTestId('hub-results-edited')).toBeTruthy()
    const note = await screen.findByTestId('hub-results-mixed')
    expect(note.textContent).toContain('Expected shortfall is out of date')
    expect(screen.getByTestId('hub-results-reliability-chart').textContent).toContain('Out of date')
  })

  it.each([
    ['null', { edited_since_study: null }],
    ['missing', {}],
  ])('edited_since_study %s: the study figure is not read as current (GK B F1)', async (_name, over) => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'done', archetype: 'weak_flexible', report: REPORT, ...over } as never)
    mount()
    expect(await screen.findByTestId('hub-results-freshness-unknown')).toBeTruthy()
    const note = await screen.findByTestId('hub-results-mixed')
    expect(note.textContent).toContain('Expected shortfall may not be current')
    expect(screen.getByTestId('hub-results-reliability-chart').textContent).toContain("can't tell if current")
    expect(screen.getByTestId('hub-results-reliability').querySelector('.opacity-60')).not.toBeNull()
  })

  it('one entry point per destination: LCOE has no second link to the Investment case', async () => {
    mount()
    await screen.findByTestId('hub-results-lcoe')
    expect(screen.queryByTestId('hub-results-lcoe-open')).toBeNull()
    expect(await screen.findByTestId('hub-results-npv-open')).toBeTruthy()
  })

  it('one entry point per destination: headlined tiles drop their own Open link', async () => {
    mount()
    await screen.findByTestId('hub-chapter-reliability-headlined')
    expect(screen.queryByTestId('hub-chapter-reliability-open')).toBeNull()
    expect(screen.queryByTestId('hub-chapter-investment-open')).toBeNull()
    expect(screen.getByTestId('hub-chapter-operation-open')).toBeTruthy()
  })

  it('a stale LCOE beside a current study: the mixed-source line names it once (G1)', async () => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe({ ...LCOE_READY, state: 'stale' }))
    mount()
    const note = await screen.findByTestId('hub-results-mixed')
    expect(note.textContent).toContain('is out of date')
    expect(note.textContent).toContain(HEADLINE_WORDS.lcoe.label)
    expect(screen.getAllByTestId('hub-results-mixed')).toHaveLength(1)
  })

  it('each figure opens the Expert tab that holds it, with a way back', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-results-npv-open'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('investment')
    expect(useUIStore.getState().resultsSectionRequest).toBe('case')
    expect(useUIStore.getState().flowReturn).not.toBeNull()
  })
})

describe('ReliabilityBullet', () => {
  it('a missed goal\'s range has no upper end: the line runs to the edge and the words say above (E4-32)', () => {
    render(<ReliabilityBullet lole={9} target={3} ci={[6, null]} stale={false} />)
    expect(screen.getByTestId('hub-results-reliability-ci-words').textContent).toBe('The line marks the likely range: above 6.0 h/yr.')
    expect(screen.getByTestId('hub-results-reliability-ci').className).toContain('border-l')
    // From 6 to the edge of the axis (1.2 × 9 = 10.8): 1 − 6/10.8.
    expect(screen.getByTestId('hub-results-reliability-ci').style.width).toBe('calc(44.4444%)')
  })

  it('puts the numbers in the title and marks the goal and the interval', () => {
    render(<ReliabilityBullet lole={12.38} target={3} ci={[10, 14.5]} stale={false} />)
    const frame = screen.getByTestId('hub-results-reliability-chart')
    expect(frame.textContent).toContain('Expected shortfall 12.4 h/yr, goal 3 h/yr')
    expect(screen.getByRole('img').getAttribute('aria-label')).toMatch(/likely between 10(\.0)? h\/yr and 14\.5 h\/yr/)
    // The range line is named in words, not left for the reader to guess.
    expect(screen.getByTestId('hub-results-reliability-ci-words').textContent).toMatch(/likely range: 10(\.0)? h\/yr to 14\.5 h\/yr/)
    expect(screen.getByTestId('hub-results-reliability-goal')).toBeTruthy()
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain('bg-danger')
    // The band is not the only cue (UX 23, 7).
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Above goal')
    expect(frame.textContent).toContain('Expected shortfall (h/yr) · lower is better')
    expect(frame.textContent).toContain('Goal')
  })
  it('the goal tick carries the goal as the title writes it, and no other number (DC COH 03)', () => {
    render(<ReliabilityBullet lole={0.6} target={3} ci={null} stale={false} />)
    const ticks = screen.getByTestId('hub-results-reliability-ticks')
    expect(screen.getByTestId('hub-results-reliability-goal-tick').textContent).toBe('Goal 3 h/yr')
    // The axis end (1.2 × the goal) read as a second goal figure.
    expect(ticks.textContent).not.toMatch(/3\.6/)
    // The axis names its unit (UX #1342).
    expect(ticks.textContent).toBe('0 h/yrGoal 3 h/yr')
  })
  it.each([
    ['pass', 50, 'Expected shortfall 41 h/yr, goal 50 h/yr', 'Within goal', 'bg-success'],
    ['fail', 2, 'Expected shortfall 3.2 h/yr, goal 2 h/yr', 'Above goal', 'bg-danger'],
    ['inconclusive', 25, 'Expected shortfall 3.2 h/yr to 41 h/yr, goal 25 h/yr', 'Verdict not decided', 'bg-muted'],
  ])('assumed failure data, %s: the case that decides, never a colour the verdict does not carry', (verdict, target, title, pill, tone) => {
    render(<ReliabilityBullet lole={41} target={target} ci={[30, 45]} stale={false} assumed={{ good: 3.2, bad: 41, verdict }} />)
    expect(screen.getByTestId('hub-results-reliability-chart').textContent!.replace(/41\.0/g, '41')).toContain(title)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe(pill)
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain(tone)
    expect(screen.getByTestId('hub-results-reliability-ci-words').textContent).toMatch(/from the good case .* to the bad case/)
  })
  it('a staged plan on assumed failure data names the period both cases are for (E4-11)', () => {
    render(<ReliabilityBullet lole={9} target={3} ci={null} stale={false} period="2035" assumed={{ good: 1, bad: 9, verdict: 'inconclusive' }} />)
    expect(screen.getByTestId('hub-results-reliability-chart').textContent)
      .toMatch(/Expected shortfall 1(\.0)? h\/yr to 9(\.0)? h\/yr in the 2035 period, goal 3 h\/yr/)
  })
  it('both cases miss the goal in different periods: never within the goal (UX (68))', () => {
    const assumed = assumedCases({ text: null, figure: 'x', notes: [], good_h_per_year: 8, bad_h_per_year: 9, good_period: '2035', period: '2030' }, 'fail')
    render(<ReliabilityBullet lole={9} target={3} ci={[8.5, 9.5]} stale={false} period="2030" assumed={assumed} />)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Above goal')
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain('bg-danger')
    expect(screen.getByTestId('hub-results-reliability-chart').textContent!.replace(/\.0/g, ''))
      .toContain('Reliability goal not reached in either case, in different periods: 8 h/yr in 2035 in the good case, 9 h/yr in 2030 in the bad case')
    expect(screen.queryByTestId('hub-results-reliability-ci')).toBeNull()
  })
  it('shows the average of joint failures while both cases decide', () => {
    const assumed = assumedCases({ text: null, figure: 'x', notes: [], good_h_per_year: 1, bad_h_per_year: 5, average_h_per_year: 2 }, 'inconclusive')
    render(<ReliabilityBullet lole={2} target={3} ci={[1, 5]} stale={false} assumed={assumed} />)
    const chart = screen.getByTestId('hub-results-reliability-chart').textContent ?? ''
    expect(chart).toContain('Expected shortfall 2')
    expect(chart).not.toContain('Expected shortfall 1')
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Verdict not decided')
    expect(screen.getByTestId('hub-results-reliability-ci-words').textContent!.replace(/\.0/g, '')).toBe(
      'The bar is the average. The line runs from the good case (1 h/yr) to the bad case (5 h/yr) of how often several units fail at the same time.')
  })
  it('names both assumptions where the cases differ in both', () => {
    const assumed = assumedCases({ text: null, figure: 'x', notes: [], good_h_per_year: 1, bad_h_per_year: 5, average_h_per_year: 2, failure_data: true }, 'inconclusive')
    render(<ReliabilityBullet lole={2} target={3} ci={[1, 5]} stale={false} assumed={assumed} />)
    expect(screen.getByTestId('hub-results-reliability-ci-words').textContent).toContain(
      'of the assumed failure data and of how often several units fail at the same time.')
  })

  it('assumed failure data without a bad case: under the goal is not a reached goal', () => {
    const assumed = assumedCases({ text: null, figure: '3.2 h a year in the good case', notes: [], good_h_per_year: 3.2, bad_h_per_year: null }, 'inconclusive')
    render(<ReliabilityBullet lole={3.2} target={25} ci={null} stale={false} assumed={assumed} />)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Verdict not decided')
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain('bg-muted')
    expect(screen.getByTestId('hub-results-reliability-good-only').textContent).toBe('This is the good case. There is no bad case.')
    expect(screen.queryByTestId('hub-results-reliability-ci')).toBeNull()
  })
  it('supply without failure data: under the goal is not a reached goal', () => {
    render(<ReliabilityBullet lole={3.2} target={25} ci={null} stale={false} noFailureData />)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Verdict not decided')
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain('bg-muted')
    expect(screen.getByTestId('hub-results-reliability-no-data').textContent).toBe('Supply without failure data is counted as never failing, so the real shortfall can be higher.')
  })
  it('the good case alone never stands for a reached goal', () => {
    expect(assumedCases({ text: null, figure: '3.2 h a year in the good case', notes: [], good_h_per_year: 3.2, bad_h_per_year: null }, 'pass')).toBeNull()
  })
  it('a goal close to zero drops the 0 tick rather than overlap it', () => {
    render(<ReliabilityBullet lole={40} target={3} ci={null} stale={false} />)
    expect(screen.getByTestId('hub-results-reliability-ticks').textContent).toBe('Goal 3 h/yr')
  })
  it('a zero shortfall still draws a mark, and reads as the tile does', () => {
    render(<ReliabilityBullet lole={0} target={3} ci={null} stale={false} />)
    expect(screen.getByTestId('hub-results-reliability-bar').style.minWidth).toBe('3px')
    expect(screen.getByTestId('hub-results-reliability-chart').textContent).toContain(`Expected shortfall ${chartFigure('0 h/yr')}`)
    expect(screen.queryByTestId('hub-results-reliability-ci-words')).toBeNull()
  })
  it('a range that rounds to one value is left out', () => {
    render(<ReliabilityBullet lole={0} target={3} ci={[0, 0.01]} stale={false} />)
    expect(screen.queryByTestId('hub-results-reliability-ci')).toBeNull()
    expect(screen.queryByTestId('hub-results-reliability-ci-words')).toBeNull()
  })
  it('within the goal says so in words', () => {
    render(<ReliabilityBullet lole={0.4} target={1} ci={null} stale={false} />)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Within goal')
  })
  // template-e2e 21: a 0 h/yr bar under a goal the run cannot resolve is not a pass.
  it('a goal under the resolution floor: neutral pill and bar, not the pass green', () => {
    render(<ReliabilityBullet lole={0} target={3} ci={null} stale={false} belowFloor />)
    const pill = screen.getByTestId('hub-results-reliability-against')
    expect(pill.textContent).toBe(BELOW_FLOOR_PILL)
    expect(BELOW_FLOOR_PILL).toBe('Too few runs to tell')
    expect(pill.className).toContain('text-muted')
    expect(pill.className).not.toContain('text-success')
    expect(screen.getByTestId('hub-results-reliability-bar').className).not.toContain('bg-success')
  })
  it('under the goal on a critical load that is too small: neutral, no pass green (E6-04)', () => {
    render(<ReliabilityBullet lole={0.6} target={3} ci={null} stale={false} criticalLoadShort />)
    const pill = screen.getByTestId('hub-results-reliability-against')
    expect(pill.textContent).toBe(FEEDER_HELD_PILL)
    expect(pill.className).toContain('text-muted')
    expect(screen.getByTestId('hub-results-reliability-bar').className).not.toContain('bg-success')
  })
  it('the card passes a withheld critical load on to the chart (E6-04)', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ summary: { verdict: 'inconclusive',
      mc_lole_h_per_year: 0.6, target_lole_h: 3, critical_load_note: 'Too small.' } }))
    mount()
    expect((await screen.findByTestId('hub-results-reliability-against')).textContent).toBe(FEEDER_HELD_PILL)
  })
  it('under the goal but held back by a feeder bound: neutral, not the pass green (UX 2, #1729)', () => {
    render(<ReliabilityBullet lole={0.6} target={3} ci={null} stale={false} feederBound />)
    const pill = screen.getByTestId('hub-results-reliability-against')
    expect(pill.textContent).toBe(FEEDER_HELD_PILL)
    expect(FEEDER_HELD_PILL).toBe('Under goal · verdict not decided')
    expect(pill.className).toContain('text-muted')
    expect(pill.className).not.toContain('text-success')
  })
  it('over the goal a feeder bound does not soften the miss', () => {
    render(<ReliabilityBullet lole={5} target={3} ci={null} stale={false} feederBound />)
    expect(screen.getByTestId('hub-results-reliability-against').textContent).toBe('Above goal')
  })
  it('with no goal: the bar alone, no pass or fail colour', () => {
    render(<ReliabilityBullet lole={0.4} target={null} ci={null} stale={false} />)
    expect(screen.getByTestId('hub-results-reliability-chart').textContent).toContain('no reliability goal set')
    expect(screen.queryByTestId('hub-results-reliability-goal')).toBeNull()
    expect(screen.getByTestId('hub-results-reliability-bar').className).toContain('bg-accent')
    expect(screen.queryByTestId('hub-results-reliability-against')).toBeNull()
  })
  it('out of date: the source line carries the one mark', () => {
    render(<ReliabilityBullet lole={0.4} target={1} ci={null} stale />)
    expect(screen.getByTestId('hub-results-reliability-chart').textContent).toContain('Out of date')
  })
})

// DC review 02, UX GO (3)/(4): Guided shows the CO₂ limit's figure only while a limit is set,
// with the strip's words, and opens Emissions in the Results panel ("Back to Results").
describe('Results headline: the CO₂ limit', () => {
  const CO2: HeadlineCard = {
    id: 'co2_annual', value: 950, unit: 'tCO2/yr', state: 'ready', reason: null, formula_id: null, detail: null,
    delta: null, trend: null, limit_t_per_yr: 1000, reached: true, shadow_price_eur_per_t: 85, period: null,
  }
  it('is absent without a limit', async () => {
    mount()
    await screen.findByTestId('hub-results-lcoe')
    expect(screen.queryByTestId('hub-results-co2')).toBeNull()
  })
  it('shows the figure and its limit line, and links to Emissions', async () => {
    const withCo2 = withLcoe(LCOE_READY)
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue({ ...withCo2, cards: [...withCo2.cards, CO2] })
    const user = mount()
    const tile = await screen.findByTestId('hub-results-co2')
    expect(tile.textContent).toContain(HEADLINE_WORDS.co2_annual.label)
    expect(tile.textContent).toContain(headlineFigure(CO2).basis!)
    await user.click(within(tile).getByRole('button', { name: 'Emissions ›' }))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('emissions')
    expect(useUIStore.getState().flowReturn?.label).toBe('Results')
  })
})

describe('LCOE caveat (te-24, LCOE-CAVEAT-1)', () => {
  const CAVEAT = 'Above €\u00a0300/MWh, high for a hospital: the figure includes the cost of the backup kept for the critical load.'
  it('shows the server\'s caveat, muted, under a figure above the bound', async () => {
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue(withLcoe({ ...LCOE_READY, value: 413, caveat: CAVEAT }))
    mount()
    const line = await screen.findByTestId('hub-results-lcoe-caveat')
    expect(line.textContent).toBe(CAVEAT)
    expect(line.className).toContain('text-muted')
    expect(screen.getByTestId('hub-results-lcoe').querySelector('[data-kpi-value]')).not.toBeNull()
  })
  it('shows no caveat line when the card has none', async () => {
    mount()
    await screen.findByTestId('hub-results-lcoe')
    expect(screen.queryByTestId('hub-results-lcoe-caveat')).toBeNull()
  })
})

// guided-results 11 (AC3-FOLD-1): Guided's headline shows the hydrogen cost and output while the backend sends them.
describe('Results headline: hydrogen', () => {
  const H2: HeadlineCard[] = [
    { id: 'hydrogen_cost', value: 4.25, unit: 'EUR/kg', state: 'ready', reason: null, formula_id: null, detail: null, delta: null, trend: null },
    { id: 'hydrogen_output', value: 750, unit: 'kg/h', state: 'ready', reason: null, formula_id: null, detail: null, delta: null, trend: null },
  ]
  it('is absent without an electrolyser', async () => {
    mount()
    await screen.findByTestId('hub-results-lcoe')
    expect(screen.queryByTestId('hub-results-hydrogen-cost')).toBeNull()
  })
  it('shows both figures with their units and no link', async () => {
    const base = withLcoe(LCOE_READY)
    vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue({ ...base, cards: [...base.cards, ...H2] })
    mount()
    const cost = await screen.findByTestId('hub-results-hydrogen-cost')
    expect(cost.textContent).toContain('Hydrogen cost')
    expect(cost.textContent).toContain('€ 4.25/kg')
    expect(cost.querySelector('button')).toBeNull()
    expect((await screen.findByTestId('hub-results-hydrogen-output')).textContent).toMatch(/750\s?kg\/h/)
  })
})
