// FmeaTab's MUTATING behaviour — the part the pure-logic tests in fmea.test.ts
// deliberately don't reach. Each block pins one hazard of the editable
// worksheet: an edit that must reach the sidecar as an OVERLAY (not a row
// rewrite), an emptied cell that must DELETE its overlay rather than persist
// "", an expert row's edit that must rewrite that row instead, the add/delete
// round-trip, and the sweep button's running/error states.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import FmeaTab from './FmeaTab'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

// A5.2 S6a: the tab reads one bound view; it is built from the resultsApi mocks below.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getFmeaModes: vi.fn(),
      getWorksheet: vi.fn(),
      putWorksheet: vi.fn(),
      postFmeaSweep: vi.fn(),
      abortFmeaSweep: vi.fn(),
      getStressScenarios: vi.fn(),
      putStressScenarios: vi.fn(),
      getStressProfilePacks: vi.fn(),
    },
  }
})
vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }),
}))

const COMPUTED = {
  mode_id: 'generator:g1:forced_outage', component_class: 'Generator',
  name: 'g1', failure_class: 'A', occurrence_per_year: 8,
  occurrence_basis: 'EFORd', severity_eur: 100,
  criticality_eur_per_year: 800, in_metric_scope: true,
  engine: 'copt', fidelity: 'analytic_convolution',
}
const EXPERT = {
  mode_id: 'manual:cyber', component_class: 'Network', name: 'cyber',
  failure_class: 'D', occurrence_per_year: 0.5, occurrence_basis: 'expert',
  severity_eur: 200, criticality_eur_per_year: 100, in_metric_scope: false,
  mitigability: 'segmentation', engine: 'expert', fidelity: 'expert_judgement',
}

function sidecar(overrides: Record<string, unknown> = {}) {
  return { version: 1, manual_rows: [EXPERT], overlays: {}, ...overrides }
}

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(resultsApi.getFmeaModes).mockReset()
    .mockResolvedValue({ per_mode: [COMPUTED], sweep_status: null, sweep_error: null })
  vi.mocked(resultsApi.getWorksheet).mockReset().mockResolvedValue(sidecar())
  vi.mocked(resultsApi.putWorksheet).mockReset().mockResolvedValue({ version: 2 })
  vi.mocked(resultsApi.postFmeaSweep).mockReset().mockResolvedValue({ status: 'running' })
  vi.mocked(resultsApi.abortFmeaSweep).mockReset().mockResolvedValue(undefined as never)
  vi.mocked(resultsApi.getStressScenarios).mockReset()
    .mockResolvedValue({ scenarios: [{ id: 'cold_snap' }] })
})

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><FmeaTab /></QueryClientProvider>)
}

async function mitigabilityInputFor(name: string) {
  const row = (await screen.findByText(name)).closest('tr')!
  return within_(row).getByPlaceholderText('—') as HTMLInputElement
}
// Local `within` to avoid importing the whole helper surface.
function within_(el: HTMLElement) {
  return {
    getByPlaceholderText: (p: string) =>
      Array.from(el.querySelectorAll('input')).find(
        i => (i as HTMLInputElement).placeholder === p)! as HTMLInputElement,
  }
}

it('renders computed and expert rows together with provenance badges', async () => {
  renderTab()
  expect(await screen.findByText('g1')).toBeTruthy()
  expect(screen.getByText('cyber')).toBeTruthy()
  expect(screen.getByText('copt')).toBeTruthy()
  // "expert" appears twice on the expert row — the provenance badge AND the
  // occurrence basis cell. Assert the BADGE specifically (it carries the
  // fidelity tooltip; the basis cell does not).
  const expertBadges = screen.getAllByText('expert').filter(
    el => el.getAttribute('title')?.includes('Expert-entered'))
  expect(expertBadges).toHaveLength(1)
})

