// W10 R3: the Control card's two study tabs. They show what the campus island study already
// holds, read-only, labelled with where it came from; they never look like a Run output
// (UX answer A: "Not yet available" with its why when there is nothing, the "Out of date" pill
// when the inputs moved, no Run button). The smoothing screen is the scorecard's: linked, not copied.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'

const api = vi.hoisted(() => ({
  island: vi.fn(), islandReport: vi.fn(), state: vi.fn(), islandCuts: vi.fn(), islandCutsStatus: vi.fn(),
  gfmSettings: vi.fn(), gfmApplyCard: vi.fn(), recommendGfmSettings: vi.fn(), applyGfmSettings: vi.fn(),
  controlStrategy: vi.fn(),
}))
vi.mock('../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../api/campusElectrical')>('../../api/campusElectrical')
  return { ...real, campusApi: { ...real.campusApi, ...api } }
})
// A5.2 S6c: both tabs read one bound view each, built here from the campus route mocks as the server builds it.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
const flow = vi.hoisted(() => ({ reliability: true }))
vi.mock('../../components/flowScope/useFlowScope', () => ({
  useFlowScope: () => ({
    isSuccess: true,
    scope: { version: 1, groups: flow.reliability ? ['control', 'reliability'] : ['control'],
      options: { control: ['presets'], reliability: flow.reliability ? ['goal_study'] : [] }, source: 'project', preset_id: 'p' },
    registry: { cards: [{ id: 'control', options: [
      { id: 'island_checks', status: 'not_yet_available', reason: 'The one Run does not request this yet.' }] }] },
  }),
  useInScope: () => false,
}))

import { IslandTab, GridFormingTab } from './ControlStudyTabs'
import { islandReportShown } from '../../test/displayedFromRoutes'
import CampusIslandCutsSection from '../CampusIslandCutsSection'
import CampusIslandGfmSection from '../CampusIslandGfmSection'
import CampusControlStrategySection from '../CampusControlStrategySection'
import REPORT_CASES from '../../../../backend/tests/fixtures/aa06_island_report_cases.json'

const REPORT = {
  caveat: 'screening', missing: [],
  tables: [{ id: 'requirements', title: 'Requirements', group: 'inputs', model: 'hub LP', caveat: 'screening',
    columns: ['requirement', 'value'], rows: [['sustained_h', 4]], assumed_rows: [0] }],
}
const CUTS = { limit: 'Bridge-energy and pickup failures get no cut', max_trials: 3, proposed: [], applied: [], trials: [] }
const notHub = () => Object.assign(new Error('x'), { response: { status: 409, data: { detail: {
  error_kind: 'campus_wrong_project_kind', message: 'not a hub project' } } } })
const boom = () => Object.assign(new Error('boom'), { response: { status: 500, data: { detail: 'boom' } } })
const CS_NOT_RUN = { state: 'not_run', reason: 'No campus run yet.', label: '', rows: [], ledger: [], missing: [] }

function mount(el: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{el}</QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Hub A', activeSlidePanel: null, uiMode: 'expert', fieldDrawer: null,
    resultsTabRequest: null, gridReadinessRequest: false } as never)
  Object.values(api).forEach(f => f.mockReset())
  flow.reliability = true
  api.island.mockResolvedValue({ config: {}, study: { model: 'hub LP' }, study_at: '2026-10-21T09:30:00+00:00' })
  api.islandReport.mockResolvedValue(REPORT)
  api.state.mockResolvedValue({ stale: false, run_job: null })
  api.islandCuts.mockResolvedValue(CUTS)
  api.islandCutsStatus.mockResolvedValue(null)
  api.controlStrategy.mockResolvedValue(CS_NOT_RUN)
})
afterEach(cleanup)

