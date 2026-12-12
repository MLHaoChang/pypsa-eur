// Reports 09 (owner Q2 (a)): when the results workbook is refused because the inputs changed since the
// solve, the Exports tab says so in place and offers the stored run, which exports with stored=true.
// A refusal the stored export cannot lift (no `stored_export`) keeps the toast and offers nothing.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { useUIStore } from '../../store/uiStore'
import { WorkbookStaleError, ioApi } from '../../api/io'
import ExportsTab from './ExportsTab'

vi.mock('../../api/io', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/io')>()
  return { ...actual, ioApi: { resultsWorkbookViews: vi.fn(), exportResultsWorkbook: vi.fn() } }
})
vi.mock('../../api/network', () => ({ networkApi: { undoInfo: vi.fn().mockResolvedValue({ unsaved: false }) } }))
vi.mock('../../api/workbook', () => ({ workbookApi: { project: vi.fn(), template: vi.fn() } }))
vi.mock('../../api/projects', () => ({ projectsApi: { downloadBundle: vi.fn() } }))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))

const STALE = 'Out of date: the inputs changed after the last run. Run again to export current figures, or export the last run as it is.'
const VIEW = { view_id: 'capex', label: 'Capacity expansion', card: 'capacity', card_label: 'Capacity expansion',
  selected: true, available: true, reason: null }

async function openWorkbook() {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'p', projectName: 'p', ioModalFormat: 'workbook' })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ExportsTab /></QueryClientProvider>)
  const tab = await screen.findByTestId('handoff-exports')
  await within(tab).findByTestId('workbook-picker')
  return tab
}
const download = (tab: HTMLElement) => within(tab).getByRole('button', { name: /Download File/ })

beforeEach(() => {
  vi.mocked(ioApi.resultsWorkbookViews).mockResolvedValue({ views: [VIEW], run: null, blocked: null })
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:x')
  globalThis.URL.revokeObjectURL = vi.fn()
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Exports › run time', () => {
  it('dates the results workbook by its run, and no other format', async () => {
    vi.mocked(ioApi.resultsWorkbookViews).mockResolvedValue({ views: [VIEW],
      run: { run_id: 'abcdef123456', started_at: '2026-10-31T14:05:00' }, blocked: null } as never)
    const tab = await openWorkbook()
    expect((await within(tab).findByTestId('exports-run-time')).textContent).toBe('This workbook holds the results of the run from 31 Oct, 14:05.')
    fireEvent.click(within(tab).getByRole('radio', { name: /NetCDF/ }))
    expect(within(tab).queryByTestId('exports-run-time')).toBeNull()
  })
})

