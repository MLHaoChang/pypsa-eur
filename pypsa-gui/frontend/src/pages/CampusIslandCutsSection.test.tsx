// The frequency cuts in the island section (campus island plan, I7; owner Q6).
// It holds the section to the backend's contract:
// - what no cut can fix is stated;
// - each proposed cut shows what it bounds, by how much, and its estimate
//   labelled as one; a cut the hub cannot take shows why, and no estimate;
// - Apply starts the loop, the job is polled while it runs, and the cuts and
//   the report are read again when it ends; Cancel asks it to stop;
// - the trials and the applied cuts are listed, and cuts can be taken back;
// - W10 R3: Results › Control shows them read-only (mode "read"), Grid study keeps the loop and
//   the take-back (mode "actions"); neither repeats the other's half.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { CutJobRecord, IslandCuts, ProposedCut } from '../api/campusElectrical'
import { NOT_CALCULATED } from '../api/campusElectrical'
import CampusIslandCutsSection, { newSearchConfirm } from './CampusIslandCutsSection'

const api = vi.hoisted(() => ({
  islandCuts: vi.fn(), applyIslandCuts: vi.fn(), islandCutsStatus: vi.fn(), cancelIslandCuts: vi.fn(),
  removeIslandCut: vi.fn(), clearIslandCuts: vi.fn(), islandReport: vi.fn(),
}))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const LIMIT = 'There are no cuts for a lack of stored energy: …'
const cut = (over: Partial<ProposedCut> = {}): ProposedCut => ({
  period: 2030, hour: 3, scenario: 'seamless', event: 'E1', kind: 'inertia', required: 25, current: 12.5,
  delta: 12.5, unit: 'MW·s', binding: 'transition RoCoF 1.2 Hz/s', derivation: 'rocof: f0·ΔP/RoCoF_max',
  heuristic: true, feasible: true, note: null, applicable: true, reason: '', candidate: 'bess',
  added_mw: 10, estimate: 1000, label: 'estimate (primal): …', ...over,
})
const CUTS: IslandCuts = {
  limit: LIMIT, max_trials: 3,
  proposed: [cut(), cut({ hour: 5, kind: 'droop_gain', required: 'inf', feasible: false, applicable: false,
                          reason: 'collapse: no grid-forming unit', candidate: null, added_mw: null, estimate: null })],
  applied: [{ period: 2030, hour: 1, scenario: 'seamless', kind: 'headroom_up', required: 12 }],
  trials: [{ trial: 1, added: [{ period: 2030, hour: 1, scenario: 'seamless', kind: 'headroom_up', required: 12 }],
             objective: 2000, verdict: 'fails in 1 hour',
             refreshed: [{ unit: 'BESS', field: 'p_mw', from: 10, to: 20 }, { unit: 'PV2', added: true },
                         { unit: 'PV3', added: false, reason: 'its bus is gone' },
                         { unit: 'GEN', built: false, reason: 'this solve does not build genset' }] }],
}
const running: CutJobRecord = { state: 'running', started_at: 1, finished_at: null, trials: 1, max_trials: 3,
                                stopped: null, error: null, message: 'applying the cuts' }

let client: QueryClient
function renderSection(mode?: 'all' | 'read' | 'actions') {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><CampusIslandCutsSection name="Hub A" mode={mode} /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  api.islandCuts.mockResolvedValue(CUTS)
  api.islandCutsStatus.mockResolvedValue(null)
  api.islandReport.mockResolvedValue({ caveat: '', tables: [], missing: [] })
  api.removeIslandCut.mockResolvedValue(CUTS)
  api.clearIslandCuts.mockResolvedValue({ ...CUTS, applied: [], trials: [] })
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})
afterEach(() => cleanup())

describe('frequency cuts: the heading', () => {
  it('is shown where the section is the page, and left out of the read-only tab', async () => {
    const { unmount } = renderSection('actions')
    await screen.findByTestId('cuts-section')
    expect(screen.getByRole('heading', { name: 'Frequency cuts' })).toBeTruthy()
    unmount()
    renderSection('read')
    await screen.findByTestId('cuts-limit')
    expect(screen.queryByRole('heading', { name: 'Frequency cuts' })).toBeNull()
  })
})

