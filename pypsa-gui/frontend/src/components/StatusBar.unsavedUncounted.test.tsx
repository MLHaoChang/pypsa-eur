import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StatusBar, { UNSAVED_UNCOUNTED } from './StatusBar'
import { networkApi } from '../api/network'
import { simulationApi } from '../api/simulation'
import { useUIStore } from '../store/uiStore'

vi.mock('../api/network')
vi.mock('../api/simulation')

function renderBar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <StatusBar />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: 'Alpha', projectName: 'Alpha' })
  vi.mocked(networkApi.getMeta).mockResolvedValue({ bus_count: 1 } as never)
  vi.mocked(networkApi.getSnapshots).mockResolvedValue({ count: 24 } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue({ status: 'idle' } as never)
})

// Finance-2 walkthrough 04: unsaved with depth 0 (a solve, a re-derived cost)
// read "0 unsaved changes", which looks clean. It now says unsaved, no count.
describe('StatusBar unsaved state without undoable edits', () => {
  it('depth 0 and unsaved: "Unsaved changes", titled with what it covers', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: true } as never)
    renderBar()
    await waitFor(() => expect(screen.getByText('Unsaved changes')).toBeTruthy())
    expect(screen.getByTitle(UNSAVED_UNCOUNTED)).toBeTruthy()
    expect(screen.queryByText(/0 unsaved/)).toBeNull()
  })

  it('depth N: the count, as before', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 3, unsaved: true } as never)
    renderBar()
    await waitFor(() => expect(screen.getByText('3 unsaved changes')).toBeTruthy())
    expect(screen.getByTitle('3 unsaved edits')).toBeTruthy()
  })

  it('clean: up to date', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false } as never)
    renderBar()
    await waitFor(() => expect(screen.getByTitle('Project is up-to-date')).toBeTruthy())
    expect(screen.queryByText('Unsaved changes')).toBeNull()
  })

  it('a replaced project: neither "Saved" nor up to date until it is reloaded', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false } as never)
    useUIStore.setState({ projectReplaced: 'Alpha', lastSavedByProject: { Alpha: new Date().toISOString() } })
    renderBar()
    await waitFor(() => expect(screen.getByTitle(/the project was replaced; reload it/)).toBeTruthy())
    expect(screen.queryByText(/^Saved/)).toBeNull()
    expect(screen.getByText('Reload needed')).toBeTruthy()
    act(() => { useUIStore.setState({ projectReplaced: null }) })
    await waitFor(() => expect(screen.getByTitle('Project is up-to-date')).toBeTruthy())
    expect(screen.getByText(/^Saved/)).toBeTruthy()
  })
})
