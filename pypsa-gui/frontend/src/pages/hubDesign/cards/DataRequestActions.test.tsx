import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AssumptionsTable, WhatWeAssumed } from './AssumptionsBehindResult'
import { studyChainApi, type AssumptionRow } from '../../../api/studyChain'
import { useUIStore } from '../../../store/uiStore'
import * as shared from '../../results/shared'

const row = (o: Partial<AssumptionRow>): AssumptionRow => ({ key: 'k', stage: 'inputs', label: 'Unit size',
  shown: '10 MW', provenance: 'assumed', moves_result: true, moves_source: 'static', stale: false, unreadable: false,
  conflicts_with: [], source: null, fix: null, ...o })

function mount(ui: React.ReactElement, rows: AssumptionRow[]) {
  useUIStore.setState({ currentProject: 'p' } as never)
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(rows)
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('Data request: Guided and Expert', () => {
  it('downloads the request list', async () => {
    const dl = vi.spyOn(studyChainApi, 'downloadDataRequest').mockResolvedValue(new Blob(['x']))
    const save = vi.spyOn(shared, 'downloadBlob').mockImplementation(() => {})
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.click(await screen.findByTestId('what-we-assumed-request-download'))
    await waitFor(() => expect(save).toHaveBeenCalledWith('data-request.xlsx', expect.any(Blob)))
    expect(dl).toHaveBeenCalledWith('p')
  })
  it('lists a refused cell with its reason after an upload', async () => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockResolvedValue({ applied: 1,
      problems: [{ sheet: 'Generation', cell: 'Generation!G5', key: 'k', problem: '-4 is outside the allowed range 0.0 to 100000.0' }] })
    mount(<AssumptionsTable />, [row({})])
    const input = await screen.findByTestId('assumptions-table-request-file')
    fireEvent.change(input, { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect((await screen.findByTestId('assumptions-table-request-log')).textContent).toContain('1 answer read; 1 not used')
    expect(screen.getByTestId('assumptions-table-request-problem').textContent).toContain('Generation!G5')
  })
  it('says an unreadable file is not a request workbook', async () => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockRejectedValue(new Error('422'))
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect((await screen.findByTestId('what-we-assumed-request-error')).textContent).toContain('could not be read')
  })
  it('shows a supplied row with its provenance and status, and counts only assumed rows', async () => {
    mount(<WhatWeAssumed />, [row({}), row({ key: 's', label: 'Efficiency', provenance: 'client-supplied', status: 'confirmed' })])
    expect((await screen.findByTestId('what-we-assumed-prov')).textContent).toBe('Client-supplied, confirmed')
    expect(screen.getByText('What we assumed (1)')).toBeTruthy()
  })
  it('shows the provenance and status in the Expert table', async () => {
    mount(<AssumptionsTable />, [row({ provenance: 'datasheet', status: 'provisional' })])
    expect(await screen.findByText('Datasheet, provisional')).toBeTruthy()
  })
})