describe('frequency cuts: the preview', () => {
  it('says which hours the cuts do not come from, and then never that nothing fails', async () => {
    const note = 'At no hour was every event judged, so whether the cuts are enough is not known.'
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [], hours_note: note })
    for (const mode of ['read', 'actions'] as const) {
      const { unmount } = renderSection(mode)
      expect((await screen.findByTestId('cuts-hours-note')).textContent).toBe(note)
      expect(screen.queryByText(/nothing it can fix fails/)).toBeNull()
      if (mode === 'read') expect(screen.getByText('The last campus run proposes no cut.')).toBeTruthy()
      unmount()
    }
  })

  it('says that nothing fails when the cuts come from every hour', async () => {
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [], hours_note: '' })
    renderSection('read')
    expect(await screen.findByText(/nothing it can fix fails/)).toBeTruthy()
    expect(screen.queryByTestId('cuts-hours-note')).toBeNull()
  })

  it('states the limit', async () => {
    renderSection()
    expect((await screen.findByTestId('cuts-limit')).textContent).toBe(LIMIT)
  })

  it('names the scenarios and columns in plain words', async () => {
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [cut({ scenario: 'ups_bridged' }), cut({ hour: 5 })] })
    renderSection()
    const table = await screen.findByTestId('cuts-proposed')
    const rows = table.querySelectorAll('tbody tr')
    expect(rows[0].querySelectorAll('td')[1].textContent).toBe('UPS-bridged')
    expect(rows[1].querySelectorAll('td')[1].textContent).toBe('Seamless')
    expect([...table.querySelectorAll('thead th')].map(h => h.textContent).slice(0, 3)).toEqual(['Hour', 'Scenario', 'Event'])
  })

  it('shows each cut with its estimate labelled, and why one has no row', async () => {
    renderSection()
    const rows = (await screen.findByTestId('cuts-proposed')).querySelectorAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toMatch(/inertia/)
    expect(rows[0].textContent).toMatch(/25/)
    expect(rows[0].textContent).toMatch(/bess/)
    expect(rows[0].textContent).toMatch(/1[,.\s]?000/)
    expect(rows[0].textContent).toMatch(/heuristic/i)
    expect(rows[0].getAttribute('data-applicable')).toBe('yes')
    expect(rows[1].getAttribute('data-applicable')).toBe('no')
    expect(rows[1].textContent).toContain('collapse: no grid-forming unit')
    expect(screen.getByTestId('cuts-estimate-note').textContent).toMatch(/estimate/i)
  })

  it('says beside the unit what its estimated cost alone does not', async () => {
    const note = 'No cost is entered for “G1”, so the solve counts it as free.'
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [cut({ candidate: 'G1', added_mw: 4, estimate: null, estimate_note: note })] })
    renderSection()
    const table = await screen.findByTestId('cuts-proposed')
    expect(table.textContent).toContain(note)
    expect(table.textContent).toContain('Cost (EUR/year)')
    expect(within(table).getAllByRole('cell').at(-2)!.textContent).toBe('—')     // not a cost of 0
  })

  it('cannot apply when no proposed cut is applicable', async () => {
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [CUTS.proposed[1]] })
    renderSection()
    await screen.findByTestId('cuts-proposed')
    expect((screen.getByRole('button', { name: /Apply cuts/ }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('frequency cuts: the loop', () => {
  it('starts the loop, polls it, and reads the cuts and the report again when it ends', async () => {
    api.applyIslandCuts.mockResolvedValue(running)
    api.islandCutsStatus.mockResolvedValueOnce(null).mockResolvedValueOnce(running)
      .mockResolvedValue({ ...running, state: 'done', stopped: 'all pass', finished_at: 2 })
    renderSection()
    const invalidated = vi.spyOn(client, 'invalidateQueries')
    const user = userEvent.setup()
    await screen.findByTestId('cuts-proposed')
    await user.click(screen.getByRole('button', { name: /Apply cuts/ }))
    await waitFor(() => expect(api.applyIslandCuts).toHaveBeenCalledWith('Hub A'))
    expect((await screen.findByTestId('cuts-job')).textContent).toMatch(/trial 1 of 3/)
    await waitFor(() => expect(screen.getByTestId('cuts-job').textContent).toMatch(/all pass/), { timeout: 8000 })
    await waitFor(() => expect(api.islandCuts.mock.calls.length).toBeGreaterThan(1))
    // the report and the campus state are mounted elsewhere in the panel: invalidated here
    const keys = invalidated.mock.calls.map(c => JSON.stringify(c[0]?.queryKey))
    expect(keys).toContain(JSON.stringify(['campusElectrical', 'islandReport', 'Hub A']))
    expect(keys).toContain(JSON.stringify(['campusElectrical', 'state', 'Hub A']))
  }, 15000)

  it('cancels a running loop', async () => {
    api.islandCutsStatus.mockResolvedValue(running)
    api.cancelIslandCuts.mockResolvedValue(running)
    renderSection()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Cancel/ }))
    await waitFor(() => expect(api.cancelIslandCuts).toHaveBeenCalledWith('Hub A'))
  })

  it('shows a refusal inline', async () => {
    api.applyIslandCuts.mockRejectedValue({ response: { status: 422, data: { detail: 'island constraints are off' } } })
    renderSection()
    const user = userEvent.setup()
    await screen.findByTestId('cuts-proposed')
    await user.click(screen.getByRole('button', { name: /Apply cuts/ }))
    expect((await screen.findByTestId('cuts-refusal')).textContent).toContain('island constraints are off')
  })
})

