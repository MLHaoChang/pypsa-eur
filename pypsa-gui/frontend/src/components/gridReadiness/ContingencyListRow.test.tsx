import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ContingencyListRow, { ContingencyListSummary, reportLine, storedLine } from './ContingencyListRow'
import { campusApi } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'
import { LIVE_STUDY_EDIT } from '../../hooks/useLiveStudyRunning'

const stored = { has_list: true as const, filename: 'tso.con', format: 'con' as const, uploaded_at: '2026-12-04T10:00:00+00:00',
  report: { matched: 3, excluded: [], unmatched: [
    { contingency_id: 'C4', line: 12, element: 'BRANCH 9 10', reason: 'no_such_branch', reason_text: 'the campus has no such branch' }] } }

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ContingencyListRow /></QueryClientProvider>)
}

describe('lines', () => {
  it('names the file and date, and counts what was left out', () => {
    expect(storedLine(stored)).toBe('tso.con · uploaded 2026-12-04')
    expect(reportLine(stored.report)).toBe('3 cases matched · 1 element left out')
    expect(reportLine({ matched: 1, excluded: [], unmatched: [] })).toBe('1 case matched · every element matched')
  })
})

describe('ContingencyListRow', () => {
  beforeEach(() => {
    useUIStore.setState({ currentProject: 'p', readOnly: false })
    vi.restoreAllMocks()
    vi.spyOn(campusApi, 'state').mockResolvedValue({ results: {}, stale: false } as never)
  })
  it('shows the unmatched element with its line and reason', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue(stored)
    wrap()
    expect((await screen.findByTestId('contingency-unmatched')).textContent)
      .toBe('Line 12 “BRANCH 9 10”: the campus has no such branch')
  })
  it('shows the planning row\'s sentence when the server says the list changed, also after a reload', async () => {
    const note = 'Out of date: the TSO contingency list changed after the campus run. Run the campus study again to see the result.'
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ ...stored, out_of_date_note: note })
    wrap()
    expect((await screen.findByTestId('contingency-out-of-date')).textContent).toBe(note)
  })
  it('says nothing about out of date when the server does not', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue(stored)
    wrap()
    await screen.findByTestId('contingency-stored')
    expect(screen.queryByTestId('contingency-out-of-date')).toBeNull()
  })
  it('folds the unmatched lines after five', async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ contingency_id: `C${i}`, line: i + 1, element: `B${i}`, reason: 'r', reason_text: 'why' }))
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ ...stored, report: { ...stored.report, unmatched: many } })
    wrap()
    const list = await screen.findByTestId('contingency-unmatched')
    expect(list.children.length).toBe(5)
    fireEvent.click(screen.getByText('▸ (2 more) Show all'))
    expect(list.children.length).toBe(7)
  })
  it('names the chosen file and says it is uploading', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    vi.spyOn(campusApi, 'putContingencyList').mockReturnValue(new Promise(() => {}))
    wrap()
    fireEvent.change(await screen.findByTestId('contingency-file'), { target: { files: [new File(['x'], 'tso.con')] } })
    expect(screen.getByTestId('contingency-file-name').textContent).toBe('tso.con chosen')
    fireEvent.click(screen.getByText('Upload the list'))
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Uploading and matching…'))
  })
  it('offers Try again when the stored list cannot be read', async () => {
    const get = vi.spyOn(campusApi, 'contingencyList').mockRejectedValue(new Error('boom'))
    wrap()
    expect((await screen.findByTestId('contingency-error')).textContent).toContain('could not be read. Try again in a moment.')
    fireEvent.click(screen.getByText('Try again'))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(1))
  })
  it('shows a refusal message', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    vi.spyOn(campusApi, 'putContingencyList').mockRejectedValue(
      { response: { data: { detail: { error_kind: 'campus_contingency_list_invalid', message: 'File: upload the list as a PSS/E .con file or a .csv file.', field: 'file' } } } })
    wrap()
    fireEvent.change(await screen.findByTestId('contingency-file'), { target: { files: [new File(['x'], 'a.txt')] } })
    fireEvent.click(screen.getByText('Upload the list'))
    expect((await screen.findByRole('alert')).textContent).toContain('upload the list as a PSS/E')
  })
  it('offers remove for an unreadable stored list', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockRejectedValue(
      { response: { status: 409, data: { detail: { error_kind: 'campus_contingency_list_unreadable', message: 'The stored list is damaged.', field: 'file' } } } })
    wrap()
    expect((await screen.findByTestId('contingency-unreadable')).textContent).toBe('The stored list is damaged.')
    expect(screen.getByText('Remove')).toBeTruthy()
  })
})

describe('ContingencyListSummary (Guided Site card)', () => {
  const note = 'Out of date: the TSO contingency list changed after the campus run. Run the campus study again to see the result.'
  function wrapSummary(onEdit = vi.fn(), liveStudy = false) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ContingencyListSummary onEdit={onEdit} liveStudy={liveStudy} /></QueryClientProvider>)
    return onEdit
  }
  beforeEach(() => {
    useUIStore.setState({ currentProject: 'p', readOnly: false })
    vi.restoreAllMocks()
  })
  it('shows the stored line, the report and the out-of-date sentence, and Edit opens the drawer', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ ...stored, out_of_date_note: note })
    const onEdit = wrapSummary()
    const row = await screen.findByTestId('hub-site-contingency-list')
    expect(row.textContent).toContain('tso.con · uploaded 2026-12-04 · 3 cases matched · 1 element left out')
    expect(row.textContent).toContain(note)
    fireEvent.click(screen.getByTestId('hub-site-contingency-list-edit'))
    expect(onEdit).toHaveBeenCalled()
  })
  it('says none when nothing is stored, and hides Edit when read-only', async () => {
    useUIStore.setState({ readOnly: true })
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    wrapSummary()
    expect((await screen.findByTestId('hub-site-contingency-list')).textContent).toBe('TSO contingency list: none')
    expect(screen.queryByTestId('hub-site-contingency-list-edit')).toBeNull()
  })
  it('while a live study runs, disables Edit and says why in a visible line', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    wrapSummary(vi.fn(), true)
    await screen.findByTestId('hub-site-contingency-list')
    expect((screen.getByTestId('hub-site-contingency-list-edit') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('hub-site-contingency-list-paused').textContent).toBe(LIVE_STUDY_EDIT)
  })
})
