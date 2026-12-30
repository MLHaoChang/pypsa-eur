// W10 R2: the Grid card's two study tabs. They read what the grid studies hold and
// say plainly when the project is the wrong kind or the study has not run.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { useScorecardOpen } from '../../components/gridReadiness/GridReadinessScorecard'
import type { CampusState } from '../../api/campusElectrical'

const api = vi.hoisted(() => ({
  campusState: vi.fn(), gsStatus: vi.fn(), gsCapacity: vi.fn(), gsConnection: vi.fn(), schedule: vi.fn(),
}))
vi.mock('../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../api/campusElectrical')>('../../api/campusElectrical')
  return { ...real, campusApi: { ...real.campusApi, state: api.campusState, equipmentSchedule: api.schedule } }
})
// A5.2 S6d: Electrical design reads one bound view, built here from the route mocks.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/gridspine', async () => {
  const real = await vi.importActual<typeof import('../../api/gridspine')>('../../api/gridspine')
  return { ...real, gridspineApi: { ...real.gridspineApi, status: api.gsStatus, capacity: api.gsCapacity, connection: api.gsConnection } }
})
vi.mock('../../components/flowScope/useFlowScope', () => ({
  useFlowScope: () => ({ scope: { version: 1, groups: ['grid'], options: {}, source: 'project', preset_id: 'p' }, isSuccess: true }),
}))

import { GridCodeTab, ElectricalDesignTab } from './GridStudyTabs'

const hubState = (results: boolean): CampusState => ({
  campus_yaml: 'campus:\n', skipped: [], profiles: {}, settings: null, stale: false, hub_cost: null, hub_cost_reason: null,
  results: results ? {
    selection: [{ period: 2030, hour: 158, reasons: ['max_consumption_mw'] }],
    transformers: [{ group: 'GRID_IMPORT', units: 1, unit_rating_mva: 50, max_s_intact_mva: 43, max_s_n1_mva: 0,
      required_unit_mva: 51, recommended_unit_mva: 63, adequate: false, worst_period: 2030, worst_hour: 158,
      unconverged_hours: 0, margin: 0.2, n_minus_1: false }],
    compensation: [{ direction: 'capacitive', required_mvar: 3.4, recommended_mvar: 5, worst_period: 2030, worst_hour: 112, margin: 0.2 }],
    short_circuit: [],
    compliance: [{ check: 'pcc_voltage', status_as_is: 'pass', status_with_measures: 'not_rechecked', value: 1, limit: 0.9,
      unit: 'pu', worst_period: 2030, worst_hour: 0, clause: 'DCC', source: 'code', detail: 'x' }],
    requirement: { q_limit_mvar: 13, clause: 'c', source: 'assumed', profile: 'p', pf: 0.95, p_ref_mw: 40, p_ref_from: 'peak' },
    investment: null, cost: null, compliance_invested: null, history: null, unresolved: null, scope: null,
  } : null,
}) as unknown as CampusState

const notStudy = () => Object.assign(new Error('x'), { response: { status: 409 } })
const notHub = () => Object.assign(new Error('x'),
  { response: { status: 409, data: { detail: { error_kind: 'campus_wrong_project_kind', message: 'Not a hub.' } } } })
const SCHEDULE = { rows: [{ kind: 'switchgear', kind_label: 'Switchgear', asset: 'IT_BUS switchgear',
  location: 'IT_BUS (11 kV)', rating: 31.5, unit: 'kA', quantity: 1, governing: 'thermal', source: 'computed',
  declared_rating: null, declared_unit: null, flag: null, library_id: 'sg', capex_eur: 1 }],
  assumptions: [], missing: [], stale: false }

function mount(el: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{el}</QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Hub A', activeSlidePanel: null, uiMode: 'expert', fieldDrawer: null } as never)
  Object.values(api).forEach(f => f.mockReset())
  api.gsStatus.mockRejectedValue(notStudy())
  api.schedule.mockResolvedValue(SCHEDULE)
})
afterEach(cleanup)

