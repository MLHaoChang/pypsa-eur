// The Guided stepper's "Control ›" against the real chapters section (DC COH 17c): it requests,
// the Control block scrolls once it is mounted, and with Control out of scope there is no link.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { financeApi } from '../../api/finance'
import { campusApi, type IslandReport } from '../../api/campusElectrical'
import { getFlowScope } from '../../api/flow'
import { simulationApi } from '../../api/simulation'
import { studyStagesApi } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from './hubDesignStore'
import { ChaptersSection } from './ChaptersSection'
import StudyChainStepper from '../../components/studyChain/StudyChainStepper'

vi.mock('../../api/finance', async (o) => {
  const a = await o<typeof import('../../api/finance')>()
  return { ...a, financeApi: { ...a.financeApi, getInvestmentCase: vi.fn(), getReport: vi.fn() } }
})
vi.mock('../../api/flow', async (o) => ({ ...(await o<typeof import('../../api/flow')>()), getFlowScope: vi.fn() }))
vi.mock('../../api/campusElectrical', async (o) => {
  const a = await o<typeof import('../../api/campusElectrical')>()
  return { ...a, campusApi: { ...a.campusApi, state: vi.fn(), gfmSettings: vi.fn(), islandReport: vi.fn(), controlStrategy: vi.fn() } }
})
vi.mock('../../api/simulation', async (o) => {
  const a = await o<typeof import('../../api/simulation')>()
  return { ...a, simulationApi: { ...a.simulationApi, getStatus: vi.fn() } }
})

const table = (id: string, columns: string[], rows: unknown[][]) =>
  ({ id, group: 'study' as const, title: id, model: 'hub LP', caveat: '', columns, rows, assumed_rows: [] })
const REPORT: IslandReport = { caveat: '', missing: [], tables: [
  table('costs', ['scenario', 'status', 'objective', 'cost of island capability'],
    [['baseline (no island rows)', 'ok', 3473806, 0], ['island', 'ok', 3657931, 184125]]),
  table('binding', ['scenario', 'row', 'hours binding', 'sum of duals'], [['island', 'reserve', 3, 12.5]]),
] }
const STAGES = {
  started: true, readable: true,
  stages: [{ stage: 'dynamics', label: 'Dynamics', status: 'done', stale_because: [], problem: null }],
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}>
    <StudyChainStepper />
    <ChaptersSection reliability={{ hasResults: true, running: false, lole: 1, target: 3, verdict: 'pass' }} />
  </QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided', activeSlidePanel: 'hubDesign', controlChapterRequest: false })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' })
  vi.mocked(financeApi.getInvestmentCase).mockResolvedValue({ status: 'done' } as never)
  vi.mocked(financeApi.getReport).mockResolvedValue({ npv_at_wacc: null, sections: {} } as never)
  vi.mocked(getFlowScope).mockRejectedValue(new Error('no scope'))
  vi.mocked(campusApi.state).mockResolvedValue({ stale: false } as never)
  vi.mocked(campusApi.islandReport).mockResolvedValue(REPORT)
  vi.mocked(campusApi.controlStrategy).mockResolvedValue({ state: 'not_run' } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue(
    { running: false, status: 'idle', condition: 'ok', objective: null, solve_time: null, dispatch: 'none' })
  vi.spyOn(studyStagesApi, 'get').mockResolvedValue(STAGES as never)
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

describe('Guided "Control ›" with the real chapters section', () => {
  it('lands on the block that holds Control', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    mount()
    const block = await screen.findByTestId('hub-chapter-control')
    fireEvent.click(await screen.findByTestId('stage-dynamics-link'))
    await waitFor(() => expect(scroll).toHaveBeenCalled())
    expect(scroll.mock.instances[0]).toBe(block)
    expect(useUIStore.getState().controlChapterRequest).toBe(false)
  })

  it('waits for the block to mount, then scrolls', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    let release: (r: IslandReport) => void = () => {}
    vi.mocked(campusApi.islandReport).mockReturnValue(new Promise(r => { release = r }))
    mount()
    // The link waits for the same report the chapter renders: neither link nor chapter yet.
    await screen.findByTestId('stage-dynamics')
    expect(screen.queryByTestId('stage-dynamics-link')).toBeNull()
    expect(screen.queryByTestId('hub-chapter-control')).toBeNull()
    release(REPORT)
    fireEvent.click(await screen.findByTestId('stage-dynamics-link'))
    await screen.findByTestId('hub-chapter-control')
    await waitFor(() => expect(scroll).toHaveBeenCalled())
  })

  it('shows no link when Control is out of scope', async () => {
    vi.mocked(getFlowScope).mockResolvedValue({ cards: [], preset_id: 'x', preset_label: 'x', scope: { version: 1, source: 'project', preset_id: 'x', groups: ['grid'], options: { grid: ['grid_code'] } } } as never)
    mount()
    await screen.findByTestId('stage-dynamics')
    await waitFor(() => expect(screen.queryByTestId('stage-dynamics-link')).toBeNull())
  })
})