it('persists a computed row edit as an OVERLAY, leaving manual rows intact', async () => {
  const user = userEvent.setup()
  renderTab()
  const input = await mitigabilityInputFor('g1')
  await user.click(input)
  await user.type(input, 'N-1 reserve')
  await user.tab()
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  expect(body.overlays['generator:g1:forced_outage'])
    .toEqual({ mitigability: 'N-1 reserve' })
  // The expert row must survive untouched — an overlay edit is not a rewrite.
  expect(body.manual_rows).toHaveLength(1)
  expect((body.manual_rows[0] as { name: string }).name).toBe('cyber')
})

it('DELETES the overlay when a computed row cell is emptied', async () => {
  const user = userEvent.setup()
  vi.mocked(resultsApi.getWorksheet).mockResolvedValue(
    sidecar({ overlays: { 'generator:g1:forced_outage': { mitigability: 'old note' } } }))
  renderTab()
  const input = await waitFor(async () => {
    const i = await mitigabilityInputFor('g1')
    expect(i.value).toBe('old note')
    return i
  })
  await user.clear(input)
  await user.tab()
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  expect(body.overlays).toEqual({})
})

it('edits an EXPERT row in place rather than creating an overlay', async () => {
  const user = userEvent.setup()
  renderTab()
  const input = await mitigabilityInputFor('cyber')
  await user.clear(input)
  await user.type(input, 'zero trust')
  await user.tab()
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  expect(body.overlays).toEqual({})
  expect((body.manual_rows[0] as { mitigability: string }).mitigability)
    .toBe('zero trust')
})

it('does not save when a cell is blurred unchanged', async () => {
  const user = userEvent.setup()
  renderTab()
  const input = await mitigabilityInputFor('g1')
  await user.click(input)
  await user.tab()
  expect(resultsApi.putWorksheet).not.toHaveBeenCalled()
})

it('adds an expert row with criticality computed, never typed', async () => {
  const user = userEvent.setup()
  renderTab()
  await screen.findByText('g1')
  await user.type(screen.getByPlaceholderText(/Name \(e\.g\./), 'Fuel supply loss')
  await user.type(screen.getByPlaceholderText('events/yr'), '0.2')
  await user.type(screen.getByPlaceholderText('severity €'), '5000')
  await user.click(screen.getByRole('button', { name: /Add/ }))
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  const added = body.manual_rows[1] as Record<string, unknown>
  expect(added.criticality_eur_per_year).toBe(1000)
  expect(added.engine).toBe('expert')
  expect(added.failure_class).toBe('D')
})

it('deletes only the targeted expert row', async () => {
  const user = userEvent.setup()
  renderTab()
  await screen.findByText('cyber')
  await user.click(screen.getByTitle('Delete expert row'))
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  expect(body.manual_rows).toHaveLength(0)
})

it('offers no delete affordance on computed rows', async () => {
  vi.mocked(resultsApi.getWorksheet).mockResolvedValue(
    { version: 1, manual_rows: [], overlays: {} })
  renderTab()
  await screen.findByText('g1')
  expect(screen.queryByTitle('Delete expert row')).toBeNull()
})

it('sends the registry scenarios when starting a sweep', async () => {
  const user = userEvent.setup()
  renderTab()
  await screen.findByText('g1')
  await user.click(screen.getByRole('button', { name: /Run B\/C sweep/ }))
  await waitFor(() => expect(resultsApi.postFmeaSweep).toHaveBeenCalledWith(
    [{ id: 'cold_snap' }]))
})

it('shows the sweep as running and surfaces its error', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'running', sweep_error: null })
  renderTab()
  expect(await screen.findByText(/Sweeping…/)).toBeTruthy()
  cleanup()
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'failed',
    sweep_error: 'exceeds the sweep budget of 20' })
  renderTab()
  expect(await screen.findByText(/exceeds the sweep budget of 20/)).toBeTruthy()
})

// template-e2e 59 (2): the sweep runs on a copy, so an edit during it is
// allowed; once it finishes, its rows read "Out of date" through ResultState
// when the backend says the project changed since it started.
it('a finished sweep edited since reads Out of date; a current one does not', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], source: 'live', sweep_status: 'done', edited_since_sweep: true })
  renderTab()
  const box = await screen.findByTestId('fmea-sweep-out-of-date')
  expect(box.textContent).toContain('Out of date')
  cleanup()
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], source: 'live', sweep_status: 'done', edited_since_sweep: false })
  renderTab()
  await screen.findByText('g1')
  expect(screen.queryByTestId('fmea-sweep-out-of-date')).toBeNull()
})

