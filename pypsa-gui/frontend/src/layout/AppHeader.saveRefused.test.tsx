// The header Save against a server that cannot look up the project: the real
// client and the real `projectsApi`, only the network is played.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { beforeEach, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import AppHeader from './AppHeader'
import client from '../api/client'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { WRITABLE } from '../utils/lockState'

vi.mock('react-hot-toast', () => {
  const t = Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), dismiss: vi.fn(), loading: vi.fn() })
  return { default: t, toast: t }
})
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: () => undefined,
}))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))

const REFUSED = 'Your project could not be looked up just now, so this request was not carried out. Try again in a moment.'
const OLD = '2026-01-01T00:00:00.000Z'

beforeEach(() => {
  useUIStore.setState({
    currentProject: 'demo', projectName: 'demo', uiMode: 'expert', projectMismatch: null,
    lastSavedByProject: { demo: OLD },
  })
  useUIStore.getState().setLockState(WRITABLE)
  useSimulationStore.setState({ status: 'idle' })
})

it('a refused Save says so on every click and leaves the project unsaved', async () => {
  const saves: InternalAxiosRequestConfig[] = []
  client.defaults.adapter = async (config) => {
    if (config.method === 'post' && config.url === '/projects/demo') saves.push(config)
    throw new AxiosError('failed', undefined, config, undefined, {
      status: 503, statusText: '', headers: {}, config,
      data: { code: 'project_lookup_unavailable', detail: REFUSED },
    })
  }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AppHeader /></MemoryRouter>
    </QueryClientProvider>,
  )
  for (const click of [1, 2]) {
    vi.mocked(toast.error).mockClear()
    await userEvent.click(screen.getByRole('button', { name: 'Save project' }))
    await waitFor(() => expect(saves).toHaveLength(click))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(REFUSED, { id: REFUSED }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Save failed'))
  }
  expect(toast.success).not.toHaveBeenCalled()
  expect(useUIStore.getState().lastSavedByProject.demo).toBe(OLD)
})
