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
import { ioApi, WorkbookStaleError } from '../../api/io'
import { campusApi } from '../../api/campusElectrical'
import { CampusPsseSection, CampusPowerFactorySection } from '../../pages/CampusElectricalPanel'
import ExportsTab from '../../pages/results/ExportsTab'

vi.mock('../../layout/flowNavigation', () => ({
  showResultsTab: vi.fn(), openStudyBasis: vi.fn(), openSectionInGuided: vi.fn(), openStageInputs: vi.fn(), openPowerQuality: vi.fn(),
  STAGE_INPUT_HOME: {}, COMMON_CAUSE_SECTION: 'common_cause',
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

  const listing = (over: object = {}) => ({ views: [{ view_id: 'v', available: true, selected: true, card: 'c' }], run: null, blocked: null, stored_export: false, ...over })

  it('offers the results workbook on Dispatch with Exports\' defaults and a label naming the format', async () => {
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing() as never)
    const spy = vi.spyOn(ioApi, 'exportResultsWorkbook').mockResolvedValue(new Blob(['x']))
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    mount({ dispatch: 'done' })
    const row = await screen.findByTestId('stage-dispatch-downloads')
    fireEvent.click(within(row).getByText('Download results workbook (.xlsx)'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith([], false, false))
  })

  it('marks an out-of-date Dispatch row once, when no sentence of the route shows', async () => {
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing() as never)
    mount({ dispatch: 'out_of_date' })
    const row = await screen.findByTestId('stage-dispatch-downloads')
    expect(within(row).getAllByText('Out of date')).toHaveLength(1)
  })

  it('shows no Dispatch row without a solve, and the route\'s sentence as visible text when blocked', async () => {
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing({ views: [{ view_id: 'v', available: false, selected: false, card: 'c' }] }) as never)
    mount({ dispatch: 'done' })
    await screen.findByTestId('study-chain-workspace')
    await new Promise(r => setTimeout(r, 50))
    expect(screen.queryByTestId('stage-dispatch-downloads')).toBeNull()
    cleanup(); vi.restoreAllMocks()
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing({ blocked: 'The inputs changed after this run.', stored_export: true }) as never)
    mount({ dispatch: 'out_of_date' })
    expect((await screen.findByTestId('results-workbook-reason')).textContent).toBe('The inputs changed after this run.')
    expect(screen.getByTestId('results-workbook-stored').textContent).toBe('Export the last run')
    // One out-of-date message per row: the route's sentence replaces the mark.
    expect(within(screen.getByTestId('stage-dispatch-downloads')).queryByText('Out of date')).toBeNull()
    expect(screen.getByText('Download results workbook (.xlsx)').closest('button')!.hasAttribute('disabled')).toBe(true)
  })

  it('keeps the route\'s stale sentence and the stored retry on a stale refusal', async () => {
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing() as never)
    const spy = vi.spyOn(ioApi, 'exportResultsWorkbook').mockRejectedValueOnce(new WorkbookStaleError('Out of date: x.')).mockResolvedValue(new Blob(['x']))
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    mount({ dispatch: 'done' })
    fireEvent.click(await screen.findByText('Download results workbook (.xlsx)'))
    expect((await screen.findByTestId('results-workbook-stale')).textContent).toContain('Out of date: x.')
    fireEvent.click(within(screen.getByTestId('results-workbook-stale')).getByText('Export the last run'))
    await waitFor(() => expect(spy).toHaveBeenLastCalledWith([], false, true))
  })

  it('is the same export function Exports uses', async () => {
    vi.spyOn(ioApi, 'resultsWorkbookViews').mockResolvedValue(listing() as never)
    const spy = vi.spyOn(ioApi, 'exportResultsWorkbook').mockResolvedValue(new Blob(['x']))
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    useUIStore.setState({ currentProject: 'p', projectName: 'My Project', ioModalFormat: 'workbook' } as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ExportsTab /></QueryClientProvider>)
    fireEvent.click(await screen.findByText('Download File'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith([], false, false))
  })

  const bundle = { name: 'h1', period: 3, hour: 7, assignment: [], not_written_items: [], pending_items: [], not_written: 0, pending_verification: 0, files: [{ name: 'a.raw', size: 10 }], size: 2048 }
  const psseListing = (over: object = {}) => ({ has_run: true, stale: false, run_at: null, bundles: [bundle], skipped: null, error: null,
    control_settings: { chosen: false, error: null, state: 'fresh', files: [] }, ...over })

  it('offers only the Dynamics files that exist (a partial state) and marks the stale ones', async () => {
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing({ stale: true }) as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: true, has_powerfactory: false, stale: false, bundles: [], error: null } as never)
    mount({ dynamics: 'done' })
    const row = await screen.findByTestId('stage-dynamics-downloads')
    expect(within(row).getByText('Download PSS/E case')).toBeTruthy()
    // The stage is current but this listing says stale: the group carries the one mark.
    expect(within(screen.getByTestId('stage-dynamics-psse')).getByText('Out of date')).toBeTruthy()
    expect(within(row).getAllByText('Out of date')).toHaveLength(1)
    expect(screen.queryByTestId('stage-dynamics-powerfactory')).toBeNull()
    expect(screen.queryByTestId('stage-dynamics-sheet')).toBeNull()
  })

  it('shows one row-level mark when the stage is out of date, not one per group', async () => {
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing({ stale: true, control_settings: { chosen: true, error: null, state: 'stale', files: [{ name: 'control_settings.csv', size: 1 }] } }) as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: true, has_powerfactory: true, stale: true, run_at: null, skipped: null,
      bundles: [bundle], error: null } as never)
    mount({ dynamics: 'out_of_date' })
    const row = await screen.findByTestId('stage-dynamics-downloads')
    await screen.findByTestId('stage-dynamics-sheet')
    expect(within(row).getAllByText('Out of date')).toHaveLength(1)
  })

  it('folds a long case list after five, as the Grid study sections do', async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ ...bundle, name: `h${i}`, hour: i }))
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing({ bundles: many }) as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: true, has_powerfactory: false, stale: false, bundles: [], error: null } as never)
    mount({ dynamics: 'done' })
    await screen.findByTestId('stage-dynamics-psse')
    expect(screen.getAllByText('Download PSS/E case')).toHaveLength(5)
    fireEvent.click(screen.getByText('(2 more) Show all'))
    expect(screen.getAllByText('Download PSS/E case')).toHaveLength(7)
  })

  it('has no Dynamics row when nothing was written', async () => {
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing({ has_run: false, bundles: [] }) as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: false, has_powerfactory: false, stale: false, bundles: [], error: null } as never)
    mount({ dynamics: 'done' })
    await screen.findByTestId('study-chain-workspace')
    await new Promise(r => setTimeout(r, 50))
    expect(screen.queryByTestId('stage-dynamics-downloads')).toBeNull()
  })

  it('downloads a case, and says so on a failure, through the same button as the Grid study sections', async () => {
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing() as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: true, has_powerfactory: true, stale: false, run_at: null, skipped: null,
      bundles: [{ ...bundle, not_written: 0, pending_verification: 0, not_written_items: [] }], error: null } as never)
    const zip = vi.spyOn(campusApi, 'psseZip').mockRejectedValue(new Error('x'))
    mount({ dynamics: 'done' })
    expect(await screen.findByText('Download PowerFactory case')).toBeTruthy()
    fireEvent.click(within(screen.getByTestId('stage-dynamics-psse')).getByText('Download PSS/E case'))
    expect((await screen.findByTestId('stage-dynamics-failure')).textContent).toBe('The PSS/E case could not be downloaded. Try again.')
    expect(zip).toHaveBeenCalledWith('p', 'h1')
  })

  it('renders the same shared case buttons in the Grid study sections', async () => {
    vi.spyOn(campusApi, 'psse').mockResolvedValue(psseListing() as never)
    vi.spyOn(campusApi, 'powerfactory').mockResolvedValue({ has_run: true, has_powerfactory: true, stale: false, run_at: null, skipped: null,
      bundles: [{ ...bundle, not_written: 0, pending_verification: 0, not_written_items: [] }], error: null } as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><CampusPsseSection name="p" /><CampusPowerFactorySection name="p" /></QueryClientProvider>)
    expect(await screen.findByLabelText('Download PSS/E case, period 3, hour 7')).toBeTruthy()
    expect(await screen.findByLabelText('Download PowerFactory case, period 3, hour 7')).toBeTruthy()
    expect(screen.getAllByText('Period 3 · hour 7').length).toBe(2) // both homes word it the same, as the card does
  })
})