// Whole-branch review, M11: a refused sweep start showed axios' generic
// "Request failed with status code 409" beside the interceptor's real detail;
// the toast now carries the backend's own sentence, as the other panels do.
it("toasts the backend's sentence when the sweep start is refused", async () => {
  const toast = (await import('react-hot-toast')).default
  const user = userEvent.setup()
  vi.mocked(resultsApi.postFmeaSweep).mockRejectedValue(
    Object.assign(new Error('Request failed with status code 409'), {
      response: { status: 409, data: { detail: 'a sequential-MC study is running — wait for it to finish' } },
    }),
  )
  renderTab()
  await screen.findByText('g1')
  await user.click(screen.getByRole('button', { name: /Run B\/C sweep/ }))
  await waitFor(() => expect(toast.error).toHaveBeenCalled())
  const calls = vi.mocked(toast.error).mock.calls
  const msg = String(calls[calls.length - 1]?.[0])
  expect(msg).toMatch(/a sequential-MC study is running/)
  expect(msg).not.toMatch(/status code 409/)
})

it('renders the empty state when every source is empty', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue(null)
  vi.mocked(resultsApi.getWorksheet).mockResolvedValue(
    { version: 0, manual_rows: [], overlays: {} })
  renderTab()
  expect(await screen.findByText(/No failure modes yet/)).toBeTruthy()
})


// ── Phase 12e: the abort, and what a stopped sweep says on screen ──────────
//
// Shipped-code review, finding 14. The worksheet is where the sweep's class
// B/C rows are read, so it is where a stopped sweep and a failed closing
// re-solve have to be said — and none of it had a test.

// ★ Bite: drop the `sweepRunning &&` guard so the button is always mounted, or
// wire its `onClick` to the sweep mutation.
it('offers Abort only while the sweep is running, and calls the abort route', async () => {
  renderTab()
  await screen.findByText('g1')
  expect(screen.queryByTestId('sweep-abort')).toBeNull()
  cleanup()

  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'running', sweep_error: null })
  renderTab()
  await userEvent.setup().click(await screen.findByTestId('sweep-abort'))
  await waitFor(() => expect(resultsApi.abortFmeaSweep).toHaveBeenCalledTimes(1))
})

// ★ Bite: render nothing for `sweep_status: "aborted"`. The worksheet then
// shows a partial class B/C set as if it were the whole sweep — a contingency
// that was never measured is indistinguishable from one measured at zero, and
// this table is ranked on exactly that number.
it('says a stopped sweep is stopped, and says it only then', async () => {
  renderTab()
  await screen.findByText('g1')
  expect(screen.queryByTestId('sweep-aborted')).toBeNull()
  expect(screen.queryByTestId(/^sweep-unsized/)).toBeNull()
  cleanup()

  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'aborted', sweep_error: null })
  renderTab()
  const note = (await screen.findByTestId('sweep-aborted')).textContent ?? ''
  expect(note).toMatch(/stopped/i)
  expect(note).toMatch(/absent, not harmless/i)
})

// E4-17: a link with outage data and no size used to be missing from the table without a word.
it('names the links the sweep did not test, with the reason', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'done', sweep_error: null,
    sweep_unsized: [{ name: 'cable 2', code: 'no_capacity', reason: 'the capacity is 0 MW' },
      { name: 'cable 3', code: 'size_not_known', reason: 'the size is not known yet' }] })
  renderTab()
  const open = await screen.findByTestId('sweep-unsized-size_not_known')
  expect(open.textContent)
    .toBe('Not tested, because the size is not known yet: “cable 3”. Solve the plan, then run this again.')
  expect(open.className).toContain('text-warn')
  const done = screen.getByTestId('sweep-unsized-no_capacity')
  expect(done.textContent).toBe('Nothing to test, because the capacity is 0 MW: “cable 2”.')
  expect(done.className).not.toContain('text-warn')
  cleanup()

  // Folds after five (UX #1332).
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'done', sweep_error: null,
    sweep_unsized: Array.from({ length: 7 }, (_, i) => (
      { name: `c${i}`, code: 'not_built', reason: 'the last solve did not build it' })) })
  renderTab()
  const list = await screen.findByTestId('sweep-unsized-not_built')
  expect(list.textContent).toBe('Nothing to test, because the last solve did not build them: '
    + '“c0”, “c1”, “c2”, “c3”, “c4” and 2 more.Show all')
  fireEvent.click(screen.getByText('Show all'))
  expect(list.textContent).toContain('“c6”.')
})

