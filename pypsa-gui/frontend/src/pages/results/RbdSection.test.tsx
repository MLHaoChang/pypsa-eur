// DC chain 18 (UX 50 conditions, slice 2 A): the read-only RBD table.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RbdSection, { noteWords, ruleWords, RBD_HEADERS, sourceWords } from './RbdSection'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getFmeca: vi.fn() } }
})

const r = (o: Record<string, unknown>) => ({
  path: 'p', depth: 0, name: 'System', kind: 'series', rule: 'all up', capacity_mw: null,
  availability: 0.9991, unavailability: 0.0009, downtime_h_per_year: 7.9, mttr_hours: null,
  source: '', note: '', ...o,
})
const payload = (nc = 2) => ({
  rbd_rows: 
[r({}), r({ path: 'p/g', depth: 1, name: 'grid_import', kind: 'component',
    source: 'library (assumed): x', note: 'λ 0.0014 /yr, repair 72 h' })],
  not_credited: Array.from({ length: nc }, (_, i) => ({ name: `unit_${i}`, capacity_mw: 1, note: 'no outage data' })),
})

function renderIt() {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <RbdSection /></QueryClientProvider>)
}
beforeEach(() => { vi.mocked(resultsApi.getFmeca).mockReset() })
afterEach(cleanup)

describe('RbdSection', () => {
  it('is collapsed with a counted summary, then opens to the table', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload() as never)
    renderIt()
    const head = await screen.findByRole('button', { name: 'Reliability block diagram · 2 blocks · 2 not credited' })
    expect(screen.queryByTestId('rbd-table')).toBeNull()
    fireEvent.click(head)
    const heads = within(screen.getByTestId('rbd-table')).getAllByRole('columnheader').map(h => h.textContent)
    expect(heads).toEqual([...RBD_HEADERS])
    expect(heads).toContain('Downtime (h per year)')
    expect(screen.getByText('Grid import')).toBeTruthy()
    expect(screen.getByText('Assumed')).toBeTruthy()
    expect(screen.getByText('Failure rate 0.0014 per year, repair 72 h.')).toBeTruthy()
    expect(screen.getByTestId('rbd-follows').textContent).toBe('Blocks follow the network. Change them in Assets ›')
  })
  it('folds the not-credited list after five', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(7) as never)
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    const box = screen.getByTestId('rbd-not-credited')
    expect(within(box).getAllByRole('listitem')).toHaveLength(5)
    fireEvent.click(within(box).getByRole('button', { name: '(2 more) Show all' }))
    expect(within(box).getAllByRole('listitem')).toHaveLength(7)
  })
  it('names the precondition when the network has no single critical bus', async () => {
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(new AxiosError('x', '422', undefined, undefined,
      { status: 422, data: {}, statusText: '', headers: {}, config: { headers: new AxiosHeaders() } }))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    expect(await screen.findByText(/^The diagram needs one bus marked as critical, and every other critical load on the bus that supplies it/)).toBeTruthy()
  })
  it("says why this network has no diagram in the server's words", async () => {
    const plain = 'Several buses are marked as critical: “a” and “b”. Keep the mark on one.'
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(new AxiosError('x', '422', undefined, undefined,
      { status: 422, data: { detail: { error_kind: 'no_diagram', message: 'eh_critical', plain } },
        statusText: '', headers: {}, config: { headers: new AxiosHeaders() } }))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    expect(await screen.findByText(plain)).toBeTruthy()
  })
  it('names a saved group the network no longer admits, not the critical bus', async () => {
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(new AxiosError('x', '422', undefined, undefined,
      { status: 422, data: { detail: { error_kind: 'cc_member_not_in_diagram', message: 'Members: “g9” in group “gas” is not in the diagram.' } },
        statusText: '', headers: {}, config: { headers: new AxiosHeaders() } }))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    expect(await screen.findByText('Members: “g9” in group “gas” is not in the diagram.')).toBeTruthy()
    // UX (51) 7: a link that unfolds the editor, not plain text.
    expect(screen.getByRole('button', { name: 'Common-cause groups ›' })).toBeTruthy()
    expect(screen.queryByText(/critical load/)).toBeNull()
  })
  it('a figure cell that is not established reads in the text font', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload() as never)
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    const cells = screen.getAllByText('Not established')
    expect(cells.length).toBeGreaterThan(0)
    for (const c of cells) {
      expect(c.className).toContain('text-right')
      expect(c.className).not.toContain('font-mono')
    }
  })
  it('words every rule kind', () => {
    expect(ruleWords('all up')).toBe('All must be up')
    expect(ruleWords('any up')).toBe('Any one must be up')
    expect(ruleWords('≥ 37.9209 MW of 2')).toBe('At least 37.9209 MW from 2')
    expect(ruleWords('2 of 3')).toBe('At least 2 of 3')
    expect(ruleWords('1 + 1 cold standby, changeover fails 0.01 per demand'))
      .toBe('One spare, switch-over fails 0.01 per demand')
    expect(ruleWords('')).toBe('')
  })
  it('figure columns are right-aligned and mono', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload() as never)
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: /Reliability block diagram/ }))
    const head = screen.getByRole('columnheader', { name: 'Downtime (h per year)' })
    expect(head.className).toContain('text-right')
    expect(screen.getAllByText('7.9')[0].className).toContain('font-mono')
  })
  it('words: only a library or assumed source shows the chip; fixed notes are plain', () => {
    expect(sourceWords('asset')).toBe('')
    expect(sourceWords('library (assumed): y')).toBe('Assumed')
    expect(noteWords('balance-of-plant and protection values are assumed (library defaults, issue 14)'))
      .toBe('Balance-of-plant and protection values are assumed library defaults.')
  })
})