describe('Exports › results workbook refused as out of date', () => {
  it('says why in place and exports the stored run on request', async () => {
    vi.mocked(ioApi.exportResultsWorkbook)
      .mockRejectedValueOnce(new WorkbookStaleError(STALE))
      .mockResolvedValueOnce(new Blob(['x']))
    const tab = await openWorkbook()
    fireEvent.click(download(tab))

    const notice = await within(tab).findByTestId('workbook-stale')
    expect(within(notice).getByRole('status').textContent).toBe(STALE)
    expect(toast.error).not.toHaveBeenCalled()
    expect(ioApi.exportResultsWorkbook).toHaveBeenLastCalledWith([], false, false)

    fireEvent.click(within(notice).getByRole('button', { name: 'Export the last run' }))
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    expect(ioApi.exportResultsWorkbook).toHaveBeenLastCalledWith([], false, true)
    expect(within(tab).queryByTestId('workbook-stale')).toBeNull()
  })

  it('a refusal the stored run cannot lift keeps the toast and offers no button', async () => {
    vi.mocked(ioApi.exportResultsWorkbook).mockRejectedValueOnce(new Error('A solve is running; export once it finishes.'))
    const tab = await openWorkbook()
    fireEvent.click(download(tab))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('A solve is running; export once it finishes.'))
    expect(within(tab).queryByTestId('workbook-stale')).toBeNull()
  })

  it('a new tab choice clears the notice', async () => {
    vi.mocked(ioApi.exportResultsWorkbook).mockRejectedValueOnce(new WorkbookStaleError(STALE))
    const tab = await openWorkbook()
    fireEvent.click(download(tab))
    await within(tab).findByTestId('workbook-stale')
    fireEvent.click(within(tab).getByLabelText('All result tabs'))
    expect(within(tab).queryByTestId('workbook-stale')).toBeNull()
  })

  it('another format clears the notice, and coming back to the workbook does not bring it back', async () => {
    vi.mocked(ioApi.exportResultsWorkbook).mockRejectedValueOnce(new WorkbookStaleError(STALE))
    const tab = await openWorkbook()
    fireEvent.click(download(tab))
    await within(tab).findByTestId('workbook-stale')
    fireEvent.click(within(tab).getByDisplayValue('netcdf'))
    expect(within(tab).queryByTestId('workbook-stale')).toBeNull()
    fireEvent.click(within(tab).getByDisplayValue('workbook'))
    await within(tab).findByTestId('workbook-picker')
    expect(within(tab).queryByTestId('workbook-stale')).toBeNull()
    expect(within(tab).queryByRole('button', { name: 'Export the last run' })).toBeNull()
  })

  it('a new run clears the notice', async () => {
    vi.mocked(ioApi.exportResultsWorkbook).mockRejectedValueOnce(new WorkbookStaleError(STALE))
    useUIStore.setState({ uiMode: 'expert', currentProject: 'p', projectName: 'p', ioModalFormat: 'workbook' })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ExportsTab /></QueryClientProvider>)
    const tab = await screen.findByTestId('handoff-exports')
    await within(tab).findByTestId('workbook-picker')
    fireEvent.click(download(tab))
    await within(tab).findByTestId('workbook-stale')
    // A finished solve refetches the listing (useJobTerminalInvalidation): its run is a new one.
    vi.mocked(ioApi.resultsWorkbookViews).mockResolvedValue(
      { views: [VIEW], run: { run_id: 'run-2', started_at: null }, blocked: null })
    await client.invalidateQueries()
    await waitFor(() => expect(within(tab).queryByTestId('workbook-stale')).toBeNull())
  })
})

// RPT-09-SNAP-1: a kept run out of date after an edit exports from its own solve snapshot. The listing says
// so (`stored_export`), so the sentence stands as Download's reason, with the button under it at once.
describe('a kept run the listing offers to export as it was solved', () => {
  it('shows the sentence once, with the button, and exports with stored=true', async () => {
    vi.mocked(ioApi.resultsWorkbookViews).mockResolvedValue(
      { views: [{ ...VIEW, reason: null }], run: null, blocked: STALE, stored_export: true })
    vi.mocked(ioApi.exportResultsWorkbook).mockResolvedValue(new Blob(['x']))
    const tab = await openWorkbook()
    expect((await within(tab).findByTestId('workbook-block')).textContent).toBe(STALE)
    expect(within(tab).getAllByText(STALE)).toHaveLength(1)
    expect((download(tab) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(within(tab).getByTestId('workbook-export-stored'))
    await waitFor(() => expect(ioApi.exportResultsWorkbook).toHaveBeenCalledWith([], false, true))
    expect(toast.success).toHaveBeenCalled()
  })

  it('offers no button when the run has no solve snapshot to export', async () => {
    const RUN_AGAIN = 'Run again to export the workbook: the inputs changed since the last run.'
    vi.mocked(ioApi.resultsWorkbookViews).mockResolvedValue(
      { views: [{ ...VIEW, reason: null }], run: null, blocked: RUN_AGAIN })
    const tab = await openWorkbook()
    expect((await within(tab).findByTestId('workbook-block')).textContent).toBe(RUN_AGAIN)
    expect(within(tab).queryByTestId('workbook-export-stored')).toBeNull()
    expect((download(tab) as HTMLButtonElement).disabled).toBe(true)
  })
})