describe('Island & ride-through', () => {
  it('shows the island study read-only, labelled with its run date, and no Run output styling', async () => {
    mount(<IslandTab />)
    expect(await screen.findByTestId('island-table-requirements')).toBeTruthy()
    expect(screen.getByTestId('island-from').textContent).toContain('From the island study (run 2026-10-21).')
    expect(screen.getByTestId('island-from').textContent).not.toContain('Could not check')
    expect(screen.queryByTestId('control-stale')).toBeNull()
    expect(screen.queryByText(/From the latest run/)).toBeNull()
    expect(screen.queryByRole('button', { name: /Run |Apply cuts|Save island config/ })).toBeNull()
  })

  it('an unreadable freshness says it could not be checked and wears no Out of date pill (GK B (112) ask 3)', async () => {
    api.state.mockRejectedValue(boom())
    mount(<IslandTab />)
    const root = await screen.findByTestId('island-tab')
    await waitFor(() => expect(bindingOf(root)).toMatchObject({ freshness: 'unreadable' }))
    expect(screen.getByTestId('island-from').textContent)
      .toBe('From the island study (run 2026-10-21). Could not check whether it is out of date.')
    expect(screen.queryByTestId('control-stale')).toBeNull()
  })

  it('wears the Out of date pill, and no other stale wording, when the inputs moved since', async () => {
    api.state.mockResolvedValue({ stale: true, run_job: null })
    mount(<IslandTab />)
    expect((await screen.findByTestId('control-stale')).textContent).toBe('Out of date')
    expect(screen.queryByText(/stale/i)).toBeNull()
    expect(screen.getByTestId('island-from').textContent).not.toContain('Could not check')
  })

  it('shows the cuts read-only and links to Grid study to apply them', async () => {
    mount(<IslandTab />)
    fireEvent.click(await screen.findByTestId('island-cuts-open'))
    expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
  })

  it('links to the scorecard for the load-smoothing screen and copies none of it', async () => {
    mount(<IslandTab />)
    fireEvent.click(await screen.findByTestId('island-scorecard-link'))
    expect(useUIStore.getState().gridReadinessRequest).toBe(true)
    expect(api.state).toHaveBeenCalled()
  })

  it('with no island results says "Not yet available" with its why (not "Not offered"), never an empty table', async () => {
    api.island.mockResolvedValue({ config: null, study: null })
    api.islandReport.mockResolvedValue({ caveat: '', tables: [], missing: ['island_config.json'] })
    mount(<IslandTab />)
    expect((await screen.findByTestId('island-gate-why')).textContent)
      .toBe('Not yet availableThe one Run does not request this yet. The island study has not been run for this project. Run it in Grid study.')
    expect(screen.queryByTestId('island-report')).toBeNull()
    expect(screen.queryByTestId('island-table-requirements')).toBeNull()
    // The way to the study stays under the line.
    fireEvent.click(screen.getByTestId('island-run-link'))
    expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
  })

  it('does not take the island inputs a project carries for results: they alone read "Not yet available"', async () => {
    api.island.mockResolvedValue({ config: {}, study: null })      // REPORT holds only `inputs` tables
    mount(<IslandTab />)
    expect((await screen.findByTestId('island-gate-why')).textContent).toMatch(/^Not yet available/)
    expect(screen.queryByTestId('island-table-requirements')).toBeNull()
    expect(screen.queryByTestId('island-from')).toBeNull()
  })

  it('shows the island-hours tables as results even without the cost study', async () => {
    api.island.mockResolvedValue({ config: {}, study: null })
    api.islandReport.mockResolvedValue({ ...REPORT, tables: [{ ...REPORT.tables[0], id: 'freq', group: 'frequency' }] })
    mount(<IslandTab />)
    expect(await screen.findByTestId('island-from')).toBeTruthy()
  })

  it('says a project of another kind has no island study', async () => {
    api.island.mockRejectedValue(notHub())
    mount(<IslandTab />)
    await waitFor(() => expect(screen.getByTestId('control-tab-state').textContent).toContain('capacity-expansion (hub) projects'))
  })

  it('has no project to read: says so', () => {
    useUIStore.setState({ currentProject: null } as never)
    mount(<IslandTab />)
    expect(screen.getByTestId('control-tab-state').textContent).toContain('Open a project')
  })

  it('Next is Reliability when it is in scope, else Hand-off; Guided and Expert show the same', async () => {
    mount(<IslandTab />)
    fireEvent.click(await screen.findByTestId('control-next-open'))
    expect(useUIStore.getState().resultsTabRequest).toBe('adequacy')
    cleanup()
    flow.reliability = false
    useUIStore.setState({ uiMode: 'guided' } as never)
    mount(<IslandTab />)
    expect((await screen.findByTestId('control-next')).textContent).toContain('hand off')
    expect(screen.getByTestId('island-table-requirements')).toBeTruthy()
  })
})

