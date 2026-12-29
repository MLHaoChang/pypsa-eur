// Queuing the open project saves it first. A save refused because it would remove
// stored results is no running solve: say what holds it, and queue nothing.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import SolveQueuePanel from './SolveQueuePanel'
import { projectsApi } from '../api/projects'

const mutateAsync = vi.fn()
const noteSaveHeldForResults = vi.hoisted(() => vi.fn())

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))
vi.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ user: { is_super_admin: true, role: 'admin' } }) }))
vi.mock('../store/uiStore', () => ({
  useUIStore: () => ({ currentProject: 'demo', openTabs: [{ name: 'demo', lastInteractedAt: 0 }], markProjectSaved: vi.fn(), noteSaveHeldForResults }),
}))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false }, isLoading: false, isError: false }),
  useEnqueueSolve: () => ({ mutate: vi.fn(), mutateAsync, isPending: false }),
  useAbortJob: () => ({ mutate: vi.fn(), isPending: false }),
  useClearFinished: () => ({ mutate: vi.fn(), isPending: false }),
  usePauseQueue: () => ({ mutate: vi.fn(), isPending: false }),
  useResumeQueue: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelQueued: () => ({ mutate: vi.fn(), isPending: false }),
  useRequeueJob: () => ({ mutate: vi.fn(), isPending: false }),
  useDismissJob: () => ({ mutate: vi.fn(), isPending: false }),
}))

afterEach(() => cleanup())
beforeEach(() => vi.clearAllMocks())

async function addDemo() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SolveQueuePanel />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: /demo/ }))
}

it('a save refused for stored results says so, not that a solve is running', async () => {
  vi.spyOn(projectsApi, 'save').mockRejectedValue({ response: { status: 409, data: { detail: {
    error_kind: 'stored_results_replaced', message: 'Project “demo” has stored results.', results: ['lost load'] } } } })
  await addDemo()
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith(
    'Not saved: saving would remove stored results. Choose Save to decide.'))
  expect(toast.error).toHaveBeenCalledTimes(1)
  expect(noteSaveHeldForResults).toHaveBeenCalledWith('demo')
  expect(mutateAsync).not.toHaveBeenCalled()
})
