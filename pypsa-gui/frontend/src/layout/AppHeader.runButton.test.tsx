// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import AppHeader from './AppHeader'
import { useSimulationStore } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'
import { saveProjectQuietly } from '../utils/projectActions'
import toast from 'react-hot-toast'

const queue = vi.hoisted(() => ({
  jobs: [] as Array<{ id: string; project_id: string; status: string; position: number | null }>,
  enqueue: vi.fn(), abort: vi.fn(),
}))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: queue.jobs, running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: queue.enqueue, isPending: false }),
  useAbortJob: () => ({ mutateAsync: queue.abort, isPending: false }),
  activeJobForProject: (list: { jobs: typeof queue.jobs } | undefined, name: string) =>
    list?.jobs.find(j => j.project_id === name),
}))
vi.mock('../api/simulation', async (orig) => ({
  ...(await orig<typeof import('../api/simulation')>()),
  createLogStream: vi.fn(() => () => {}),
}))
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  saveProjectQuietly: vi.fn(async () => true),
}))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))
vi.mock('../api/projects', () => ({ projectsApi: { list: vi.fn().mockResolvedValue([{ id: 'Demo', name: 'Demo' }]) } }))

const JOB = { id: 'job-1', project_id: 'Demo', status: 'running', position: null }

function header() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}><MemoryRouter><AppHeader /></MemoryRouter></QueryClientProvider>
}

beforeEach(() => {
  vi.clearAllMocks()
  queue.jobs = []
  useUIStore.setState({ currentProject: 'Demo', projectName: 'Demo', uiMode: 'expert' })
  useUIStore.getState().setLockState(WRITABLE)
  useSimulationStore.setState({ status: 'idle' })
})
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('the Run button', () => {
  it.each(['guided', 'expert'] as const)('stands after the runs and the status, right before the switch (%s)', async mode => {
    queue.jobs = [JOB]
    useUIStore.setState({ uiMode: mode })
    render(header())
    const run = await screen.findByTestId('run-button')
    const before = (a: Element, b: Element) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)
    expect(before(screen.getByTestId('runs-indicator'), screen.getByTestId('run-status'))).toBe(true)
    expect(before(screen.getByTestId('run-status'), run)).toBe(true)
    expect(run.nextElementSibling).toBe(screen.getByTestId('ui-mode-switch'))
  })

  it('a double click starts a run and does not abort it; a later click does', async () => {
    let solving = () => {}
    queue.enqueue.mockImplementation(async () => { queue.jobs = [JOB]; solving(); return JOB })
    const { rerender } = render(header())
    solving = () => rerender(header())
    const run = await screen.findByTestId('run-button')
    expect(run.textContent).toContain('Run')
    vi.useFakeTimers({ toFake: ['Date'] })
    await act(async () => { fireEvent.click(run) })
    expect(queue.enqueue).toHaveBeenCalledTimes(1)
    const abort = await screen.findByText('Abort')
    vi.setSystemTime(Date.now() + 400)
    await act(async () => { fireEvent.click(abort) })
    expect(queue.abort).not.toHaveBeenCalled()
    vi.setSystemTime(Date.now() + 700)
    await act(async () => { fireEvent.click(abort) })
    expect(queue.abort).toHaveBeenCalledWith('job-1')
  })

  it.each([
    [true, 'Not saved: saving would remove stored results. Choose Save to decide.'],
    [false, 'Save failed — cannot queue the solve.'],
  ])('a refused save queues nothing and says why (stored results: %s)', async (saveHeldForResults, words) => {
    const said = vi.spyOn(toast, 'error').mockImplementation(() => '')
    vi.mocked(saveProjectQuietly).mockResolvedValueOnce(false)
    useUIStore.setState({ saveHeldForResults })
    render(header())
    const run = await screen.findByTestId('run-button')
    await act(async () => { fireEvent.click(run) })
    expect(said).toHaveBeenCalledWith(words)
    expect(queue.enqueue).not.toHaveBeenCalled()
    useUIStore.setState({ saveHeldForResults: false })
  })
})