describe('Grid-forming', () => {
  const rec = {
    label: 'heuristic screening', ledger: [], status: 'recommended', achievable: true, changed: true,
    settings: { BESS1: { model: 'gfm_droop', current: { droop_pct: 4, i_max_pu: 1.2, H_equivalent_s: 0.4 },
      recommended: { droop_pct: 2.5, i_max_pu: 1.2, H_equivalent_s: 1.2 } } },
    cases: [], capacity: [], comparison: [], simulations: 3, max_simulations: 400, margin: 0.1,
    allow_i_max: false, notes: [], excluded: [],
  }

  it('shows the recommendation, labelled heuristic, and applies only through the edit card', async () => {
    api.gfmSettings.mockResolvedValue({ state: 'ready', reason: '', recommendation: rec, recommended_at: '2026-10-22T18:55:48+00:00' })
    mount(<GridFormingTab />)
    expect(await screen.findByTestId('gfm-recommendation')).toBeTruthy()
    expect(screen.getByTestId('grid-forming-from').textContent).toContain('From the island study (run 2026-10-22).')
    expect(screen.getByTestId('grid-forming-label').textContent).toBe('Heuristic screening, not a certificate.')
    expect(screen.queryByRole('button', { name: /^Apply to the island data/ })).toBeNull()   // the card comes first
    expect(screen.getByTestId('gfm-review')).toBeTruthy()
  })

  it('says a project of another kind has no recommendation', async () => {
    api.gfmSettings.mockRejectedValue(notHub())
    mount(<GridFormingTab />)
    await waitFor(() => expect(screen.getByTestId('control-tab-state').textContent).toContain('capacity-expansion (hub) projects'))
  })

  it('a moved recommendation wears the Out of date pill', async () => {
    api.gfmSettings.mockResolvedValue({ state: 'stale', reason: 'The campus run changed; recommend them again', recommendation: rec })
    mount(<GridFormingTab />)
    expect((await screen.findByTestId('gfm-reason')).textContent).toContain('Out of date')
    expect((await screen.findByTestId('grid-forming-from')).textContent).not.toContain('Out of date')
    expect(screen.getAllByText('Out of date')).toHaveLength(1)
    expect(screen.queryByTestId('gfm-review')).toBeNull()
  })
})

// ── A5.2 S6c: the bound view (GK B S3, S4, S5) ───────────────────────────────

const bindingOf = (el: HTMLElement) => JSON.parse(el.getAttribute('data-result-binding') ?? 'null')

