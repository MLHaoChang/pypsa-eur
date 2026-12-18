// project-viewer-role 08: a viewer's requeue and add-to-queue controls are
// disabled with the view-only reason; the backend refusal stays the safety net.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { SolveJob } from '../api/solveQueue'
import { useUIStore } from '../store/uiStore'
import SolveQueuePanel from './SolveQueuePanel'

const job = (id: string, project: string): SolveJob => ({
  id, project_id: project, project_key: null, status: 'completed', position: null, objective: null,
  solve_time: null, condition: null, error: null, enqueued_at: 0, started_at: 0, finished_at: 1,
  can_dismiss: false, started_by_me: true,
} as SolveJob)
let jobs: SolveJob[] = []

vi.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ user: null }) }))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs, running: [], paused: false }, isLoading: false, isError: false }),
  useEnqueueSolve: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAbortJob: () => ({ mutate: vi.fn(), isPending: false }),
  useClearFinished: () => ({ mutate: vi.fn(), isPending: false }),
  usePauseQueue: () => ({ mutate: vi.fn(), isPending: false }),
  useResumeQueue: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelQueued: () => ({ mutate: vi.fn(), isPending: false }),
  useRequeueJob: () => ({ mutate: vi.fn(), isPending: false }),
  useDismissJob: () => ({ mutate: vi.fn(), isPending: false }),
}))

afterEach(() => { cleanup(); useUIStore.getState().setProjectAccess({ my_access: 'edit' }); useUIStore.setState({ currentProject: null }) })

function renderPanel() {
  render(<QueryClientProvider client={new QueryClient()}><SolveQueuePanel /></QueryClientProvider>)
}

describe('solve queue for a viewer', () => {
  it('disables Run again on a row of the viewed project, with the reason, and leaves other projects alone', () => {
    jobs = [job('a', 'mine'), job('b', 'theirs')]
    useUIStore.setState({ currentProject: 'mine' })
    useUIStore.getState().setProjectAccess({ my_access: 'view' })
    renderPanel()
    const [first, second] = screen.getAllByLabelText('Run again') as HTMLButtonElement[]
    expect(first.disabled).toBe(true)
    expect(first.title).toContain('Ask its owner for edit access')
    expect(second.disabled).toBe(false)
  })

  it('keeps Run again enabled for an editor', () => {
    jobs = [job('a', 'mine')]
    useUIStore.setState({ currentProject: 'mine' })
    renderPanel()
    expect((screen.getByLabelText('Run again') as HTMLButtonElement).disabled).toBe(false)
  })
})
