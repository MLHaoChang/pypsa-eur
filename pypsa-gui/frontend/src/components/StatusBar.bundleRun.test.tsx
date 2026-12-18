// DC 37c: a bundle stage runs outside the solver, so the bar names it instead of "Idle".
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StatusBar from './StatusBar'
import { networkApi } from '../api/network'
import { simulationApi } from '../api/simulation'
import { scenarioBundleApi } from '../api/scenarioBundle'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'

vi.mock('../api/network')
vi.mock('../api/simulation')
vi.mock('../api/scenarioBundle', async orig => ({ ...(await orig<object>()), scenarioBundleApi: { get: vi.fn() } }))

const view = (run: string | null) => ({
  bundle: { bundle_id: 'b', status: 'ready', run: run ? { run_id: 'r', status: run } : null }, forks: [], comparison: null,
})
function renderBar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><StatusBar /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: 'Alpha', projectName: 'Alpha' })
  useSimulationStore.setState({ status: 'idle', runStartedAt: null, logLines: [] })
  vi.mocked(networkApi.getMeta).mockResolvedValue({ bus_count: 1 } as never)
  vi.mocked(networkApi.getSnapshots).mockResolvedValue({ count: 24 } as never)
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue({ status: 'idle' } as never)
})

describe('StatusBar bundle run', () => {
  it.each(['queued', 'running'])('says Running · three futures while a run is %s', async s => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(view(s) as never)
    renderBar()
    expect((await screen.findByTestId('bundle-run')).textContent).toBe('· three futures')
    expect(screen.getByRole('region', { name: 'Project status' }).textContent).toMatch(/Running/)
    expect(screen.getByRole('region', { name: 'Project status' }).textContent).not.toMatch(/Idle/)
  })

  it.each(['done', 'done_with_failures', 'failed', 'aborted', 'interrupted', null])('reads Idle again when the run is %s', async s => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(view(s) as never)
    renderBar()
    await waitFor(() => expect(scenarioBundleApi.get).toHaveBeenCalled())
    expect(screen.queryByTestId('bundle-run')).toBeNull()
    expect(screen.getByRole('region', { name: 'Project status' }).textContent).toMatch(/Idle/)
  })
})