describe('Island: the bound view', () => {
  it('marks its root with the binding of what it renders', async () => {
    mount(<IslandTab />)
    const root = await screen.findByTestId('island-tab')
    await waitFor(() => expect(root.getAttribute('data-result-tab')).toBe('island'))
    expect(bindingOf(root)).toMatchObject({ view: 'island', study_state: 'shown', report_state: 'not_run',
      cuts_state: 'not_run', study_at: '2026-10-21T09:30:00+00:00', freshness: 'current' })
  })

  it.each([
    ['report', 'island-report-unreadable', () => api.islandReport.mockRejectedValue(boom())],
    ['cuts', 'cuts-unreadable', () => api.islandCuts.mockRejectedValue(boom())],
    ['study', 'island-study-unreadable', () => api.island
      .mockResolvedValueOnce({ config: {}, study: { model: 'hub LP' } }).mockRejectedValue(boom())],
  ])('an unreadable %s says so under its own section, never "not run"', async (_part, testId, fail) => {
    // the study's own read comes after the hub check; the report keeps something to show
    api.islandReport.mockResolvedValue({ ...REPORT, tables: [{ ...REPORT.tables[0], id: 'freq', group: 'frequency' }] })
    fail()
    mount(<IslandTab />)
    expect((await screen.findByTestId(testId)).textContent).toContain('could not be read')
    expect(screen.getByTestId(testId).textContent).toContain('Read failed')
    expect(screen.queryByTestId('island-gate-why')).toBeNull()
    expect(screen.getByTestId('island-tab').getAttribute('data-result-tab')).toBe('island')
  })

  it('shows cuts beside a study and report not run under the binding mark, never the gate (S3)', async () => {
    api.island.mockResolvedValue({ config: {}, study: null })
    api.islandCuts.mockResolvedValue({ ...CUTS, applied: [{ period: 2030, hour: 4, kind: 'inertia' }] })
    mount(<IslandTab />)
    const root = await screen.findByTestId('island-tab')
    await waitFor(() => expect(bindingOf(root)?.cuts_state).toBe('shown'))
    expect(screen.getByTestId('cuts-section')).toBeTruthy()
    expect(screen.queryByTestId('island-gate-why')).toBeNull()
  })

  it('reads no result while every part is not run: the gate, with no binding mark', async () => {
    api.island.mockResolvedValue({ config: {}, study: null })
    mount(<IslandTab />)
    expect(await screen.findByTestId('island-gate-why')).toBeTruthy()
    expect(screen.getByTestId('island-tab').getAttribute('data-result-binding')).toBeNull()
  })

  it('a campus run that moved while the view was read says so, never "Not available for this project"', async () => {
    api.island.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { detail: {
      error_kind: 'island_run_changed', message: 'The campus or island study changed while Island was read. Read it again.' } } } }))
    mount(<IslandTab />)
    expect(await screen.findByText(/changed while Island was read/)).toBeTruthy()
    expect(screen.queryByText('Not available for this project')).toBeNull()
  })

  describe.each(REPORT_CASES.cases)('the shared report case $name (GK B S5)', c => {
    it('the server rule and the tab agree', async () => {
      expect(islandReportShown(c.report)).toBe(c.shown)
      api.island.mockResolvedValue({ config: {}, study: null })
      // the shared table names only what the rule reads; the report view needs each table whole
      const tables = (c.report.tables ?? []).map((t, i) =>
        ({ ...REPORT.tables[0], group: undefined, id: `t${i}`, ...(typeof t === 'object' ? t : {}) }))
      api.islandReport.mockResolvedValue({ caveat: '', missing: [], ...c.report, ...(c.report.tables ? { tables } : {}) })
      mount(<IslandTab />)
      if (c.shown) {
        const root = await screen.findByTestId('island-tab')
        await waitFor(() => expect(bindingOf(root)?.report_state).toBe('shown'))
        expect(screen.queryByTestId('island-gate-why')).toBeNull()
      } else {
        expect(await screen.findByTestId('island-gate-why')).toBeTruthy()
      }
    })
  })
})

