// pio/12: Expert's header hides the component chips and search on a Study, and
// while the project kind is still loading; an ordinary project keeps them.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppHeader from './AppHeader'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { WRITABLE } from '../utils/lockState'

const kind = vi.hoisted(() => ({ isStudy: false, pending: false }))
vi.mock('../hooks/useOpenProjectKind', () => ({
  useOpenProjectIsStudy: () => kind.isStudy,
  useOpenProjectKindPending: () => kind.pending,
}))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: () => undefined,
}))
vi.mock('../hooks/useProjectRun', () => ({ useProjectRun: () => null }))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))

function renderHeader() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}><MemoryRouter><AppHeader /></MemoryRouter></QueryClientProvider>,
  )
}

beforeEach(() => {
  kind.isStudy = false
  kind.pending = false
  useUIStore.setState({ currentProject: 'Demo', projectName: 'Demo', uiMode: 'expert', activeSlidePanel: null })
  useUIStore.getState().setLockState(WRITABLE)
  useSimulationStore.setState({ status: 'idle' })
})

describe('Expert header on a Study', () => {
  it('keeps the chips and the search on an ordinary project', () => {
    renderHeader()
    expect(screen.getByPlaceholderText('Search components…')).toBeTruthy()
    expect(screen.getByText(/buses/)).toBeTruthy()
  })

  it('hides them on a Study', () => {
    kind.isStudy = true
    renderHeader()
    expect(screen.queryByPlaceholderText('Search components…')).toBeNull()
    expect(screen.queryByText(/buses/)).toBeNull()
  })

  it('does not flash them while the project kind loads', () => {
    kind.pending = true
    renderHeader()
    expect(screen.queryByPlaceholderText('Search components…')).toBeNull()
  })
})