describe('frequency cuts: the record', () => {
  it('lists the trials', async () => {
    renderSection()
    const row = (await screen.findByTestId('cuts-trials')).querySelector('tbody tr') as HTMLElement
    expect(row.textContent).toMatch(/1/)
    expect(row.textContent).toMatch(/up headroom/)
    expect(row.textContent).toMatch(/2[,.\s]?000/)
    expect(row.textContent).toContain('fails in 1 hour')
    // what the trial brought up to the re-solved hub in the campus file
    expect(row.textContent).toMatch(/BESS p_mw 10 → 20/)
    expect(row.textContent).toMatch(/PV2 added/)
    expect(row.textContent).toContain('PV3 not added: its bus is gone')
    expect(row.textContent).toContain('“GEN” is out of service in the study, because this solve does not build it')
  })

  it('shows the first cuts of a long plan and says how many there are', async () => {
    const many = Array.from({ length: 450 }, (_, hour) => cut({ hour }))
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: many, applied: many, trials: [{ ...CUTS.trials[0], added: many }] })
    renderSection()
    expect((await screen.findByTestId('cuts-proposed')).querySelectorAll('tr')).toHaveLength(201)   // and the head
    expect(screen.getByTestId('cuts-applied').querySelectorAll('tr, li')).toHaveLength(200)
    expect(screen.getAllByTestId('cuts-more').map(e => e.textContent)).toEqual([
      'The first 200 of 450 cuts in time are shown. Applying takes all that the solve can use.',
      'The first 200 of 450 cuts in time are shown. The solve uses all of them.'])
    expect(screen.getByTestId('cuts-trials').textContent).toContain('; and 440 more')
  })

  it('takes one cut back, or all of them', async () => {
    renderSection()
    const user = userEvent.setup()
    const applied = await screen.findByTestId('cuts-applied')
    await user.click(within(applied).getByRole('button', { name: /Remove/ }))
    await waitFor(() => expect(api.removeIslandCut).toHaveBeenCalledWith('Hub A',
      { period: 2030, hour: 1, kind: 'headroom_up' }))
    await user.click(screen.getByRole('button', { name: /Clear all cuts/ }))
    await waitFor(() => expect(api.clearIslandCuts).toHaveBeenCalledWith('Hub A'))
  })

  it('offers to clear cuts that cannot be read, and nothing of the kind after another error', async () => {
    const refused = (detail: unknown) => ({ response: { status: 422, data: { detail } } })
    api.islandCuts.mockRejectedValue(refused({ error_kind: 'island_cuts_unreadable', message: 'The cuts cannot be read.' }))
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderSection()
    await screen.findByText('The cuts cannot be read.')
    await userEvent.click(screen.getByRole('button', { name: /Clear all cuts/ }))
    await waitFor(() => expect(api.clearIslandCuts).toHaveBeenCalledWith('Hub A'))

    cleanup()
    api.islandCuts.mockRejectedValue(refused('Another error.'))
    renderSection()
    await screen.findByText('Another error.')
    expect(screen.queryByRole('button', { name: /Clear all cuts/ })).toBeNull()
  })
})

describe('the two places of the cuts (W10 R3)', () => {
  it('read: the proposals, the trials and the applied cuts, with no button that changes anything', async () => {
    renderSection('read')
    expect(await screen.findByTestId('cuts-proposed')).toBeTruthy()
    expect(screen.getByTestId('cuts-trials')).toBeTruthy()
    expect(screen.getByTestId('cuts-applied')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Apply cuts/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Remove/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Clear all cuts/ })).toBeNull()
  })

  it('actions: the loop and the take-back, and a line that says where the proposals are', async () => {
    renderSection('actions')
    expect((await screen.findByTestId('cuts-where')).textContent).toMatch(/2 cuts proposed.*Results › Control/)
    expect(screen.queryByTestId('cuts-proposed')).toBeNull()
    expect(screen.queryByTestId('cuts-trials')).toBeNull()
    expect(screen.getByRole('button', { name: /Apply cuts/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Remove/ })).toBeTruthy()
  })
})


