import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import type { ControlStrategyState, IslandReport } from '../../api/campusElectrical'
import { SCREENING_LINE } from '../controlStrategyWords'

const api = vi.hoisted(() => ({ islandReport: vi.fn(), state: vi.fn(), controlStrategy: vi.fn() }))
vi.mock('../../api/campusElectrical', async (orig) => {
  const actual = await orig<typeof import('../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, islandReport: api.islandReport, state: api.state,
    controlStrategy: api.controlStrategy } }
})
const scope = vi.hoisted(() => ({ inScope: true }))
vi.mock('../../components/flowScope/useFlowScope', async (orig) => ({
  ...(await orig<typeof import('../../components/flowScope/useFlowScope')>()),
  useInScope: () => scope.inScope,
}))
vi.mock('../../components/flowScope/ScopeCards', () => ({
  AddToScope: ({ testId }: { testId: string }) => <span data-testid={testId}>Outside scope · Add</span>,
}))
import { ControlChapter, controlFindings } from './ControlChapter'

const table = (id: string, columns: string[], rows: unknown[][]) =>
  ({ id, group: 'study' as const, title: id, model: 'hub LP', caveat: '', columns, rows, assumed_rows: [] })
const REPORT: IslandReport = { caveat: '', missing: [], tables: [
  table('costs', ['scenario', 'status', 'objective', 'cost of island capability'],
    [['baseline (no island rows)', 'ok', 3473806, 0], ['island', 'ok', 3657931, 184125]]),
  table('binding', ['scenario', 'row', 'hours binding', 'sum of duals'], [['island', 'reserve', 3, 12.5]]),
] }

const PROPOSAL: ControlStrategyState = {
  state: 'ready', reason: '', cause: null, label: 'screening; confirm in EMT/RMS',
  rows: [{
    unit: 'BESS1', bus: 'B1', escr_worst: 2.43, band: 'weak', near_edge: false, mode: 'gfm_droop',
    q_mode: 'inherent_qv', q_droop_pct: 4, gfm_droop_pct_range: [2, 12], h_s_range: [0.5, 10], i_max_pu: 1.2,
    rules: ['R5'], sources: ['generic engineering reference'], note: 'screening; confirm in EMT/RMS',
    pypsa_name: 'bess', component: 'StorageUnit',
  }],
  poc: null, escr_eff: { B1: 3.41 }, reachable: true, ledger: [], missing: [], k_gfm_assumed: [], cut_off: [],
  loss: null, applied: null,
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ControlChapter /></QueryClientProvider>)
}

