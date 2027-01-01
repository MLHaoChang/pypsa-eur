// A2 (deferred spec 2026-09-28 §2.1, "Autosave" and "Sidebar 409 branch").
//
// While the tab and the backend disagree about the open project, autosave is
// suspended through `guardProjectMutation` (one WARN per tick, nothing
// posted) and the manual Save button says why in its title. A save refused
// with the identity 409 ("Backend network is bound to project 'Y', not 'X'")
// raises the mismatch at once from the detail's names. And the 409 branch no
// longer runs `String(detail)` on a dict: a manual save refused with the
// `study_in_flight` dict toasts the backend's sentence, not "[object Object]"
// or the empty-network sentence.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import Sidebar from './Sidebar'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { WRITABLE } from '../utils/lockState'
import { projectsApi } from '../api/projects'
import { networkApi } from '../api/network'
import { simulationApi } from '../api/simulation'
import { downloadProjectBundle } from '../utils/projectActions'
import { useSaveActivity } from '../utils/saveProject'

vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
}))
vi.mock('../hooks/useLocalSettings', () => ({ useLocalSettingsAvailable: () => false }))
vi.mock('../api/projects')
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  abortRunningSim: vi.fn().mockResolvedValue(true),
  downloadProjectBundle: vi.fn().mockResolvedValue('download'),
}))

const SENTENCE = 'This tab shows demo, but the app is now on other. Changes from this tab are paused.'
const FIVE_MIN = 5 * 60 * 1000

function renderSidebar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Sidebar /></MemoryRouter>
    </QueryClientProvider>,
  )
}

function reject409(detail: unknown) {
  return Object.assign(new Error('Request failed with status code 409'), {
    response: { status: 409, data: { detail } },
  })
}

const logLines = () => useSimulationStore.getState().logLines

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({
    currentProject: 'demo', projectName: 'demo', sidebarMode: 'expanded', recents: [],
    autosaveEnabled: true, projectMismatch: null, projectSwitchInProgress: false, uiMode: 'expert',
  })
  useUIStore.getState().setLockState(WRITABLE)
  useUIStore.getState().setSolvingReadOnly(false)
  useSimulationStore.setState({ status: 'idle', logLines: [] })
  vi.mocked(projectsApi.list).mockResolvedValue([])
  vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'demo', bus_count: 3, ts_columns_saved: 0 } as never)
  vi.spyOn(toast, 'error').mockImplementation(() => '')
  vi.spyOn(toast, 'success').mockImplementation(() => '')
  vi.spyOn(networkApi, 'undoInfo').mockResolvedValue({ depth: 0, unsaved: false } as never)
  vi.spyOn(networkApi, 'getMeta').mockResolvedValue(
    { name: 'demo', bus_count: 3, snapshot_count: 1, loaded_project: 'demo' } as never)
  vi.spyOn(simulationApi, 'preflight').mockResolvedValue({ errors: [], warnings: [] } as never)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  useUIStore.setState({ projectMismatch: null, autosaveEnabled: false })
})

async function tickAutosave() {
  await act(async () => { await vi.advanceTimersByTimeAsync(FIVE_MIN + 10) })
}