describe('Grid code & connection', () => {
  it('shows the campus PCC compliance of a hub project, labelled as the Grid study', async () => {
    api.campusState.mockResolvedValue(hubState(true))
    mount(<GridCodeTab />)
    expect(await screen.findByTestId('compliance-pcc_voltage')).toBeTruthy()
    expect(screen.getByTestId('campus-tab-from').textContent).toBe('From the Grid study (latest run).')
    // The electrical design is the other tab's.
    expect(screen.queryByTestId('trafo-GRID_IMPORT')).toBeNull()
  })

  it('says that checks with purchases from before every hour was checked are out of date', async () => {
    const older = hubState(true)
    api.campusState.mockResolvedValue({ ...older, results: { ...older.results!, investment_out_of_date: true,
      compliance_invested: [{ ...older.results!.compliance[0], status_with_measures: 'pass' }] } } as unknown as CampusState)
    mount(<GridCodeTab />)
    expect((await screen.findByTestId('grid-code-out-of-date')).textContent).toMatch(/^Out of date: .*critical hours only/)
    const [, asIs, withAssets] = screen.getByTestId('compliance-pcc_voltage').querySelectorAll('td')
    expect([asIs.textContent, withAssets.textContent]).toEqual(['passWorst 1 pu', 'out of date'])
  })

  it('says not run yet, with one link to the Grid study, instead of an empty table', async () => {
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    const link = await screen.findByText('Run the grid checks in Grid study ›')
    expect(screen.queryByTestId('compliance-pcc_voltage')).toBeNull()
    fireEvent.click(link)
    expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
  })

  it('points to the scorecard, its one home', async () => {
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    fireEvent.click(await screen.findByTestId('grid-code-scorecard-link'))
    expect(useUIStore.getState().activeSlidePanel).toBe('issues')
  })

  it('in Guided, opens the Run-the-grid-checks link in place without flipping the mode', async () => {
    useUIStore.setState({ uiMode: 'guided' } as never)
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    fireEvent.click(await screen.findByText('Run the grid checks in Grid study ›'))
    expect(useUIStore.getState().uiMode).toBe('guided')
    expect(useUIStore.getState().fieldDrawer?.panel).toBe('campusStudy')
  })

  it('the Run-the-grid-checks link leaves a Back pill to Grid code & connection', async () => {
    useUIStore.setState({ uiMode: 'expert', flowReturn: null } as never)
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    fireEvent.click(await screen.findByText('Run the grid checks in Grid study ›'))
    expect(useUIStore.getState().flowReturn?.label).toBe('Grid code & connection')
  })

  it('in Expert, the scorecard link opens Issues and asks to scroll to the group', async () => {
    useUIStore.setState({ uiMode: 'expert', gridReadinessRequest: false } as never)
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    fireEvent.click(await screen.findByTestId('grid-code-scorecard-link'))
    expect(useUIStore.getState().gridReadinessRequest).toBe(true)
  })

  it('in Guided, the scorecard link opens the Site card with the scorecard expanded, in place', async () => {
    useUIStore.setState({ uiMode: 'guided', activeSlidePanel: null } as never)
    useScorecardOpen.setState({ open: {} })
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    fireEvent.click(await screen.findByTestId('grid-code-scorecard-link'))
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.activeSlidePanel).toBe('hubDesign')
    expect(ui.activeSection).toBe('connection')
    expect(useScorecardOpen.getState().open['guided:card']).toBe(true)
  })

  it('reads a planning → dynamics project through its capacity and assessment tables, without their actions', async () => {
    api.gsStatus.mockResolvedValue({ status: 'completed' })
    api.gsCapacity.mockResolvedValue({ hours: [3], buses: ['B1'], rows: [
      { bus: 'B1', hour: 3, kind: 'load', capacity_mw: 120, dc_estimate_mw: 130, binding_kind: 'thermal',
        binding_element: 'L1', binding_contingency: null, binding_preexisting: false, method: 'ac' }] })
    api.gsConnection.mockResolvedValue({ rows: [] })
    mount(<GridCodeTab />)
    expect(await screen.findByTestId('capacity-row-B1')).toBeTruthy()
    expect(screen.getByTestId('grid-tab-from').textContent).toContain('planning → dynamics study (latest run)')
    expect(screen.queryByLabelText('Compute AC capacity at B1')).toBeNull()
    expect(screen.queryByText('Assess')).toBeNull()
    expect(api.campusState).not.toHaveBeenCalled()
  })

  it('says a planning → dynamics study has not run, not an empty capacity table', async () => {
    api.gsStatus.mockResolvedValue({ status: 'pending' })
    mount(<GridCodeTab />)
    expect(await screen.findByText('Not run yet')).toBeTruthy()
    expect(screen.getByText('The planning → dynamics study has not finished.')).toBeTruthy()
    expect(screen.queryByTestId('capacity-section')).toBeNull()
  })

  it('says a running planning → dynamics study is running, without an action', async () => {
    api.gsStatus.mockResolvedValue({ status: 'running' })
    mount(<GridCodeTab />)
    expect(await screen.findByText('Running')).toBeTruthy()
    expect(screen.getByText('The planning → dynamics study is still going.')).toBeTruthy()
    expect(screen.queryByText('Open Planning → dynamics ›')).toBeNull()
  })

  it('next step is Hand-off while Control is outside the scope', async () => {
    api.campusState.mockResolvedValue(hubState(false))
    mount(<GridCodeTab />)
    expect((await screen.findByTestId('grid-next')).textContent).toContain('Next: hand off')
  })
})