// template-e2e 59 (GK A (53) @15a43dfb ask 1): the sweep runs on a private
// copy and never touches the user's network, so no record (not even one
// written before the copy, with `sweep_base_restored: false`) may say the
// network "is on the last contingency".
it('never says the network was left on a contingency', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
    per_mode: [COMPUTED], sweep_status: 'done', sweep_error: null,
    sweep_base_restored: false, sweep_base_restore_status: 'time_limit' })
  renderTab()
  await screen.findByText('g1')
  expect(document.body.textContent).not.toMatch(/last contingency|did not restore/i)
})

it('lists the stress scenarios read-only and links to Scenarios & optimisation, where they are edited', async () => {
  vi.mocked(resultsApi.getStressProfilePacks).mockResolvedValue({ packs: [] })
  renderTab()
  const list = await screen.findByTestId('stress-pointer-list')
  await waitFor(() => expect(list.textContent).toMatch(/cold_snap/))
  expect(screen.queryByTestId('stress-editor')).toBeNull()
  expect(screen.queryByTestId('stress-add')).toBeNull()
})

it('the pointer follows the section: Expert opens Solver settings, Guided the section-8 card', async () => {
  vi.mocked(resultsApi.getStressProfilePacks).mockResolvedValue({ packs: [] })
  const { useUIStore: ui } = await import('../../store/uiStore')
  ui.setState({ uiMode: 'guided', activeSlidePanel: 'results', currentProject: 'Demo' })
  renderTab()
  fireEvent.click(await screen.findByRole('button', { name: 'Edit stress scenarios' }))
  expect(ui.getState().activeSection).toBe('scenarios')
  expect(ui.getState().activeSlidePanel).toBe('hubDesign')
  const { useHubDesignStore } = await import('../hubDesign/hubDesignStore')
  expect(useHubDesignStore.getState().goalAdvancedRequested).toBe(true)
  cleanup()
  ui.setState({ uiMode: 'expert', activeSlidePanel: 'results' })
  renderTab()
  fireEvent.click(await screen.findByRole('button', { name: 'Edit in Scenarios & optimisation' }))
  expect(ui.getState().activeSlidePanel).toBe('simparams')
  expect(ui.getState().activeSection).toBe('scenarios')
})

it('refuses to sweep without a readable stress registry (E2E review m4)', async () => {
  const toast = (await import('react-hot-toast')).default
  vi.mocked(resultsApi.getStressScenarios).mockResolvedValue(
    { scenarios: [], error: 'stress-scenario registry unreadable: bad JSON' })
  vi.mocked(resultsApi.getStressProfilePacks).mockResolvedValue({ packs: [] })
  renderTab()
  const user = (await import('@testing-library/user-event')).default.setup()
  await user.click(await screen.findByRole('button', { name: /Run B\/C sweep/ }))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith(
    expect.stringMatching(/unreadable.*sweep not started/)))
  expect(resultsApi.postFmeaSweep).not.toHaveBeenCalled()
})

it('offers the FMEA walkthrough and anchors its targets (P21)', async () => {
  vi.mocked(resultsApi.getStressProfilePacks).mockResolvedValue({ packs: [] })
  renderTab()
  expect(await screen.findByTestId('fmea-guide-button')).toBeTruthy()
  expect(screen.getByTestId('fmea-sweep')).toBeTruthy()
  expect(screen.getByTestId('fmea-expert-form')).toBeTruthy()
  expect(await screen.findByTestId('fmea-table')).toBeTruthy()
})

