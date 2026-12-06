import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AssumptionsTable, PROVENANCE_WORDS, STATUS_WORDS, WhatWeAssumed, problemLine } from './AssumptionsBehindResult'
import { studyChainApi, type AssumptionProvenance, type AssumptionRow, type AssumptionStatus } from '../../../api/studyChain'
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
    expect((await screen.findByTestId('assumptions-table-request-log')).textContent).toContain('1 answer read · 1 not used')
    expect(screen.getByTestId('assumptions-table-request-problem').textContent).toContain('Generation!G5: -4 is outside the allowed range')
  })
  it('says an unreadable file is not a request workbook', async () => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockRejectedValue({ response: { status: 422, data: { detail: {} } } })
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect((await screen.findByTestId('what-we-assumed-request-error')).textContent).toContain('could not be read')
  })
  it.each([[{ response: { status: 500 } }], [new Error('Network Error')]])('does not blame the file for a server or network fault', async (err) => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockRejectedValue(err)
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    const t = (await screen.findByTestId('what-we-assumed-request-error')).textContent
    expect(t).toContain('did not go through')
    expect(t).not.toContain('could not be read')
  })
  it('shows a supplied row with its provenance and status, and counts only assumed rows', async () => {
    mount(<WhatWeAssumed />, [row({}), row({ key: 's', label: 'Efficiency', provenance: 'client-supplied', status: 'confirmed' })])
    expect((await screen.findByTestId('what-we-assumed-prov')).textContent).toBe('Client-supplied · Confirmed')
    expect(screen.getByText('What we assumed (1)')).toBeTruthy()
  })
  it('shows the provenance and status in the Expert table', async () => {
    mount(<AssumptionsTable />, [row({ provenance: 'datasheet', status: 'provisional' })])
    expect(await screen.findByText('Datasheet · Provisional')).toBeTruthy()
  })
})

describe('Data request: states and words', () => {
  it('shows a dash, not another state, for an unknown key', async () => {
    mount(<WhatWeAssumed />, [row({}), row({ key: 'x', provenance: 'weird' as never, status: 'odd' as never })])
    expect((await screen.findByTestId('what-we-assumed-prov')).textContent).toBe('— · —')
  })
  it.each([[413, 'too large'], [409, 'busy or being edited'], [422, 'could not be read']])('says %s in its own words', async (code, text) => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockRejectedValue({ response: { status: code, data: { detail: {} } } })
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect((await screen.findByTestId('what-we-assumed-request-error')).textContent).toContain(text)
  })
  it('says a project with no template has nothing to answer', async () => {
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockRejectedValue({ response: { status: 409, data: { detail: { error_kind: 'data_request_no_template' } } } })
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect((await screen.findByTestId('what-we-assumed-request-error')).textContent).toContain('no template')
  })
  it('says what is allowed, once, and capitalises the reason', () => {
    expect(problemLine({ sheet: 'Load', cell: 'Load!G5', key: 'k', problem: 'a number is needed', allowed: [0, 100] }))
      .toBe('Load!G5: A number is needed, from 0 to 100.')
    expect(problemLine({ sheet: 'Load', cell: 'Load!G5', key: 'k', problem: 'a number is needed', allowed: [0, null] }))
      .toBe('Load!G5: A number is needed, at least 0.')
    expect(problemLine({ sheet: 'Load', cell: 'Load!G5', key: 'k', problem: 'a number is needed', allowed: [null, 9] }))
      .toBe('Load!G5: A number is needed, at most 9.')
    expect(problemLine({ sheet: 'L', cell: 'L!G5', key: 'k', problem: '-4 is outside the allowed range 0 to 9', allowed: [0, 9] }))
      .toBe('L!G5: -4 is outside the allowed range 0 to 9.')
    expect(problemLine({ sheet: 'L', cell: 'L!G5', key: 'k', problem: 'provenance must be one of a, b' }))
      .toBe('L!G5: Provenance must be one of a, b.')
  })
  it('folds the refused cells after five', async () => {
    const problems = Array.from({ length: 7 }, (_, i) => ({ sheet: 'G', cell: `G!G${i}`, key: `k${i}`, problem: 'x' }))
    vi.spyOn(studyChainApi, 'uploadDataRequest').mockResolvedValue({ applied: 0, problems })
    mount(<WhatWeAssumed />, [row({})])
    fireEvent.change(await screen.findByTestId('what-we-assumed-request-file'), { target: { files: [new File(['x'], 'a.xlsx')] } })
    expect(await screen.findAllByTestId('what-we-assumed-request-problem')).toHaveLength(5)
    fireEvent.click(screen.getByTestId('what-we-assumed-request-problems-toggle'))
    expect(screen.getAllByTestId('what-we-assumed-request-problem')).toHaveLength(7)
  })
  it('announces the read-back in a status region', async () => {
    mount(<WhatWeAssumed />, [row({})])
    expect((await screen.findByTestId('what-we-assumed-request-log')).getAttribute('role')).toBe('status')
  })
  it('disables Upload on a read-only project and says why', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' } as never)
    mount(<WhatWeAssumed />, [row({})])
    expect((await screen.findByTestId('what-we-assumed-request-upload') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('what-we-assumed-request-lock').textContent).toBeTruthy()
    useUIStore.setState({ readOnly: false, readOnlyReason: 'writable' } as never)
  })
  it('disables Download with a reason when nothing is open', async () => {
    mount(<WhatWeAssumed />, [row({ provenance: 'client-supplied', status: 'confirmed' })])
    expect((await screen.findByTestId('what-we-assumed-request-download') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('what-we-assumed-request-none').textContent).toBe('Nothing is open to ask for.')
  })
  it('has words for every provenance and status, so no key prints', () => {
    // A Record over the type: a new AssumptionProvenance value fails the build until it is listed here.
    const all: Record<AssumptionProvenance, true> = { library: true, user: true, imported: true, measured: true,
      assumed: true, 'client-supplied': true, datasheet: true }
    for (const p of Object.keys(all)) expect(PROVENANCE_WORDS[p]).toBeTruthy()
    const statuses: Record<AssumptionStatus, true> = { confirmed: true, provisional: true }
    for (const s of Object.keys(statuses)) expect(STATUS_WORDS[s as AssumptionStatus]).toBeTruthy()
  })
})