beforeEach(() => {
  scope.inScope = true
  api.state.mockResolvedValue({ stale: false })
  api.controlStrategy.mockResolvedValue({ ...PROPOSAL, state: 'not_run', rows: [], poc: null, reason: 'Run the campus study first' })
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided' }) })
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ControlChapter (control-strategy 06)', () => {
  it('reads the cost of island capability and the limits reached from the report', () => {
    expect(controlFindings(REPORT)).toEqual({
      costs: [{ scenario: 'island', eur: 184125, status: 'ok', checked: true }], limits: 1, reasons: [] })
    expect(controlFindings({ ...REPORT, tables: [] })).toBeNull()
    expect(controlFindings(null)).toBeNull()
    expect(controlFindings({} as IslandReport)).toBeNull()
  })

  const WHY = 'Every battery and generator the island limits could size has a fixed size, so the study applied no island limit.'
  const COSTS = ['scenario', 'status', 'objective', 'cost of island capability', 'reason']
  const BINDING = ['scenario', 'row', 'hours binding', 'sum of duals']
  const BASELINE = ['baseline (no island rows)', 'ok', 100, 0, null]
  const study = (costs: unknown[][], binding: unknown[][] = []): IslandReport => ({ caveat: '', missing: [],
    tables: [table('costs', COSTS, [BASELINE, ...costs]), table('binding', BINDING, binding)] })

  it('a study that checked nothing: "not checked", its reason once, and no word on limits or euros', async () => {
    api.islandReport.mockResolvedValue(study(
      [['seamless', 'Not checked', null, null, WHY], ['ups_bridged', 'Not checked', null, null, WHY]],
      [['seamless', 'Not checked', null, null], ['ups_bridged', 'Not checked', null, null]]))
    mount()
    const costs = await screen.findByTestId('hub-chapter-control-costs')
    expect([...costs.querySelectorAll('li')].map(li => li.textContent)).toEqual(['Seamless: not checked', 'UPS-bridged: not checked'])
    expect(screen.getAllByTestId('hub-chapter-control-reason').map(p => p.textContent)).toEqual([WHY])
    expect(costs.compareDocumentPosition(screen.getByTestId('hub-chapter-control-reason'))
      & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.queryByTestId('hub-chapter-control-limits')).toBeNull()
    expect(screen.getByTestId('hub-chapter-control-tile').textContent).not.toMatch(/€|limit was reached/)
  })

  it('says no limit was reached only when every scenario was checked and its duals read', () => {
    const ok = ['seamless', 'ok', 110, 10, null]
    expect(controlFindings(study([['seamless', 'Fuel too small', 110, 10, 'Too small.']]))!.limits).toBeNull()
    expect(controlFindings(study([ok]))!.limits).toBe(0)
    expect(controlFindings(study([ok], [['seamless', 'A mixed-integer solve has no duals', null, null]]))!.limits).toBeNull()
    expect(controlFindings(study([ok, ['ups_bridged', 'Not checked', null, null, WHY]],
      [['ups_bridged', 'Not checked', null, null]]))!.limits).toBeNull()
    expect(controlFindings(study([ok, ['ups_bridged', 'Not checked', null, null, WHY]],
      [['seamless', 'reserve', 3, 12.5], ['ups_bridged', 'Not checked', null, null]]))!.limits).toBe(1)
  })

  it('counts a refused scenario as unchecked, and an infeasible one as a finding with its reason', async () => {
    api.islandReport.mockResolvedValue(study([['seamless', 'Infeasible', null, null, 'No plan meets the limits.'],
      ['ups_bridged', 'Refused', null, null, 'It needs pickup blocks.']]))
    mount()
    const costs = await screen.findByTestId('hub-chapter-control-costs')
    expect([...costs.querySelectorAll('li')].map(li => li.textContent)).toEqual(['Seamless: infeasible', 'UPS-bridged: refused'])
    expect(controlFindings(await api.islandReport())!.costs.map(c => c.checked)).toEqual([true, false])
  })

  it('shows the island study and opens its detail in Expert', async () => {
    api.islandReport.mockResolvedValue(REPORT)
    mount()
    expect((await screen.findByTestId('hub-chapter-control-costs')).textContent).toBe('Island: €\u00a0184\u00a0k')
    expect(screen.getByTestId('hub-chapter-control-limits').textContent).toBe('1 island limit was reached.')
    fireEvent.click(screen.getByTestId('hub-chapter-control-open'))
    expect(screen.getByTestId('hub-chapter-control-open').textContent).toBe('Open in Expert ›')
    expect(useUIStore.getState().uiMode).toBe('expert')
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
  })

  it('names each scenario in the words Expert uses ("Seamless", not "seamless")', async () => {
    api.islandReport.mockResolvedValue({ ...REPORT, tables: [
      table('costs', ['scenario', 'status', 'objective', 'cost of island capability'],
        [['baseline (no island rows)', 'ok', 1, 0], ['seamless', 'ok', 2, 1000], ['ups_bridged', 'ok', 3, 2000]]),
    ] })
    mount()
    const items = (await screen.findByTestId('hub-chapter-control-costs')).querySelectorAll('li')
    expect([...items].map(li => li.textContent?.split(':')[0])).toEqual(['Seamless', 'UPS-bridged'])
  })

  it('shows its figures in the same inner tile as the other chapters', async () => {
    api.islandReport.mockResolvedValue(REPORT)
    mount()
    const tile = await screen.findByTestId('hub-chapter-control-tile')
    expect(tile.className).toContain('rounded-[8px] border border-border bg-bg-2')
    expect(tile.contains(screen.getByTestId('hub-chapter-control-costs'))).toBe(true)
  })

  it('marks the figures out of date after an edit, as Expert does', async () => {
    api.islandReport.mockResolvedValue(REPORT)
    api.state.mockResolvedValue({ stale: true })
    mount()
    expect((await screen.findByTestId('hub-chapter-control-stale')).textContent).toContain('Out of date')
    expect(screen.getByTestId('hub-chapter-control-costs').className).toContain('opacity-60')
  })

  it('carries no out-of-date mark while the study is current', async () => {
    api.islandReport.mockResolvedValue(REPORT)
    mount()
    await screen.findByTestId('hub-chapter-control-costs')
    await new Promise(r => setTimeout(r, 0))
    expect(api.state).toHaveBeenCalledWith('Demo')
    expect(screen.queryByTestId('hub-chapter-control-stale')).toBeNull()
  })

  it('stays visible, greyed, with "Outside scope · Add" when Control is out of scope (RC3)', async () => {
    scope.inScope = false
    api.islandReport.mockResolvedValue(REPORT)
    mount()
    await screen.findByTestId('hub-chapter-control-out-of-scope')
    expect(screen.queryByTestId('hub-chapter-control-open')).toBeNull()
    expect(screen.getByTestId('hub-chapter-control').className).toContain('opacity-60')
  })

  it('is absent with no island study and no control proposal yet (not_run)', async () => {
    api.islandReport.mockRejectedValue(new Error('409'))
    mount()
    await new Promise(r => setTimeout(r, 0))
    expect(api.controlStrategy).toHaveBeenCalled()
    expect(screen.queryByTestId('hub-chapter-control')).toBeNull()
  })

  it('says why there is no proposal when the last run has no grid-strength result', async () => {
    const reason = 'Does not apply: the connection to the grid is normally open, so there is no grid strength to base this control on.'
    api.islandReport.mockRejectedValue(new Error('409'))
    api.controlStrategy.mockResolvedValue({ ...PROPOSAL, state: 'not_evaluated', rows: [], poc: null, cause: 'open_connection', reason })
    mount()
    expect((await screen.findByTestId('cs-state')).textContent).toBe(reason)
  })

  it('says that the last campus run cannot be read, and shows no exception text', async () => {
    api.islandReport.mockRejectedValue(new Error('409'))
    api.controlStrategy.mockRejectedValue({ isAxiosError: true, response: { status: 422, data: { detail: {
      error_kind: 'control_strategy_input_unreadable', message: 'cannot be read: Expecting value: line 1' } } } })
    mount()
    expect((await screen.findByTestId('cs-error')).textContent)
      .toBe('Not available: the campus file or the results of the last campus run cannot be read. Run the grid checks again.')
  })

  it('a state this page does not know shows the chapter, no proposal and no "run the study first"', async () => {
    api.islandReport.mockRejectedValue(new Error('409'))
    api.controlStrategy.mockResolvedValue({ ...PROPOSAL, state: 'new_state' as never })
    mount()
    expect((await screen.findByTestId('cs-state')).textContent).toBe('Not available: the state of this proposal could not be read.')
    expect(screen.queryByTestId('cs-proposal')).toBeNull()
  })

  it('shows the heading and the control proposal with no island study', async () => {
    api.islandReport.mockRejectedValue(new Error('409'))
    api.controlStrategy.mockResolvedValue(PROPOSAL)
    mount()
    expect((await screen.findByTestId('cs-line-BESS1')).textContent)
      .toBe('BESS1: grid-forming (droop). Grid strength at its bus goes from 2.4 to 3.4 when it is grid-forming.')
    expect(screen.getByTestId('hub-chapter-control').textContent).toMatch(/^Control/)
    expect(screen.queryByTestId('hub-chapter-control-tile')).toBeNull()
    expect(screen.queryByTestId('hub-chapter-control-open')).toBeNull()
  })

  it('Guided: shows the control proposal below the island findings, in plain words', async () => {
    api.islandReport.mockResolvedValue(REPORT)
    api.controlStrategy.mockResolvedValue(PROPOSAL)
    mount()
    expect((await screen.findByTestId('cs-line-BESS1')).textContent)
      .toBe('BESS1: grid-forming (droop). Grid strength at its bus goes from 2.4 to 3.4 when it is grid-forming.')
    expect(screen.getByTestId('cs-screening').textContent).toBe(SCREENING_LINE)
    expect(SCREENING_LINE).toBe('Screening only: confirm it in a detailed grid study.')
    expect(screen.queryByTestId('cs-expert')).toBeNull()
    expect(screen.getByTestId('hub-chapter-control').textContent).not.toMatch(/ESCR|GFM|GFL/)
    fireEvent.click(screen.getByTestId('cs-unit-BESS1'))
    expect(useUIStore.getState().flowReturn?.label).toBe('Control')
  })
})
