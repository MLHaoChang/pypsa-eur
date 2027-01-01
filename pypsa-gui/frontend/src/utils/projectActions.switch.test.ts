// `switchToProject` and the backend's study refusal (whole-branch review,
// M8 / M12). `POST /projects/{id}/activate` now answers 409 with
// `error_kind: "study_in_flight"` and the study's own sentence when an
// adequacy study is running on the current project. Before this file every
// 409 became 'busy-solve', whose fixed copy tells the user to abort "the
// running solve" — and the Abort button it points at hits /simulation/abort,
// which does not stop a study. The backend sentence names the study and the
// remedy, so it is surfaced verbatim as 'busy-study'.
import { createElement } from 'react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const activate = vi.fn()
const save = vi.fn()
const list = vi.fn()
const getLockStatus = vi.fn()

vi.mock('../api/projects', () => ({
  projectsApi: {
    activate: (...a: unknown[]) => activate(...a),
    save: (...a: unknown[]) => save(...a),
    list: (...a: unknown[]) => list(...a),
  },
}))
const getEhStudy = vi.fn()
const getEhReview = vi.fn()
const getFmeaModes = vi.fn()
const getRunningStudy = vi.fn()
const abortEhStudy = vi.fn()
vi.mock('../api/simulation', () => ({
  simulationApi: { getLockStatus: (...a: unknown[]) => getLockStatus(...a) },
  resultsApi: {
    getRunningStudy: (...a: unknown[]) => getRunningStudy(...a),
    abortEhStudy: (...a: unknown[]) => abortEhStudy(...a),
    getEhStudy: (...a: unknown[]) => getEhStudy(...a),
    getEhReview: (...a: unknown[]) => getEhReview(...a),
    getFmeaModes: (...a: unknown[]) => getFmeaModes(...a),
  },
}))
vi.mock('../api/network', () => ({ networkApi: {} }))
vi.mock('./pendingEdgeDeletes', () => ({
  flushPendingEdgeDeletes: vi.fn().mockResolvedValue({ flushed: 0, failed: 0 }),
}))

const { STUDY_KIND, saveBeforeLeaving, switchToProject } = await import('./projectActions')
const { LeaveUnsavedHost } = await import('../components/StoredResultsDialog')
const { useUIStore } = await import('../store/uiStore')

const qc = {
  getQueryData: () => undefined,
  invalidateQueries: vi.fn().mockResolvedValue(undefined),
  removeQueries: vi.fn(),
} as never

function reject409(detail: unknown) {
  return Object.assign(new Error('Request failed with status code 409'), {
    response: { status: 409, data: { detail } },
  })
}

beforeEach(() => {
  activate.mockReset()
  save.mockReset()
  list.mockReset()
  list.mockResolvedValue([])
  save.mockResolvedValue({ ts_columns_saved: 0 })
  getLockStatus.mockReset()
  getLockStatus.mockResolvedValue({ lock_held: false, worker_alive: false })
  getRunningStudy.mockReset()
  getRunningStudy.mockResolvedValue({ study: null, label: null, aborting: false, kind: null,
    study_id: null, running: [], project: { id: null, name: null } })
  abortEhStudy.mockReset()
  // As before this mock had it: an abort that throws, so abortRunningSim's
  // probe proceeds instead of polling 60 s (the A6 test below relies on it).
  abortEhStudy.mockRejectedValue(new Error('abortEhStudy not mocked'))
  useUIStore.setState({ currentProject: null })
})

