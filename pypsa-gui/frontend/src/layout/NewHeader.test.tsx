// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The header of the new page frame with the app's own state behind it.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import AppHeader from './AppHeader'
import { OpenEditLock, OpenOtherProject } from './NewHeader'
import { networkApi } from '../api/network'
import { projectsApi } from '../api/projects'
import { setAuthEnabled } from '../auth/config'
import { useSimulationStore } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'
import { stopRunningStudy, switchToProject } from '../utils/projectActions'
import { useSaveActivity } from '../utils/saveProject'

vi.mock('../api/projects', async orig => {
  const real = await orig<typeof import('../api/projects')>()
  return { ...real, projectsApi: { ...real.projectsApi, save: vi.fn(), list: vi.fn(), load: vi.fn() } }
})
vi.mock('../api/network', async orig => {
  const real = await orig<typeof import('../api/network')>()
  return { ...real, networkApi: { ...real.networkApi, undoInfo: vi.fn() } }
})
vi.mock('../utils/projectActions', async orig => ({ ...await orig<typeof import('../utils/projectActions')>(), stopRunningStudy: vi.fn(), switchToProject: vi.fn() }))
vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), dismiss: vi.fn(), loading: vi.fn() }) }))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: () => undefined,
}))
vi.mock('../auth/AuthModeProvider', () => ({ useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }) }))

const Place = () => <p data-testid="place">{useLocation().pathname}</p>
function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/app']}><AppHeader inNewFrame /><OpenOtherProject /><OpenEditLock /><main id="main-content" tabIndex={-1}><Place /></main></MemoryRouter>
    </QueryClientProvider>,
  )
}
const button = (name: string | RegExp) => screen.queryByRole('button', { name })
const reject409 = (detail: unknown) => Object.assign(new Error('409'), { response: { status: 409, data: { detail } } })
const undoInfo = (unsaved: boolean) => vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: unsaved ? 1 : 0, unsaved, project: 'demo', last_saved_at: null } as never)

// A save loads this page on demand. The first load can take longer than `waitFor` waits.
beforeAll(async () => { await import('../pages/TopologyCanvas') }, 60_000)

beforeEach(() => {
  vi.clearAllMocks()
  setAuthEnabled(false)
  vi.mocked(projectsApi.list).mockResolvedValue([])
  undoInfo(true)
  useSaveActivity.setState({ saving: [], refused: null })
  useUIStore.setState({ currentProject: 'demo', projectName: 'demo', uiMode: 'guided', projectMismatch: null, activeSlidePanel: null, assistantDockOpen: false, paletteMode: null })
  useUIStore.getState().setLockState(WRITABLE)
  useSimulationStore.setState({ status: 'idle', logLines: [] })
})

describe('the new header', () => {
  it('opens what its buttons say, and is the only header landmark', async () => {
    show()
    const user = userEvent.setup()
    const panel = () => useUIStore.getState().activeSlidePanel
    expect(screen.getAllByRole('banner')).toHaveLength(1)
    // The old row under it has no second way to the search.
    expect(screen.queryByTitle(/^Command palette/)).toBeNull()
    await user.click(button('Search')!)
    expect(useUIStore.getState().paletteMode).toBe('all')
    await user.click(button('Library')!)
    expect(panel()).toBe('library')
    await user.click(button(/project and scenarios/)!)
    expect(panel()).toBe('scenarios')
    await user.click(await screen.findByRole('button', { name: /, versions$/ }))
    expect(panel()).toBe('snapshots')
    await user.click(screen.getByRole('radio', { name: 'Expert' }))
    expect(useUIStore.getState().uiMode).toBe('expert')
    await user.click(button('Assistant')!)
    expect(useUIStore.getState().assistantDockOpen).toBe(true)
    expect(button('Assistant')).toBeNull()
    await user.click(button('GridSpine, your projects')!)
    expect(screen.getByTestId('place').textContent).toBe('/projects')
  })

  it('has one of each: today\'s row under it shows no second save or mode switch', async () => {
    show()
    expect(await screen.findByRole('button', { name: 'Save' })).toBeTruthy()
    expect(button('Save project')).toBeNull()
    expect(screen.getAllByRole('radiogroup', { name: 'Mode' })).toHaveLength(1)
    expect(screen.queryByTestId('ui-mode-guided')).toBeNull()
  })

  it.each([
    ['of a project', [{ id: '2', name: 'demo', parent_project: 'Port' }]],
    ['of another scenario', [{ id: '2', name: 'Big port', parent_project: 'Port' }, { id: '3', name: 'demo', parent_project: 'Big port' }]],
  ])('names the project and the scenario, for a scenario %s', async (_, scenarios) => {
    vi.mocked(projectsApi.list).mockResolvedValue([{ id: '1', name: 'Port' }, ...scenarios] as never)
    show()
    expect(await screen.findByRole('button', { name: /^Port.*demo$/ })).toBeTruthy()
  })
})

