import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ContingencyListRow, { reportLine, storedLine } from './ContingencyListRow'
import { campusApi } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'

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
      .toBe('Line 12: BRANCH 9 10: the campus has no such branch')
  })
  it('says out of date after an upload once a run exists', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    vi.spyOn(campusApi, 'state').mockResolvedValue({ results: {}, stale: true } as never)
    const put = vi.spyOn(campusApi, 'putContingencyList').mockResolvedValue(stored)
    wrap()
    const input = await screen.findByLabelText('List:')
    fireEvent.change(input, { target: { files: [new File(['x'], 'tso.con')] } })
    fireEvent.click(screen.getByText('Upload the list'))
    await waitFor(() => expect(put).toHaveBeenCalled())
    expect(await screen.findByTestId('contingency-out-of-date')).toBeTruthy()
  })
  it('shows a refusal message', async () => {
    vi.spyOn(campusApi, 'contingencyList').mockResolvedValue({ has_list: false })
    vi.spyOn(campusApi, 'putContingencyList').mockRejectedValue(
      { response: { data: { detail: { error_kind: 'campus_contingency_list_invalid', message: 'File: upload the list as a PSS/E .con file or a .csv file.', field: 'file' } } } })
    wrap()
    fireEvent.change(await screen.findByLabelText('List:'), { target: { files: [new File(['x'], 'a.txt')] } })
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