// A5 (deferred spec 2026-09-28 §2.2): the tab polls `fmea_modes` with the
// helper it shares with the Improve card — 2 s while the sweep runs and one
// read more after it leaves `running` (the first non-running sample could
// still carry the partial rows: the transient stale tab after a sweep).
it('A5: polls with the shared fmeaModesRefetchInterval (import identity)', async () => {
  const hook = await import('../../hooks/useStartFmeaSweep')
  const spy = vi.spyOn(hook, 'fmeaModesRefetchInterval')
  renderTab()
  await waitFor(() => expect(resultsApi.getFmeaModes).toHaveBeenCalled())
  await waitFor(() => expect(spy).toHaveBeenCalled())
  spy.mockRestore()
})

it('A5: one extra read after the sweep ends (running → done: 3 reads, not 2)', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    vi.mocked(resultsApi.getFmeaModes)
      .mockResolvedValueOnce({ per_mode: [COMPUTED], sweep_status: 'running', sweep_error: null })
      .mockResolvedValue({ per_mode: [COMPUTED], sweep_status: 'done', sweep_error: null })
    renderTab()
    const n = () => vi.mocked(resultsApi.getFmeaModes).mock.calls.length
    await vi.waitFor(() => expect(n()).toBe(1))
    await vi.advanceTimersByTimeAsync(2100)
    await vi.waitFor(() => expect(n()).toBe(2))
    await vi.advanceTimersByTimeAsync(2100)
    await vi.waitFor(() => expect(n()).toBe(3))
    await vi.advanceTimersByTimeAsync(10_000)
    expect(n()).toBe(3)
  } finally {
    vi.useRealTimers()
  }
})

// A5.2 S6a (GK B S3): the rows shown merge the computed modes with the worksheet, so both
// come from one bound view and a saved edit reads that view again.
it('marks its root with the bound view of the modes and the worksheet', async () => {
  renderTab()
  await screen.findByText('cyber')
  const root = screen.getByTestId('results-view-fmea')
  expect(root.dataset.resultTab).toBe('fmea')
  expect(JSON.parse(root.dataset.resultBinding ?? '{}').view).toBe('fmea')
})

it('a saved worksheet edit reads the bound view again', async () => {
  const user = userEvent.setup()
  renderTab()
  const input = await mitigabilityInputFor('g1')
  const before = vi.mocked(resultsApi.getWorksheet).mock.calls.length
  await user.click(input)
  await user.type(input, 'N-1 reserve')
  await user.tab()
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  await waitFor(() => expect(vi.mocked(resultsApi.getWorksheet).mock.calls.length).toBeGreaterThan(before))
})

it('a failed view keeps the worksheet\'s own rows, editable (GK B 109)', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockReset().mockRejectedValue(new Error('500'))
  const user = userEvent.setup()
  renderTab()
  expect((await screen.findByTestId('fmea-unreadable')).textContent?.replace(/\s+/g, ' ').trim())
    .toBe('The computed failure modes could not be read. Try again in a moment.')
  expect(screen.queryByText(/No failure modes yet/)).toBeNull()
  const input = await mitigabilityInputFor('cyber')
  await user.clear(input)
  await user.type(input, 'zero trust')
  await user.tab()
  await waitFor(() => expect(resultsApi.putWorksheet).toHaveBeenCalled())
  const [, body] = vi.mocked(resultsApi.putWorksheet).mock.calls[0]
  expect((body.manual_rows[0] as { mitigability: string }).mitigability).toBe('zero trust')
})

it('a failed view and worksheet say both could not be read', async () => {
  vi.mocked(resultsApi.getFmeaModes).mockReset().mockRejectedValue(new Error('500'))
  vi.mocked(resultsApi.getWorksheet).mockReset().mockRejectedValue(new Error('500'))
  renderTab()
  await waitFor(() => expect(screen.getByTestId('fmea-unreadable').textContent?.replace(/\s+/g, ' ').trim())
    .toBe('The failure modes and your worksheet could not be read. Try again in a moment.'))
  expect(screen.queryByText(/No failure modes yet/)).toBeNull()
})