describe('autosave while the tab and the backend disagree', () => {
  it('posts nothing and logs one WARN per tick', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    act(() => { useUIStore.getState().setProjectMismatch({ tab: 'demo', backend: 'other' }) })
    await tickAutosave()
    expect(projectsApi.save).not.toHaveBeenCalled()
    const warns = logLines().filter(l => / WARN Autosave skipped/.test(l))
    expect(warns).toHaveLength(1)
    expect(warns[0]).toContain(SENTENCE)
  })

  it('the control: without a mismatch the tick saves', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    await tickAutosave()
    await waitFor(() => expect(projectsApi.save).toHaveBeenCalledTimes(1))
  })

  it('a save refused for stored results shows on the card until one goes through', async () => {
    await import('../pages/TopologyCanvas') // loaded on demand after a save; slow on a busy machine
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(projectsApi.save).mockRejectedValueOnce(reject409({
      error_kind: 'stored_results_replaced', message: 'Project “demo” has stored results.', results: ['lost load'] }))
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    // The answer, not only the call: it restarts the autosave interval.
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    const words = 'Not saved: saving would remove stored results. Choose Save to decide.'
    expect(screen.queryByText(words)).toBeNull()
    await tickAutosave()
    expect(await screen.findByText(words)).toBeTruthy()
    // A time seeded from the projects list is not a save.
    act(() => useUIStore.getState().markProjectSaved('demo', new Date().toISOString()))
    expect(screen.getByText(words)).toBeTruthy()
    await tickAutosave()
    await waitFor(() => expect(screen.queryByText(words)).toBeNull())
  })

  it('posts nothing while a queue job or Guided study is solving the project (the 409 source)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    act(() => { useUIStore.getState().setSolvingReadOnly(true) })
    await tickAutosave()
    expect(projectsApi.save).not.toHaveBeenCalled()
    expect(logLines().some(l => /Autosave paused/.test(l))).toBe(true)
  })

  it('an identity 409 ("bound to project") raises the mismatch from the detail\'s names', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(projectsApi.save).mockRejectedValue(reject409(
      "Backend network is bound to project 'other', not 'demo'. It was loaded/swapped out from "
      + "under this client (another tab, an external client, or a load that bypassed this save's "
      + "caller). Refusing to overwrite 'demo' with the wrong network. Reload 'demo' to resync, then retry."))
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    await tickAutosave()
    await waitFor(() => expect(useUIStore.getState().projectMismatch)
      .toEqual({ tab: 'demo', backend: 'other' }))
    expect(logLines().filter(l => / WARN Autosave skipped/.test(l))).toHaveLength(1)
    expect(toast.error).not.toHaveBeenCalled()
  })
})

describe('what a finished duplicate says', () => {
  it.each([[undefined, undefined, 1], [undefined, 'the notice about the grid study', 1], ['the notice of the save', undefined, 0], ['the notice of the save', 'the notice about the grid study', 0]])('with side_files_warning %j and grid_study_warning %j: %i success toast', async (side_files_warning, grid_study_warning, toasts) => {
    vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'demo_copy', bus_count: 3, ts_columns_saved: 0, side_files_warning, grid_study_warning } as never)
    renderSidebar()
    await userEvent.click(screen.getByRole('button', { name: 'Project menu' }))
    await userEvent.click(await screen.findByText('Duplicate project'))
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    await waitFor(() => expect(downloadProjectBundle).toHaveBeenCalled())
    await act(async () => {})
    expect(projectsApi.save).toHaveBeenCalledTimes(1)
    expect(toast.success).toHaveBeenCalledTimes(toasts)
  })
})

describe('a save the server refuses because it cannot look up the project', () => {
  const refusal = () => Object.assign(new Error('Request failed with status code 503'), {
    response: { status: 503, data: { code: 'project_lookup_unavailable', detail: 'not carried out' } },
  })

  const OLD = '2026-01-01T00:00:00.000Z'
  const lastSaved = () => useUIStore.getState().lastSavedByProject.demo

  it('autosave leaves the project unsaved and saves it at the next tick', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    useUIStore.setState({ lastSavedByProject: { demo: OLD } })
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 1, unsaved: true } as never)
    vi.mocked(projectsApi.save).mockRejectedValueOnce(refusal())
    renderSidebar()
    await waitFor(() => expect(networkApi.getMeta).toHaveBeenCalled())
    // The polls are refused too, and keep what they last read.
    vi.mocked(networkApi.getMeta).mockRejectedValue(refusal())
    vi.mocked(networkApi.undoInfo).mockRejectedValue(refusal())
    await tickAutosave()
    await waitFor(() => expect(projectsApi.save).toHaveBeenCalledTimes(1))
    expect(vi.mocked(projectsApi.save).mock.calls[0][5]).toBe(true) // sent by the page itself
    expect(lastSaved()).toBe(OLD)
    expect(screen.getByText(/^Unsaved · last save/)).toBeTruthy()
    await tickAutosave()
    await waitFor(() => expect(projectsApi.save).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(lastSaved()).not.toBe(OLD))
  })
})

it('tells whether the clock of the autosave runs, for "Trying again" in the header', () => {
  const { unmount } = renderSidebar()
  expect(useSaveActivity.getState().autosaves).toBe(true)
  act(() => useUIStore.setState({ autosaveEnabled: false }))
  expect(useSaveActivity.getState().autosaves).toBe(false)
  act(() => useUIStore.setState({ autosaveEnabled: true }))
  unmount()
  expect(useSaveActivity.getState().autosaves).toBe(false)
})