describe('Grid-forming: the bound view', () => {
  const GFM = { state: 'ready', reason: '', recommendation: null, recommended_at: null, applied: null }

  it('marks its root with the binding, and with nothing run still renders both sections', async () => {
    api.gfmSettings.mockResolvedValue({ ...GFM, state: 'not_run', reason: 'No campus run yet.' })
    mount(<GridFormingTab />)
    const root = await screen.findByTestId('grid-forming-tab')
    expect(root.getAttribute('data-result-tab')).toBe('grid_forming')
    expect(bindingOf(root)).toMatchObject({ view: 'grid_forming', gfm_state: 'not_run', control_strategy_state: 'not_run' })
    expect(screen.getByTestId('gfm-section')).toBeTruthy()
    expect(screen.getByTestId('cs-section')).toBeTruthy()
  })

  it.each([
    ['gfm', 'gfm-unreadable', () => api.gfmSettings.mockResolvedValueOnce(GFM).mockRejectedValue(boom())],
    ['control_strategy', 'cs-unreadable', () => api.controlStrategy.mockRejectedValue(boom())],
  ])('an unreadable %s says so under its own section, never "not run"', async (part, testId, fail) => {
    api.gfmSettings.mockResolvedValue(GFM)
    fail()
    mount(<GridFormingTab />)
    expect((await screen.findByTestId(testId)).textContent).toContain('could not be read')
    expect(bindingOf(screen.getByTestId('grid-forming-tab'))[`${part}_state`]).toBe('unreadable')
  })

  it('renders the bound settings and never fetches them itself', async () => {
    api.gfmSettings.mockResolvedValue(GFM)
    mount(<GridFormingTab />)
    await screen.findByTestId('grid-forming-tab')
    // the bound view's two reads (the hub check and the part), none from the section
    expect(api.gfmSettings).toHaveBeenCalledTimes(2)
    expect(api.controlStrategy).toHaveBeenCalledTimes(1)
  })
})


describe('Grid-forming with nothing run (GK B (110))', () => {
  it('shows no value of a part whose state is not_run', async () => {
    api.gfmSettings.mockResolvedValue({ state: 'not_run', reason: 'Run the campus study first.', recommendation: null,
      recommended_at: null, applied: null })
    mount(<GridFormingTab />)
    const root = await screen.findByTestId('grid-forming-tab')
    expect(bindingOf(root)).toMatchObject({ gfm_state: 'not_run', control_strategy_state: 'not_run' })
    expect(screen.queryByTestId('grid-forming-from')).toBeNull()
    expect(screen.queryByTestId('cs-proposal')).toBeNull()
    expect(screen.queryByTestId('cs-unreadable')).toBeNull()
    expect(screen.queryByTestId('gfm-unreadable')).toBeNull()
  })
})

describe('the sections\' `shown` prop (GK B (110))', () => {
  const GFM = { state: 'not_run', reason: 'Bound reason.', recommendation: null, recommended_at: null, applied: null }

  it.each([
    ['cuts', () => <CampusIslandCutsSection name="Hub A" mode="read" shown={{ data: CUTS as never, state: 'not_run' }} />,
      () => api.islandCuts],
    ['gfm', () => <CampusIslandGfmSection name="Hub A" shown={{ data: GFM as never, state: 'not_run' }} />,
      () => api.gfmSettings],
    ['control strategy', () => <CampusControlStrategySection name="Hub A" shown={{ data: CS_NOT_RUN as never, state: 'not_run' }} />,
      () => api.controlStrategy],
  ])('given, the %s section renders the bound payload and makes no fetch of its own', async (_n, el, read) => {
    mount(el())
    await new Promise(r => setTimeout(r, 50))
    expect(read()).not.toHaveBeenCalled()
  })

  it('given, the gfm section shows the bound words, not a fetched answer', async () => {
    api.gfmSettings.mockResolvedValue({ ...GFM, reason: 'Fetched reason.' })
    mount(<CampusIslandGfmSection name="Hub A" shown={{ data: GFM as never, state: 'not_run' }} />)
    expect((await screen.findByTestId('gfm-reason')).textContent).toContain('Bound reason.')
    expect(screen.queryByText(/Fetched reason/)).toBeNull()
  })

  it.each([
    ['cuts', () => <CampusIslandCutsSection name="Hub A" mode="read" />, () => api.islandCuts],
    ['gfm', () => <CampusIslandGfmSection name="Hub A" />, () => api.gfmSettings],
    ['control strategy', () => <CampusControlStrategySection name="Hub A" />, () => api.controlStrategy],
  ])('without it, the %s section reads its own route as before', async (_n, el, read) => {
    api.gfmSettings.mockResolvedValue(GFM)
    mount(el())
    await waitFor(() => expect(read()).toHaveBeenCalledWith('Hub A'))
  })
})