describe('a save refused because it would remove stored results', () => {
  const refusal = () => reject409({ error_kind: 'stored_results_replaced', message: 'Project “A” has stored results.', results: ['lost load', 'adequacy'] })
  beforeEach(() => {
    useUIStore.setState({ currentProject: 'A' })
    save.mockRejectedValue(refusal())
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    render(createElement(LeaveUnsavedHost))
  })
  afterEach(cleanup)

  it('Cancel stays: the open network is not replaced', async () => {
    const switched = switchToProject('B', qc)
    expect(await screen.findByText(/because saving it as “A” would remove that project's stored results: lost load, adequacy\. If you leave now, those results stay/)).toBeTruthy()
    expect(activate).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await switched).toEqual({ status: 'stayed' })
    expect(activate).not.toHaveBeenCalled()
    expect(useUIStore.getState().currentProject).toBe('A')
  })

  it('leaves without saving only on the yes, and never asks for the removal', async () => {
    const switched = switchToProject('B', qc)
    fireEvent.click(await screen.findByRole('button', { name: 'Leave without saving' }))
    expect(await switched).toEqual({ status: 'switched' })
    expect(save).toHaveBeenCalledTimes(1)
    expect(save.mock.calls[0]).toEqual(['A', false, false, 'A'])
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('saving under a free name keeps both, then leaves', async () => {
    list.mockResolvedValue([{ name: 'Taken' }])
    const switched = switchToProject('B', qc)
    fireEvent.click(await screen.findByRole('button', { name: 'Save under another name…' }))
    const field = screen.getByRole('textbox') as HTMLInputElement
    expect(field.value).toBe('A_copy')
    fireEvent.change(field, { target: { value: 'taken' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/already exists/)
    expect(save).toHaveBeenCalledTimes(1)
    save.mockResolvedValue({ ts_columns_saved: 0 })
    fireEvent.change(field, { target: { value: 'New' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(await switched).toEqual({ status: 'switched' })
    expect(save.mock.calls[1]).toEqual(['New', false, false, undefined])
  })

  it('closing a tab: once saved under another name, nothing is saved as the old one', async () => {
    const closing = saveBeforeLeaving('A')
    fireEvent.click(await screen.findByRole('button', { name: 'Save under another name…' }))
    save.mockResolvedValue({ ts_columns_saved: 0 })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    const left = await closing
    expect(await switchToProject('B', qc, { leaveUnsaved: left })).toEqual({ status: 'switched' })
    expect(save.mock.calls.map(c => c[0])).toEqual(['A', 'A_copy'])
  })

  it('a failed save under another name asks again and does not leave', async () => {
    const switched = switchToProject('B', qc)
    fireEvent.click(await screen.findByRole('button', { name: 'Save under another name…' }))
    save.mockRejectedValue(new Error('offline'))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByRole('button', { name: 'Leave without saving' })
    expect(activate).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await switched).toEqual({ status: 'stayed' })
    expect(useUIStore.getState().saveHeldForResults).toBe(true)
  })

  it('an unknown list of names saves nothing', async () => {
    void saveBeforeLeaving('A')
    fireEvent.click(await screen.findByRole('button', { name: 'Save under another name…' }))
    list.mockRejectedValue(new Error('offline'))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/Could not check/)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('a flow that already asked is not asked twice', async () => {
    expect(await switchToProject('B', qc, { leaveUnsaved: true })).toEqual({ status: 'switched' })
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('leaving for a study asks too', async () => {
    list.mockResolvedValue([{ name: 'S', id: 's', project_kind: STUDY_KIND }])
    const switched = switchToProject('S', qc)
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(await switched).toEqual({ status: 'stayed' })
    expect(activate).not.toHaveBeenCalled()
  })

  it('a second question answers the first one with "stay"', async () => {
    const first = saveBeforeLeaving('A')
    await screen.findByRole('dialog')
    const second = saveBeforeLeaving('A')
    expect(await first).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Leave without saving' }))
    expect(await second).toBe(true)
  })
})

describe('switchToProject on a 409 from activate', () => {
  it("surfaces the backend's study sentence as 'busy-study'", async () => {
    const message =
      'Cannot switch projects while a frontier study is running — it re-solves the ' +
      'in-memory network between its own iterates. Wait for it to finish, or abort it, and retry.'
    activate.mockRejectedValue(
      reject409({ error_kind: 'study_in_flight', study: 'frontier', message }),
    )
    const r = await switchToProject('B', qc)
    // The label from the abort table (review fix 2), so the toast offers "Abort and switch".
    expect(r).toEqual({ status: 'busy-study', message, label: 'a frontier study' })
    expect(useUIStore.getState().currentProject).toBeNull()
  })

  it('with a current project, the refused pre-switch save is swallowed and the study sentence surfaces once', async () => {
    // The switch first saves the OUTGOING project quietly; during a study
    // that save is refused with the same structured 409. It must not stop
    // the switch from reaching activate, and the result must be the single
    // 'busy-study' the entry point toasts (the interceptor's own toast for
    // that code is quiet — `QUIET_TOAST_CODES` in api/client.ts).
    useUIStore.setState({ currentProject: 'A' })
    const message = 'Cannot save the project while a frontier study is running — wait or abort it.'
    save.mockRejectedValue(reject409({ error_kind: 'study_in_flight', study: 'frontier', message }))
    const switchMessage = 'Cannot switch projects while a frontier study is running — wait or abort it.'
    activate.mockRejectedValue(
      reject409({ error_kind: 'study_in_flight', study: 'frontier', message: switchMessage }),
    )
    const r = await switchToProject('B', qc)
    expect(save).toHaveBeenCalledTimes(1)
    expect(activate).toHaveBeenCalledTimes(1)
    expect(r).toEqual({ status: 'busy-study', message: switchMessage, label: 'a frontier study' })
    expect(useUIStore.getState().currentProject).toBe('A')
  })

  it("keeps 'busy-solve' for the solver-in-flight refusal", async () => {
    activate.mockRejectedValue(
      reject409({
        error_kind: 'solver_in_flight',
        message: 'Finish or abort the running solve before switching projects.',
      }),
    )
    await expect(switchToProject('B', qc)).resolves.toEqual({ status: 'busy-solve' })
  })

  it("keeps 'busy-solve' for a bare string detail", async () => {
    activate.mockRejectedValue(reject409('Simulation already running'))
    await expect(switchToProject('B', qc)).resolves.toEqual({ status: 'busy-solve' })
  })

  it("keeps 'not-found' for a 404", async () => {
    activate.mockRejectedValue(
      Object.assign(new Error('404'), { response: { status: 404, data: { detail: 'nope' } } }),
    )
    await expect(switchToProject('B', qc)).resolves.toEqual({ status: 'not-found' })
  })
})


// ── A planning → dynamics study has no network to activate ─────────────────
//
// Opening a networkless study must bind the backend session too: changing
// only the UI left chat on the previous project's network and tool catalogue.

const STUDY = { id: 's-uuid-1', name: 'Study S', project_kind: 'planning_dynamics' }
const NETWORK = { id: 'b-uuid-2', name: 'B', project_kind: null }
const cached = (projects: unknown[]) => ({
  getQueryData: (key: unknown[]) => (key[0] === 'projects' ? projects : undefined),
  invalidateQueries: vi.fn().mockResolvedValue(undefined),
  removeQueries: vi.fn(),
}) as never

describe('switchToProject with a planning → dynamics study', () => {
  beforeEach(() => { activate.mockResolvedValue({ activated: 'Study S', evicted: [] }) })

  it('binds a study by id before opening its panel', async () => {
    const r = await switchToProject('s-uuid-1', cached([STUDY, NETWORK]))
    expect(activate).toHaveBeenCalledWith('s-uuid-1')
    expect(r).toEqual({ status: 'switched' })
    expect(useUIStore.getState().currentProject).toBe('Study S')
    expect(useUIStore.getState().activeSlidePanel).toBe('gridspine')
  })

  it('opens a study by name the same way', async () => {
    await switchToProject('Study S', cached([STUDY, NETWORK]))
    expect(activate).toHaveBeenCalledWith('s-uuid-1')
    expect(useUIStore.getState().currentProject).toBe('Study S')
  })

  it('looks the kind up when the project list is not cached yet', async () => {
    // The browser case exactly: `/app?project=<id>` on a fresh page load,
    // before anything has populated the ['projects'] query.
    list.mockResolvedValue([STUDY, NETWORK])
    const r = await switchToProject('s-uuid-1', qc)
    expect(list).toHaveBeenCalledTimes(1)
    expect(activate).toHaveBeenCalledWith('s-uuid-1')
    expect(r).toEqual({ status: 'switched' })
    expect(useUIStore.getState().currentProject).toBe('Study S')
  })

  it('keeps the prior UI binding when study activation is refused', async () => {
    useUIStore.setState({ currentProject: 'Study Old' })
    activate.mockRejectedValue(reject409({ error_kind: 'solver_in_flight' }))
    const old = { id: 'old', name: 'Study Old', project_kind: 'planning_dynamics' }
    expect(await switchToProject('s-uuid-1', cached([STUDY, old]))).toEqual({ status: 'busy-solve' })
    expect(useUIStore.getState().currentProject).toBe('Study Old')
  })

  it("does not save a network under a study's name on the way out", async () => {
    // Leaving a study used to save "the current project" — whatever network the
    // backend happened to hold — under the study's name.
    useUIStore.setState({ currentProject: 'Study S' })
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    await switchToProject('B', cached([STUDY, NETWORK]))
    expect(save).not.toHaveBeenCalled()
    expect(activate).toHaveBeenCalledWith('B')
  })

  it('still activates an ordinary project, and still saves an ordinary outgoing one', async () => {
    useUIStore.setState({ currentProject: 'A' })
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    const r = await switchToProject('B', cached([STUDY, NETWORK, { id: 'a', name: 'A', project_kind: null }]))
    expect(save).toHaveBeenCalledTimes(1)
    expect(activate).toHaveBeenCalledWith('B')
    expect(r).toEqual({ status: 'switched' })
  })

  it('falls back to the ordinary path when the kind cannot be looked up', async () => {
    // A failed list must not strand the user: the switch proceeds exactly as
    // it did before this change, and a genuine study then fails the way it
    // always did rather than in a new way.
    list.mockRejectedValue(new Error('network down'))
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    const r = await switchToProject('B', qc)
    expect(activate).toHaveBeenCalledWith('B')
    expect(r).toEqual({ status: 'switched' })
  })
})


// ── A6 (deferred spec 2026-09-28 §2.3): the hub's queries follow a switch ────
//
// A mid-study project switch must not leave project A's study, review or risk
// rows on project B's cards. Every hub query is keyed by project (`nk`), so
// after `switchToProject` A's queries have no observer left and B's are
// fetched — once each.
describe('switchToProject and the hub-design queries (A6)', () => {
  it("A's eh_study / eh_review / fmea_modes go inactive; B's are fetched once each", async () => {
    const { createElement } = await import('react')
    const { QueryClient, QueryClientProvider, useQuery } = await import('@tanstack/react-query')
    const { renderHook, waitFor } = await import('@testing-library/react')
    const { useHubStudy, useHubReview } = await import('../pages/hubDesign/useHubData')
    const { nk } = await import('./queryKeys')
    // A project-keyed risk-table observer, as FmeaTab and the Improve card
    // keep one (the retired A1-FE probe used to stand in for them here).
    const useModes = () => {
      const project = useUIStore(s => s.currentProject)
      return useQuery({ queryKey: nk(project, 'results', 'fmea_modes'),
        queryFn: () => getFmeaModes(), enabled: !!project })
    }

    useUIStore.setState({ currentProject: 'A' })
    const per = (p: string | null) => p === 'A'
      ? { study: { status: 'running' }, review: { status: 'ok', findings: [{ id: 'a-only' }] }, modes: { per_mode: [{ name: 'a_gen' }], sweep_status: null } }
      : { study: null, review: null, modes: { per_mode: [{ name: 'b_gen' }], sweep_status: null } }
    getEhStudy.mockImplementation(async () => per(useUIStore.getState().currentProject).study)
    getEhReview.mockImplementation(async () => per(useUIStore.getState().currentProject).review)
    getFmeaModes.mockImplementation(async () => per(useUIStore.getState().currentProject).modes)
    activate.mockResolvedValue({ activated: 'B', evicted: [] })

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: React.ReactNode }) =>
      createElement(QueryClientProvider, { client }, children)
    renderHook(() => ({ study: useHubStudy(), review: useHubReview(true), modes: useModes() }),
      { wrapper })
    await waitFor(() => expect(client.getQueryData(nk('A', 'results', 'fmea_modes'))).toBeTruthy())
    await waitFor(() => expect(client.getQueryData(nk('A', 'results', 'eh_review'))).toBeTruthy())
    getEhStudy.mockClear(); getEhReview.mockClear(); getFmeaModes.mockClear()

    const r = await switchToProject('B', client as never)
    expect(r).toEqual({ status: 'switched' })

    await waitFor(() => expect(getFmeaModes).toHaveBeenCalledTimes(1))
    // B's one fetch, plus abortRunningSim's single "is a study running?" probe of A (template-e2e 25).
    await waitFor(() => expect(getEhStudy).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(getEhReview).toHaveBeenCalledTimes(1))
    for (const root of ['eh_study', 'eh_review', 'fmea_modes']) {
      const old = client.getQueryCache().find({ queryKey: nk('A', 'results', root), exact: true })
      expect(old?.isActive(), `A's ${root} still observed`).toBe(false)
      const cur = client.getQueryCache().find({ queryKey: nk('B', 'results', root), exact: true })
      expect(cur?.isActive(), `B's ${root} observed`).toBe(true)
    }
    // No cross-project rows: B's modes are B's.
    expect(JSON.stringify(client.getQueryData(nk('B', 'results', 'fmea_modes')))).not.toContain('a_gen')
    await new Promise(res => setTimeout(res, 50))
    expect(getFmeaModes).toHaveBeenCalledTimes(1)
    expect(getEhStudy).toHaveBeenCalledTimes(2)
  })
})


// ── template-e2e 59 item 3: any study other than the Guided one ───────────
//
// The Guided (EH) study is still stopped on the way out (template-e2e 25).
// Any other study refuses the switch, cause first, and names the project; the
// entry point's toast offers "Abort and switch" (`studySwitchToast`).
describe('switchToProject while a study runs on the current project', () => {
  const running = (study: string, label: string) => ({
    study, label, aborting: false, kind: null, study_id: null,
    running: [{ study, label, aborting: false, kind: null, study_id: null }],
  })

  it('a margin-loop study refuses the switch with the label, before any save or activate', async () => {
    useUIStore.setState({ currentProject: 'A' })
    getRunningStudy.mockResolvedValue(running('margin_loop', 'a margin-loop study'))
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    const r = await switchToProject('B', qc)
    expect(r).toEqual({
      status: 'busy-study', label: 'a margin-loop study',
      message: 'A margin-loop study is running on \u201cA\u201d. Wait for it to finish, or abort it, then switch.',
    })
    expect(save).not.toHaveBeenCalled()
    expect(activate).not.toHaveBeenCalled()
    expect(useUIStore.getState().currentProject).toBe('A')
  })

  it('the Guided study is still stopped and the switch goes ahead (unchanged)', async () => {
    useUIStore.setState({ currentProject: 'A' })
    getRunningStudy.mockResolvedValue(running('eh_study', 'an Energy Hub study'))
    getEhStudy.mockResolvedValueOnce({ status: 'running' }).mockResolvedValue({ status: 'aborted' })
    abortEhStudy.mockResolvedValue({ status: 'running', aborting: true })
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    const r = await switchToProject('B', qc)
    expect(r).toEqual({ status: 'switched' })
    expect(abortEhStudy).toHaveBeenCalledTimes(1)
    expect(activate).toHaveBeenCalledWith('B')
  })

  it('a failed probe refuses the switch, as a delete does (review fix 3)', async () => {
    useUIStore.setState({ currentProject: 'A' })
    getRunningStudy.mockRejectedValue(new Error('Network Error'))
    activate.mockResolvedValue({ activated: 'B', evicted: [] })
    await expect(switchToProject('B', qc)).resolves.toEqual({ status: 'busy-study',
      message: 'Could not check whether a study is running. Try again in a moment.' })
    expect(activate).not.toHaveBeenCalled()
    expect(useUIStore.getState().currentProject).toBe('A')
  })
})


it('reports the refusal for this save attempt only when the caller opts in', async () => {
  useUIStore.setState({ currentProject: 'A' })
  const refusal = { response: { status: 403, data: { detail: 'A is view only.' } } }
  const onRefused = vi.fn().mockReturnValue(false)
  save.mockRejectedValueOnce(refusal)
  expect(await saveBeforeLeaving('A', false, onRefused)).toBe(false)
  expect(onRefused).toHaveBeenCalledExactlyOnceWith(refusal)
  save.mockRejectedValueOnce(refusal)
  expect(await saveBeforeLeaving('A')).toBe(true)
  expect(onRefused).toHaveBeenCalledTimes(1)
})