it('names hours, events and cut kinds across proposed, applied and trial rows without changing requests', async () => {
  renderSection()
  const proposed = await screen.findByTestId('cuts-proposed')
  expect(proposed.textContent).toContain('2030, hour 3')
  expect(within(proposed).getAllByTitle('E1')[0].textContent).toBe('Grid opens (islanding)')
  expect(proposed.textContent).toContain('droop gain')
  expect(screen.getByTestId('cuts-applied').textContent).toContain('up headroom')
  expect(screen.getByTestId('cuts-applied').textContent).toContain('2030, hour 1')
  expect(screen.getByTestId('cuts-trials').textContent).toContain('up headroom 2030, hour 1')
})

it.each([
  ['E2', 'Load step'], ['E3', 'Unit trip'], ['E4', 'Start from a dead bus'],
  ['E5', 'PV loss'], ['E6', 'Planned islanding'], ['E99', 'E99'],
])('names event %s and preserves its exact id', async (event, label) => {
  api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [cut({ event, kind: 'headroom_down' })] })
  renderSection()
  const table = await screen.findByTestId('cuts-proposed')
  expect(within(table).getByTitle(event).textContent).toBe(label)
  expect(table.textContent).toContain('down headroom')
})

describe('cuts found for an earlier version of the site (E8-35)', () => {
  const NOTE = 'Solved with 1 frequency cut found for an earlier version of this project .'
  const OLD: IslandCuts = {
    ...CUTS, proposed: [], new_search: true, origin: { state: 'earlier_site', changed: ['project'], note: NOTE },
    trials: [{ trial: 1, added: [], without_cuts: true, objective: 1, verdict: 'pass' }],
  }

  it('says so above the cuts, and a new search is offered although nothing is proposed', async () => {
    api.islandCuts.mockResolvedValue(OLD)
    api.applyIslandCuts.mockResolvedValue({ ...running, without_cuts: true })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    renderSection()
    expect((await screen.findByTestId('cuts-origin')).textContent).toBe(NOTE)
    expect(screen.getByTestId('cuts-trials').textContent).toContain('none: solved without the earlier cuts')
    const search = screen.getByRole('button', { name: /Search for new cuts/ })
    await userEvent.click(search)
    expect(confirm).toHaveBeenCalledWith(newSearchConfirm(3))
    expect(api.applyIslandCuts).not.toHaveBeenCalled()       // nothing is taken back without a yes
    await userEvent.click(search)
    await waitFor(() => expect(api.applyIslandCuts).toHaveBeenCalledWith('Hub A'))
    expect((await screen.findByTestId('cuts-job')).textContent).toBe('Solving without the earlier cuts…')
    confirm.mockRestore()
  })

  it('does not say that a solve reads cuts of other time steps, and leaves the note to Results where it only lists them', async () => {
    api.islandCuts.mockResolvedValue({ ...OLD, origin: { ...OLD.origin!, changed: ['time'] } })
    renderSection('read')
    expect((await screen.findByTestId('cuts-applied')).textContent).toContain('Applied cuts (a solve no longer uses these)')
    expect(screen.queryByTestId('cuts-origin')).toBeNull()
  })

  it('asks nothing and says nothing for this site’s cuts', async () => {
    api.islandCuts.mockResolvedValue({ ...CUTS, new_search: false, origin: { state: 'this_site', changed: [], note: null } })
    api.applyIslandCuts.mockResolvedValue(running)
    const confirm = vi.spyOn(window, 'confirm')
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /Apply cuts/ }))
    await waitFor(() => expect(api.applyIslandCuts).toHaveBeenCalled())
    expect(confirm).not.toHaveBeenCalled()
    expect(screen.queryByTestId('cuts-origin')).toBeNull()
    confirm.mockRestore()
  })
})

describe('a campus with switches', () => {
  it.each(['read', 'actions'] as const)('says why there are no cuts, not that nothing fails (%s)', async mode => {
    api.islandCuts.mockResolvedValue({ ...CUTS, proposed: [], not_calculated: NOT_CALCULATED })
    renderSection(mode)
    expect((await screen.findByTestId('cuts-closed')).textContent).toBe(NOT_CALCULATED)
    expect(screen.getByTestId('cuts-section').textContent).not.toMatch(/proposes no cut|0 cuts proposed/)
    if (mode === 'actions') expect((screen.getByRole('button', { name: /Apply cuts/ }) as HTMLButtonElement).disabled).toBe(true)
  })
})
