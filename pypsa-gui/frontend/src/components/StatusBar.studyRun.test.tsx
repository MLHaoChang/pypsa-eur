// Expert audit 04: a reliability study runs outside the solver, so the bar names it instead of "Idle".
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StatusBar from './StatusBar'
import { networkApi } from '../api/network'
import { resultsApi, simulationApi } from '../api/simulation'
import { solveQueueApi } from '../api/solveQueue'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { STUDY_RUNNING_WORD } from '../utils/runStatus'

vi.mock('../api/network')
vi.mock('../api/simulation')
vi.mock('../api/solveQueue', async orig => ({ ...(await orig<object>()), solveQueueApi: { list: vi.fn() } }))
vi.mock('../api/scenarioBundle', async orig => ({ ...(await orig<object>()), scenarioBundleApi: { get: vi.fn().mockResolvedValue(null) } }))

function renderBar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><StatusBar /></QueryClientProvider>)
}
const bar = () => screen.getByRole('region', { name: 'Project status' }).textContent

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: 'Alpha', projectName: 'Alpha' })
  useSimulationStore.setState({ status: 'idle', runStartedAt: null, logLines: [] })
  vi.mocked(networkApi.getMeta).mockResolvedValue({ bus_count: 1 } as never)
  vi.mocked(networkApi.getSnapshots).mockResolvedValue({ count: 24 } as never)
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue({ status: 'idle' } as never)
  vi.mocked(solveQueueApi.list).mockResolvedValue({ jobs: [] } as never)
})

describe('StatusBar reliability study', () => {
  it('says the header pill\'s words while the study runs', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running' } as never)
    renderBar()
    expect((await screen.findByTestId('study-run')).textContent).toBe(STUDY_RUNNING_WORD)
    expect(STUDY_RUNNING_WORD).toBe('Running study…')
    expect(bar()).not.toMatch(/Idle/)
  })

  it('reads Idle once the study has finished', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done' } as never)
    renderBar()
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalled())
    expect(screen.queryByTestId('study-run')).toBeNull()
    expect(bar()).toMatch(/Idle/)
  })
})
