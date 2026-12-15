// DC chain 18 (UX 50 conditions, slice 2 A): the read-only RBD table.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RbdSection, { noteWords, RBD_HEADERS, sourceWords, type RbdPayload } from './RbdSection'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getRbd: vi.fn() } }
})

const r = (o: Partial<RbdPayload['rows'][number]>) => ({
  path: 'p', depth: 0, name: 'System', kind: 'series', rule: 'all up', capacity_mw: null,
  availability: 0.9991, unavailability: 0.0009, downtime_h_per_year: 7.9, mttr_hours: null,
  source: '', note: '', ...o,
})
const payload = (nc = 2): RbdPayload => ({
  rows: [r({}), r({ path: 'p/g', depth: 1, name: 'grid_import', kind: 'component',
    source: 'library (assumed): x', note: 'λ 0.0014 /yr, repair 72 h' })],
  critical_bus: 'b', critical_peak_mw: 10, system_availability: 0.999,
  not_credited: Array.from({ length: nc }, (_, i) => ({ name: `unit_${i}`, capacity_mw: 1, note: 'no outage data' })),
})

function renderIt() {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <RbdSection /></QueryClientProvider>)
}
beforeEach(() => { vi.mocked(resultsApi.getRbd).mockReset() })
afterEach(cleanup)

describe('RbdSection', () => {
  it('is collapsed with a counted summary, then opens to the table', async () => {
    vi.mocked(resultsApi.getRbd).mockResolvedValue(payload() as never)
    renderIt()
    const head = await screen.findByRole('button', { name: 'Reliability block diagram · 2 blocks · 2 not credited' })
    expect(screen.queryByTestId('rbd-table')).toBeNull()
    fireEvent.click(head)
    const heads = within(screen.getByTestId('rbd-table')).getAllByRole('columnheader').map(h => h.textContent)
    expect(heads).toEqual([...RBD_HEADERS])
    expect(heads).toContain('Downtime (h per year)')
    expect(screen.getByText('grid import')).toBeTruthy()
    expect(screen.getByText('Assumed')).toBeTruthy()
    expect(screen.getByText('Failure rate 0.0014 per year, repair 72 h.')).toBeTruthy()
    expect(screen.getByTestId('rbd-follows').textContent).toBe('Blocks follow the network. Change them in Assets >')
  })
  it('folds the not-credited list after five', async () => {
    vi.mocked(resultsApi.getRbd).mockResolvedValue(payload(7) as never)
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    const box = screen.getByTestId('rbd-not-credited')
    expect(within(box).getAllByRole('listitem')).toHaveLength(5)
    fireEvent.click(within(box).getByRole('button', { name: '(2 more) Show all' }))
    expect(within(box).getAllByRole('listitem')).toHaveLength(7)
  })
  it('names the precondition when the network has no single critical bus', async () => {
    vi.mocked(resultsApi.getRbd).mockRejectedValue(new AxiosError('x', '422', undefined, undefined,
      { status: 422, data: {}, statusText: '', headers: {}, config: { headers: new AxiosHeaders() } }))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    expect(await screen.findByText(/exactly one bus marked as the critical load/)).toBeTruthy()
  })
  it('words: only a library or assumed source shows the chip; fixed notes are plain', () => {
    expect(sourceWords('asset')).toBe('')
    expect(sourceWords('library (assumed): y')).toBe('Assumed')
    expect(noteWords('balance-of-plant and protection values are assumed (library defaults, issue 14)'))
      .toBe('Balance-of-plant and protection values are assumed library defaults.')
  })
})