describe('saving from the new header', () => {
  it('saves, and offers no "Save" when all is saved', async () => {
    undoInfo(false)
    show()
    expect(await screen.findByRole('button', { name: /^Saved.*versions$/ })).toBeTruthy()
    expect(button('Save')).toBeNull()
  })

  it('a refused save stays "Not saved" and says why at every click', async () => {
    vi.mocked(projectsApi.save).mockRejectedValue(reject409({ error_kind: 'study_in_flight', message: 'A study is running.' }))
    show()
    for (let click = 1; click <= 2; click++) {
      await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
      // Other reads of this page fail too in the test, so count only this sentence.
      await waitFor(() => expect(vi.mocked(toast.error).mock.calls.filter(c => String(c[0]).includes('A study is running.'))).toHaveLength(click))
      expect(await screen.findByText(/A study is running\./)).toBeTruthy()
      expect(button(/^Not saved/)).toBeTruthy()
    }
    expect(projectsApi.save).toHaveBeenCalledTimes(2)
  })

  it('no answer: still "Not saved"', async () => {
    vi.mocked(projectsApi.save).mockRejectedValue(Object.assign(new Error('Network Error'), { request: {} }))
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByText(/^The server did not answer\./)).toBeTruthy()
    expect(button(/^Not saved/)).toBeTruthy()
  })

  it('asks before a save removes stored results', async () => {
    vi.mocked(projectsApi.save).mockRejectedValue(reject409({ error_kind: 'stored_results_replaced', message: 'Saving removes them.' }))
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Saving removes them.')).toBeTruthy()
    expect(projectsApi.save).toHaveBeenCalledTimes(1)
  })
})

describe('who may change the project', () => {
  it('a second user sees who is editing and can neither save nor undo', async () => {
    setAuthEnabled(true)
    useUIStore.getState().setLockState({ readOnly: true, reason: 'locked-by-user', holderEmail: 'a@example.org' })
    show()
    expect(screen.getByText(/a@example\.org is currently editing/)).toBeTruthy()
    expect(await screen.findByRole('button', { name: /^View only/ })).toBeTruthy()
    expect(button('Save')).toBeNull()
    expect((screen.getByRole('button', { name: /^Undo/ }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('says nothing about locks without sign-in', () => {
    useUIStore.getState().setLockState({ readOnly: true, reason: 'locked-by-user', holderEmail: null })
    show()
    expect(screen.queryByText(/is editing this project/)).toBeNull()
  })

  it('another project on the server: says so, and a save posts nothing', async () => {
    useUIStore.setState({ projectMismatch: { tab: 'demo', backend: 'other' } })
    show()
    expect(screen.getByRole('alert').textContent).toContain('This tab shows demo, but the app is now on other.')
    expect(button('Reload demo')).toBeTruthy()
    expect(button('Switch to other')).toBeTruthy()
    expect(await screen.findByRole('button', { name: /^Not known if saved/ })).toBeTruthy()
    expect(button('Save')).toBeNull()
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    expect(projectsApi.save).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalled()
  })

  it('offers to abort the study only beside its reason, and starts nothing else meanwhile', async () => {
    let stopped: (r: unknown) => void = () => {}
    vi.mocked(stopRunningStudy).mockReturnValue(new Promise(r => { stopped = r as never }) as never)
    const busyStudy = { status: 'busy-study', message: 'A study is running.', label: 'the study' }
    vi.mocked(switchToProject).mockResolvedValue(busyStudy as never)
    vi.mocked(projectsApi.load).mockRejectedValue(new Error('no'))
    useUIStore.setState({ projectMismatch: { tab: 'demo', backend: 'other' } })
    show()
    await userEvent.click(button('Switch to other')!)
    expect(await screen.findByRole('button', { name: 'Abort and switch' })).toBeTruthy()
    await userEvent.click(button('Reload demo')!)
    await waitFor(() => expect(projectsApi.load).toHaveBeenCalledTimes(1))
    expect(button(/^Abort and switch/)).toBeNull()

    await userEvent.click(await screen.findByRole('button', { name: 'Switch to other' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Abort and switch' }))
    await userEvent.click(button(/^Reload demo/)!)
    expect(projectsApi.load).toHaveBeenCalledTimes(1)
    vi.mocked(switchToProject).mockResolvedValue({ status: 'switched' } as never)
    stopped({ ok: true })
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  })

  it('gives the keyboard focus to the page when its line goes', async () => {
    vi.mocked(switchToProject).mockResolvedValue({ status: 'switched' } as never)
    useUIStore.setState({ projectMismatch: { tab: 'demo', backend: 'other' } })
    show()
    await userEvent.click(button('Switch to other')!)
    await waitFor(() => expect(document.activeElement?.id).toBe('main-content'))
  })
})
