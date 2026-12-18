// DC 37c: a running bundle stage disables Run with a reason and names itself in the pill.
// (Mocks copied from runGate.) W3a: the Run is disabled exactly when the server would refuse, says why by
// section, and its reason opens the field. (Header mocks follow runRequest.)
// UX template audit H2: a result tab's "Run the solve" asks the header to run,
// so the one run path (pre-save, enqueue, log attach) is reused, and it works
// in Guided where the header's idle Run button is hidden.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppHeader from './AppHeader'
import * as flowApi from '../api/flow'
import { scenarioBundleApi } from '../api/scenarioBundle'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'

const { enqueue } = vi.hoisted(() => ({ enqueue: vi.fn(async () => ({ status: 'running', position: 0 })) }))

vi.mock('../api/flow', async (orig) => ({
  ...(await orig<typeof import('../api/flow')>()),
  getProjectFlow: vi.fn(),
}))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [{ id: 'j1', kind: 'scenario_bundle', status: 'queued', project_id: 'fork-1', project_name: 'f', position: 1 }], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: enqueue, isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: vi.fn(() => undefined),
}))
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  saveProjectQuietly: vi.fn(async () => true),
}))
vi.mock('../api/network', () => ({
  networkApi: {
    getBuses: vi.fn().mockResolvedValue([]), getLines: vi.fn().mockResolvedValue([]),
    getGenerators: vi.fn().mockResolvedValue([]), getStorageUnits: vi.fn().mockResolvedValue([]),
    getLoads: vi.fn().mockResolvedValue([]), getLinks: vi.fn().mockResolvedValue([]),
    getMeta: vi.fn().mockResolvedValue({ bus_count: 0 }), undoInfo: vi.fn().mockResolvedValue({ depth: 0 }),
  },
}))
vi.mock('../api/simulation', async (orig) => ({
  ...(await orig<typeof import('../api/simulation')>()),
  simulationApi: {
    getSolverConfig: vi.fn().mockResolvedValue({}),
    getStatus: vi.fn().mockResolvedValue({ running: false }),
  },
  createLogStream: vi.fn(() => () => {}),
}))
vi.mock('../api/projects', () => ({ projectsApi: { list: vi.fn().mockResolvedValue([]) } }))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))

vi.mock('../api/scenarioBundle', async orig => ({ ...(await orig<object>()), scenarioBundleApi: { get: vi.fn() } }))

const view = (run: string | null) => ({
  bundle: { bundle_id: 'b', status: 'ready', run: run ? { run_id: 'r', status: run } : null }, forks: [], comparison: null,
}) as never
function renderHeader() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter><AppHeader /></MemoryRouter></QueryClientProvider>)
}
beforeEach(() => {
  useUIStore.setState({ currentProject: 'demo', projectName: 'demo', uiMode: 'expert', activeSlidePanel: null })
  useUIStore.getState().setLockState(WRITABLE)
  useUIStore.getState().setSolvingReadOnly(false)
  vi.mocked(flowApi.getProjectFlow).mockResolvedValue({
    sections: [], run_request: { optimisation: true, study: false }, notes: [], deferred: false, deferred_reason: null,
    run_ready: true, run_blocker: null, verdicts: { optimisation: { ready: true, blocker: null }, study: null },
  } as never)
})

describe('AppHeader — a running bundle stage', () => {
  it('disables Run with the reason and the pill says Running three futures…', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(view('running'))
    renderHeader()
    const blocker = await screen.findByTestId('run-blocker')
    expect(blocker.textContent).toBe('The three futures are running. Stop them in Three futures, or wait for them to finish.')
    const run = screen.getByRole('button', { name: /^Run/ })
    expect((run as HTMLButtonElement).disabled).toBe(true)
    expect(run.getAttribute('title')).toMatch(/three futures are running/i)
    expect(screen.getByText('Running three futures…')).toBeTruthy()
    // one header indicator for the run, never also the queue's count
    expect(screen.queryByTestId('runs-indicator')).toBeNull()
  })

  it.each(['done', 'failed', 'aborted', null])('Run is free again when the run is %s', async s => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(view(s))
    renderHeader()
    await vi.waitFor(() => expect(scenarioBundleApi.get).toHaveBeenCalled())
    await screen.findByText('Idle')
    expect(screen.queryByTestId('run-blocker')).toBeNull()
    expect((screen.getByRole('button', { name: /^Run/ }) as HTMLButtonElement).disabled).toBe(false)
  })
})
