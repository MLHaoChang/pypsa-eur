// pio/10: a Study job's `/log_stream` never says `done`; when the queue lists the
// attached job as completed, the header leaves Abort/Running and the log stream is closed.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppHeader from './AppHeader'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { WRITABLE } from '../utils/lockState'

const q = vi.hoisted(() => ({ status: 'running', closed: vi.fn() }))
const job = () => ({ id: 'j1', project_id: 'Demo', kind: 'gridspine', status: q.status, position: 0 })
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [job()], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: (l: { jobs: ReturnType<typeof job>[] }, n: string) =>
    l.jobs.find(j => j.project_id === n && (j.status === 'running' || j.status === 'queued')),
}))
vi.mock('../api/simulation', async (orig) => ({
  ...(await orig<typeof import('../api/simulation')>()),
  createLogStream: vi.fn(() => q.closed),
}))
vi.mock('../hooks/useProjectRun', () => ({ useProjectRun: () => null }))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))

function tree() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}><MemoryRouter><AppHeader /></MemoryRouter></QueryClientProvider>
}

beforeEach(() => {
  q.status = 'running'
  q.closed.mockClear()
  useUIStore.setState({ currentProject: 'Demo', projectName: 'Demo', uiMode: 'expert', activeSlidePanel: null })
  useUIStore.getState().setLockState(WRITABLE)
  useSimulationStore.setState({ status: 'idle' })
})

describe('AppHeader after a Study job completes in the queue', () => {
  it('leaves Abort and Running, and closes the log stream', () => {
    const { rerender } = render(tree())
    expect(useSimulationStore.getState().status).toBe('running')
    expect(screen.getByText(/Abort/)).toBeTruthy()
    q.status = 'completed'
    rerender(tree())
    expect(useSimulationStore.getState().status).toBe('idle')
    expect(screen.queryByText(/Abort/)).toBeNull()
    expect(q.closed).toHaveBeenCalled()
  })
})
