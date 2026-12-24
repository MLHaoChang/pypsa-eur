// Expert audit 04: a reliability study runs outside the solver, so the bar names it instead of "Idle".
import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StatusBar from './StatusBar'
import { networkApi } from '../api/network'
import { resultsApi, simulationApi } from '../api/simulation'
import { solveQueueApi } from '../api/solveQueue'
import { scenarioBundleApi } from '../api/scenarioBundle'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import { STUDY_RUNNING_WORD } from '../utils/runStatus'

vi.mock('../api/network')
vi.mock('../api/simulation')
vi.mock('../api/solveQueue', async orig => ({ ...(await orig<object>()), solveQueueApi: { list: vi.fn() } }))
vi.mock('../api/scenarioBundle', async orig => ({ ...(await orig<object>()), scenarioBundleApi: { get: vi.fn() } }))

// STATUS_COLORS.running in StatusBar.tsx.
const STATUS_COLORS_RUNNING = 'text-warn'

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
  vi.mocked(scenarioBundleApi.get).mockResolvedValue(null as never)
})

describe('StatusBar reliability study', () => {
  it('says the header pill\'s words while the study runs', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running' } as never)
    renderBar()
    expect((await screen.findByTestId('study-run')).textContent).toBe(STUDY_RUNNING_WORD)
    expect(STUDY_RUNNING_WORD).toBe('Running study…')
    expect(bar()).not.toMatch(/Idle/)
    // The bar's running colour and pulse, as for a solve.
    const word = screen.getByTestId('study-run').parentElement!
    expect(word.className).toContain(STATUS_COLORS_RUNNING)
    expect(word.querySelector('span')!.className).toContain('animate-pulse')
  })

  const running = () => vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running' } as never)
  const settled = async () => {
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalled())
    await waitFor(() => expect(solveQueueApi.list).toHaveBeenCalled())
    await act(async () => { await new Promise(r => setTimeout(r, 30)) })
  }

  it('keeps the solver\'s own words while a solve runs', async () => {
    running()
    useSimulationStore.setState({ status: 'running', runStartedAt: Date.now() })
    renderBar()
    await settled()
    expect(screen.queryByTestId('study-run')).toBeNull()
    expect(screen.getByTestId('solve-stage')).toBeTruthy()
  })

  it('keeps the bundle\'s words while a bundle runs beside a study', async () => {
    running()
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(
      { bundle: { bundle_id: 'b', status: 'ready', run: { run_id: 'r', status: 'running' } }, forks: [], comparison: null } as never)
    renderBar()
    await screen.findByTestId('bundle-run')
    await settled()
    expect(screen.queryByTestId('study-run')).toBeNull()
  })

  it('does not call a queued-job run a study', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done' } as never)
    vi.mocked(solveQueueApi.list).mockResolvedValue(
      { jobs: [{ id: 'j', project_id: 'Alpha', kind: 'campus', status: 'running', started_at: 1 }] } as never)
    renderBar()
    await settled()
    expect(screen.queryByTestId('study-run')).toBeNull()
  })

  it('reads Idle once the study has finished', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done' } as never)
    renderBar()
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalled())
    expect(screen.queryByTestId('study-run')).toBeNull()
    expect(bar()).toMatch(/Idle/)
  })
})