describe('Electrical design', () => {
  it('shows transformers and compensation but not the PCC compliance table', async () => {
    api.campusState.mockResolvedValue(hubState(true))
    mount(<ElectricalDesignTab />)
    expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    expect(screen.getByTestId('comp-capacitive')).toBeTruthy()
    expect(screen.queryByTestId('compliance-pcc_voltage')).toBeNull()
  })

  it('names the project kind that has an electrical design', async () => {
    api.gsStatus.mockResolvedValue({ status: 'completed' })
    mount(<ElectricalDesignTab />)
    expect(await screen.findByText(/comes from the campus study of a capacity-expansion/)).toBeTruthy()
    expect(api.campusState).not.toHaveBeenCalled()
  })

  it('answers a non-hub project in words', async () => {
    api.campusState.mockRejectedValue(notHub())
    mount(<ElectricalDesignTab />)
    await waitFor(() => expect(screen.getByTestId('campus-tab-state')).toBeTruthy())
    expect(await screen.findByText('Not available for this project')).toBeTruthy()
    await act(async () => {})
  })
})

describe('Electrical design proves what it displayed (A5.2 S6d)', () => {
  const root = () => document.querySelector<HTMLElement>('[data-result-tab="electrical_design"]')

  it('wears the bound view on its root, with each part shown', async () => {
    api.campusState.mockResolvedValue(hubState(true))
    mount(<ElectricalDesignTab />)
    expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    expect(await screen.findByTestId('switchgear-IT_BUS')).toBeTruthy()
    const b = JSON.parse(root()!.dataset.resultBinding!)
    expect(b).toMatchObject({ view: 'electrical_design', state_state: 'shown', equipment_schedule_state: 'shown' })
    expect(screen.getByTestId('switchgear-open-schedule').textContent).toBe('View the equipment schedule \u203a')
  })

  it('an unreadable campus state says so in its place, never "Not run yet", and keeps the schedule', async () => {
    api.campusState.mockRejectedValue(new Error('disk'))
    mount(<ElectricalDesignTab />)
    const line = await screen.findByTestId('campus-tab-unreadable')
    expect(line.textContent).toContain('The electrical design could not be read. Try again in a moment.')
    expect(screen.queryByText('Not run yet')).toBeNull()
    // No campus state read: never shown as a current run (no "latest run" line, no banner either way).
    expect(screen.queryByTestId('campus-tab-from')).toBeNull()
    expect(screen.queryByTestId('campus-results-stale')).toBeNull()
    expect(screen.getByTestId('switchgear-IT_BUS')).toBeTruthy()
    expect(JSON.parse(root()!.dataset.resultBinding!).state_state).toBe('unreadable')
  })

  it('an unreadable schedule says so under the switchgear heading, never an empty table, and keeps the rest', async () => {
    api.campusState.mockResolvedValue(hubState(true))
    api.schedule.mockRejectedValue(new Error('disk'))
    mount(<ElectricalDesignTab />)
    const line = await screen.findByTestId('switchgear-unreadable')
    expect(line.textContent).toContain('The equipment schedule could not be read. Try again in a moment.')
    expect(screen.queryByTestId('switchgear-chosen-none')).toBeNull()
    expect(screen.getByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    expect(screen.getByTestId('switchgear-open-schedule')).toBeTruthy()
  })

  it('both parts unreadable: the tab still renders, each part in its own words', async () => {
    api.campusState.mockRejectedValue(new Error('disk'))
    api.schedule.mockRejectedValue(new Error('disk'))
    mount(<ElectricalDesignTab />)
    expect(await screen.findByTestId('campus-tab-unreadable')).toBeTruthy()
    expect(screen.getByTestId('switchgear-unreadable')).toBeTruthy()
    expect(screen.queryByText('Not run yet')).toBeNull()
  })

  it('a campus state not run is the gate, whatever the schedule says', async () => {
    api.campusState.mockResolvedValue(hubState(false))
    mount(<ElectricalDesignTab />)
    expect(await screen.findByText('Not run yet')).toBeTruthy()
    expect(screen.queryByTestId('switchgear-chosen')).toBeNull()
    expect(root()).toBeNull()
  })

  it('keeps polling while not run, so a first run that ends shows its results without a remount', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      api.campusState.mockResolvedValue(hubState(false))
      mount(<ElectricalDesignTab />)
      expect(await screen.findByText('Not run yet')).toBeTruthy()
      api.campusState.mockResolvedValue(hubState(true))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
      expect(screen.queryByText('Not run yet')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('one refused poll does not end the wait for a first run', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign')
    try {
      api.campusState.mockResolvedValue(hubState(false))
      mount(<ElectricalDesignTab />)
      expect(await screen.findByText('Not run yet')).toBeTruthy()
      spy.mockRejectedValueOnce(Object.assign(new Error('moved'), {
        response: { status: 409, data: { detail: { error_kind: 'electrical_design_run_changed',
          message: 'The campus study changed while Electrical design was read. Read it again.' } } } }))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      await waitFor(() => expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again'))
      api.campusState.mockResolvedValue(hubState(true))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  it('keeps polling while the campus state is unreadable, so the results show once it reads', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      api.campusState.mockRejectedValue(new Error('disk'))
      mount(<ElectricalDesignTab />)
      expect(await screen.findByTestId('campus-tab-unreadable')).toBeTruthy()
      api.campusState.mockResolvedValue(hubState(true))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    } finally {
      vi.useRealTimers()
    }
  })

  it('the stale banner keeps its words from the bound state', async () => {
    api.campusState.mockResolvedValue({ ...hubState(true), stale: true })
    mount(<ElectricalDesignTab />)
    expect((await screen.findByTestId('campus-results-stale')).textContent)
      .toContain("The campus file, the project or the app's own checks have changed since this run.")
  })

  it('a campus run that moved while read is said as it is, not as another project kind', async () => {
    api.campusState.mockResolvedValue(hubState(true))
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign').mockRejectedValue(Object.assign(new Error('moved'), {
      response: { status: 409, data: { detail: { error_kind: 'electrical_design_run_changed',
        message: 'The campus study changed while Electrical design was read. Read it again.' } } } }))
    mount(<ElectricalDesignTab />)
    await waitFor(() => expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again'))
    expect(screen.queryByText('Not available for this project')).toBeNull()
    spy.mockRestore()
  })

  it('keeps polling the bound view while a campus run is going', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      api.campusState.mockResolvedValue({ ...hubState(true), run_in_progress: true })
      mount(<ElectricalDesignTab />)
      await screen.findByTestId('campus-run-pending')
      const reads = api.campusState.mock.calls.length
      await act(async () => { await vi.advanceTimersByTimeAsync(1600) })
      await waitFor(() => expect(api.campusState.mock.calls.length).toBeGreaterThan(reads))
    } finally {
      vi.useRealTimers()
    }
  })

  const moved = () => Object.assign(new Error('moved'), {
    response: { status: 409, data: { detail: { error_kind: 'electrical_design_run_changed',
      message: 'The campus study changed while Electrical design was read. Read it again.' } } } })

  it('a refused first read keeps its line while the next read is in flight', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const slowRefusal = () => new Promise<never>((_, reject) => { setTimeout(() => reject(moved()), 300) })
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign')
      .mockImplementationOnce(slowRefusal).mockImplementationOnce(slowRefusal)
    try {
      mount(<ElectricalDesignTab />)
      expect((await screen.findByTestId('campus-tab-state')).textContent).toBe('Loading…')
      await act(async () => { await vi.advanceTimersByTimeAsync(400) })
      await waitFor(() => expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again'))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(spy).toHaveBeenCalledTimes(2)
      expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again')
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  it('a refused first read is read again, so the results show', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign').mockRejectedValueOnce(moved())
    try {
      api.campusState.mockResolvedValue(hubState(true))
      mount(<ElectricalDesignTab />)
      await waitFor(() => expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again'))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  it('a refused refresh of shown results is read again, so they show again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign')
    try {
      api.campusState.mockResolvedValue(hubState(true))
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      render(<QueryClientProvider client={client}><ElectricalDesignTab /></QueryClientProvider>)
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
      spy.mockRejectedValueOnce(moved())
      await act(async () => { await client.invalidateQueries() })
      await waitFor(() => expect(screen.getByTestId('campus-tab-state').textContent).toContain('Read it again'))
      await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
      expect(await screen.findByTestId('trafo-GRID_IMPORT')).toBeTruthy()
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  it('a project that is not a hub is read once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { displayedResultsApi } = await import('../../api/displayedResults')
    const spy = vi.spyOn(displayedResultsApi, 'electricalDesign')
    try {
      api.campusState.mockRejectedValue(notHub())
      mount(<ElectricalDesignTab />)
      expect(await screen.findByText('Not available for this project')).toBeTruthy()
      await act(async () => { await vi.advanceTimersByTimeAsync(20000) })
      expect(spy).toHaveBeenCalledTimes(1)
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  it('an unreadable state beside a schedule not run shows no switchgear table', async () => {
    const { SCHEDULE_NOT_RUN } = await import('../../test/displayedFromRoutes')
    api.campusState.mockRejectedValue(new Error('disk'))
    api.schedule.mockResolvedValue(SCHEDULE_NOT_RUN)
    mount(<ElectricalDesignTab />)
    expect(await screen.findByTestId('campus-tab-unreadable')).toBeTruthy()
    expect(screen.queryByTestId('switchgear-chosen')).toBeNull()
  })
})
