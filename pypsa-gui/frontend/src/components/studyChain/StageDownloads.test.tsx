import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import StudyChainWorkspace from './StudyChainWorkspace'
import { DataRequestActions } from '../../pages/hubDesign/cards/AssumptionsBehindResult'
import FmecaSection from '../../pages/results/FmecaSection'
import { studyChainApi, studyStagesApi, type AssumptionRow, type StageRow, type StageStatus } from '../../api/studyChain'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import * as flowApi from '../../api/flow'

vi.mock('../../layout/flowNavigation', () => ({
  showResultsTab: vi.fn(), openStudyBasis: vi.fn(), openSectionInGuided: vi.fn(), openStageInputs: vi.fn(), openPowerQuality: vi.fn(),
  STAGE_INPUT_HOME: {},
}))
vi.mock('../../pages/hubDesign/DownloadReport', () => ({
  default: () => <button type="button" data-testid="hub-download-report-button">Download report (.docx)</button>,
}))

const ORDER = ['inputs', 'load', 'time_base', 'ram', 'planning', 'dispatch', 'dynamics', 'report']
const assumed = { key: 'k', stage: 'inputs', provenance: 'assumed' } as unknown as AssumptionRow
function mount(status: Partial<Record<string, StageStatus>>, assumptions: AssumptionRow[] = [assumed], fmecaRows = [{ spof: true }]) {
  useUIStore.setState({ currentProject: 'p', uiMode: 'expert' } as never)
  const stages = ORDER.map(stage => ({ stage, label: stage, status: status[stage] ?? 'not_run', stale_because: [], problem: null })) as StageRow[]
  vi.spyOn(studyStagesApi, 'get').mockResolvedValue({ started: true, readable: true, stages })
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(assumptions)
  vi.spyOn(resultsApi, 'getFmeca').mockResolvedValue({ rows: fmecaRows } as never)
  vi.spyOn(flowApi, 'getProjectFlow').mockResolvedValue({ sections: [] } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><StudyChainWorkspace /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('Stage downloads (Expert study chain)', () => {
  it('shows a Downloads row only where something exists, in the shared words', async () => {
    mount({ inputs: 'done', ram: 'done', report: 'done' })
    const inputs = await screen.findByTestId('stage-inputs-downloads')
    expect(within(inputs).getByText('Download request list')).toBeTruthy()
    expect((await screen.findByTestId('stage-ram-downloads')).textContent).toContain('Download FMECA (.xlsx)')
    expect(screen.getByTestId('stage-report-downloads').textContent).toContain('Download report (.docx)')
    for (const s of ['load', 'time_base', 'planning', 'dispatch', 'dynamics']) {
      expect(screen.queryByTestId(`stage-${s}-downloads`)).toBeNull()
    }
    expect(screen.queryByTestId('stage-inputs-downloads-out-of-date')).toBeNull()
  })

  it('has no row when there is nothing to download, and none for a stage that has not run', async () => {
    mount({ inputs: 'done' }, [], [])
    await screen.findByTestId('study-chain-workspace')
    expect(screen.queryByTestId('stage-inputs-downloads')).toBeNull()
    expect(screen.queryByTestId('stage-ram-downloads')).toBeNull()
    expect(screen.queryByTestId('stage-report-downloads')).toBeNull()
  })

  it('says "Out of date" in words beside the button and keeps the download available', async () => {
    mount({ inputs: 'out_of_date', ram: 'out_of_date', report: 'out_of_date' })
    // The request list is built from the current assumptions when clicked, so it carries no mark.
    expect(within(await screen.findByTestId('stage-inputs-downloads')).queryByText('Out of date')).toBeNull()
    for (const s of ['ram', 'report']) {
      const row = await screen.findByTestId(`stage-${s}-downloads`)
      expect(within(row).getByText('Out of date')).toBeTruthy()
      expect(within(row).getAllByRole('button')[0].hasAttribute('disabled')).toBe(false)
    }
  })

  it('downloads the request list through the same call as its Guided home', async () => {
    mount({ inputs: 'done' })
    const spy = vi.spyOn(studyChainApi, 'downloadDataRequest').mockRejectedValue(new Error('x'))
    fireEvent.click(await screen.findByTestId('stage-inputs-request-download'))
    expect((await screen.findByRole('alert')).textContent).toBe('The request list could not be made. Try again in a moment.')
    expect(spy).toHaveBeenCalledWith('p')
  })

  it('renders the same shared button in the other homes', async () => {
    useUIStore.setState({ currentProject: 'p', uiMode: 'expert' } as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    vi.spyOn(resultsApi, 'getFmeca').mockResolvedValue({ rows: [{ spof: true }] } as never)
    render(<QueryClientProvider client={qc}><DataRequestActions testId="r" openCount={2} /><FmecaSection /></QueryClientProvider>)
    expect(screen.getByTestId('r-download').textContent).toBe('Download request list')
    await waitFor(() => expect(screen.getByText('Download FMECA (.xlsx)')).toBeTruthy())
  })
})
