// DC chain 72 PR 2c: the Expert maintenance-windows editor.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MaintenanceSection, {
  durationWords, hourToIso, isoToDay, MW_NO_DIAGRAM_WORDS, MW_STALE_WORDS, mwRefusal, mwSummaryWords, toWindow,
} from './MaintenanceSection'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getMaintenance: vi.fn(), putMaintenance: vi.fn() } }
})

const payload = (o: Record<string, unknown> = {}) => ({
  version: 2, windows: [{ component: 'transformer_1', start_h: 24 * 31, end_h: 24 * 38 }],
  unknown_components: [], max_windows: 40, max_per_component: 4, horizon_h: 8760,
  hours_of: 'a 365-day year', saved: true,
  candidates: [{ name: 'transformer_1', why: null }, { name: 'ups_1', why: 'is in a standby block' },
    { name: 'pv_1', why: 'has no failure data' }],
  ...o,
})
const refusal = (status: number, error_kind: string, message = 'm') =>
  new AxiosError('x', String(status), undefined, undefined,
    { status, data: { detail: { error_kind, message } }, statusText: '', headers: {}, config: { headers: new AxiosHeaders() } })

function renderIt() {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MaintenanceSection /></QueryClientProvider>)
}
const openIt = async () => fireEvent.click(await screen.findByRole('button', { name: /Maintenance windows/ }))
beforeEach(() => { vi.mocked(resultsApi.getMaintenance).mockReset(); vi.mocked(resultsApi.putMaintenance).mockReset() })
afterEach(cleanup)

describe('date and hour words', () => {
  it('maps hours of the 365-day year to month-day and back', () => {
    expect(hourToIso(0)).toBe('2001-01-01')
    expect(hourToIso(8759)).toBe('2001-12-31')
    expect(isoToDay('2001-12-31')).toBe(364)
    expect(isoToDay('2001-02-29')).toBeNull() // 2001 has no 29 February
    expect(isoToDay('2001-13-01')).toBeNull()
    expect(toWindow({ component: 'a', start: '02-01', end: '02-07', aligned: true, raw: { component: 'a', start_h: 0, end_h: 1 } }))
      .toEqual({ component: 'a', start_h: 744, end_h: 912 })
    expect(durationWords({ component: 'a', start_h: 0, end_h: 24 })).toBe('1 day (24 h)')
    expect(durationWords({ component: 'a', start_h: 0, end_h: 5 })).toBe('5 h')
  })
  it('counts in the summary', () => {
    expect(mwSummaryWords(payload() as never)).toBe('Maintenance windows · 1 window')
    expect(mwSummaryWords(payload({ windows: [] }) as never)).toBe('Maintenance windows · 0 windows')
  })
})

describe('MaintenanceSection', () => {
  it('is folded, then shows the empty state with an add button', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload({ windows: [] }) as never)
    renderIt()
    expect((await screen.findByRole('button', { name: /Maintenance windows/ })).getAttribute('aria-expanded')).toBe('false')
    await openIt()
    expect(screen.queryByTestId('mw-windows')).toBeNull()
    expect(screen.getByText('Up to 40 windows.', { exact: false })).toBeTruthy()
    expect(screen.getAllByTestId('mw-cannot').map(e => e.textContent).join(' ')).toContain('is in a standby block')
    expect(screen.getAllByTestId('mw-cannot').map(e => e.textContent).join(' ')).toContain('has no failure data')
  })
  it('lists windows with dates and saves the hours against the version', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putMaintenance).mockResolvedValue({ version: 3, windows: [] } as never)
    renderIt(); await openIt()
    expect((screen.getByLabelText('Window 1 from') as HTMLInputElement).value).toBe('02-01')
    expect((screen.getByLabelText('Window 1 to') as HTMLInputElement).value).toBe('02-07')
    expect(screen.getByTestId('mw-length').textContent).toBe('7 days (168 h)')
    fireEvent.change(screen.getByLabelText('Window 1 to'), { target: { value: '02-08' } })
    fireEvent.click(screen.getByTestId('mw-save'))
    await waitFor(() => expect(resultsApi.putMaintenance).toHaveBeenCalledWith(
      2, [{ component: 'transformer_1', start_h: 744, end_h: 936 }], false))
    expect(await screen.findByTestId('mw-saved')).toBeTruthy()
  })
  it('adds a window only for an element that can have one and stops at the limit', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload({ max_windows: 1 }) as never)
    renderIt(); await openIt()
    expect((screen.getByTestId('mw-add') as HTMLButtonElement).disabled).toBe(true)
  })
  it('names a component gone from the diagram and removes its windows', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload({
      windows: [{ component: 'old_1', start_h: 0, end_h: 24 }], unknown_components: ['old_1'] }) as never)
    renderIt()
    expect((await screen.findByRole('button', { name: /1 needs fixing/ }))).toBeTruthy()
    await openIt()
    expect(screen.getByTestId('mw-unknown').textContent).toContain('no longer in the diagram')
    fireEvent.click(screen.getByRole('button', { name: 'Remove them' }))
    expect(screen.queryByTestId('mw-windows')).toBeNull()
  })
  it('shows a stored window on an element that cannot take one, with its reason, and saves it unchanged', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload({
      windows: [{ component: 'ups_1', start_h: 0, end_h: 24 }] }) as never)
    vi.mocked(resultsApi.putMaintenance).mockResolvedValue({ version: 3, windows: [] } as never)
    renderIt(); await openIt()
    const sel = screen.getByLabelText('Window 1 element') as HTMLSelectElement
    expect(sel.value).toBe('ups_1')
    expect(sel.selectedOptions[0].textContent).toContain('cannot have a window: it is in a standby block')
    fireEvent.click(screen.getByTestId('mw-save'))
    await waitFor(() => expect(resultsApi.putMaintenance).toHaveBeenCalledWith(
      2, [{ component: 'ups_1', start_h: 0, end_h: 24 }], false))
  })
  it('says the Monte Carlo and the FMECA read the windows', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload() as never)
    renderIt(); await openIt()
    expect(screen.getByText(/The FMECA and the Monte Carlo read them/)).toBeTruthy()
    expect(screen.queryByText(/do not model/)).toBeNull()
  })
  it('keeps an hour-level stored window as hours', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload({
      windows: [{ component: 'transformer_1', start_h: 10, end_h: 15 }] }) as never)
    renderIt(); await openIt()
    expect(screen.getByText('hours 10 to 15')).toBeTruthy()
    expect(toWindow({ component: 'transformer_1', start: '', end: '', aligned: false,
      raw: { component: 'transformer_1', start_h: 10, end_h: 15 } })).toEqual({ component: 'transformer_1', start_h: 10, end_h: 15 })
  })

  // Each refusal kind, in words.
  it('mw_no_diagram on read: the critical-bus words', async () => {
    vi.mocked(resultsApi.getMaintenance).mockRejectedValue(refusal(422, 'mw_no_diagram'))
    renderIt(); await openIt()
    expect(await screen.findByText(MW_NO_DIAGRAM_WORDS)).toBeTruthy()
  })
  it('mw_writes_closed on save: the backend message under the editor, nothing marked saved', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putMaintenance).mockRejectedValue(refusal(409, 'mw_writes_closed', 'Saving windows is closed.'))
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('mw-save'))
    expect((await screen.findByTestId('mw-problem')).textContent).toBe('Saving windows is closed.')
    expect(screen.queryByTestId('mw-saved')).toBeNull()
  })
  it('mw_write_failed on save: the backend message, drafts kept', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putMaintenance).mockRejectedValue(refusal(500, 'mw_write_failed', 'The windows file could not be written.'))
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('mw-save'))
    expect((await screen.findByTestId('mw-problem')).textContent).toContain('could not be written')
    expect((screen.getByLabelText('Window 1 to') as HTMLInputElement).value).toBe('02-07')
  })
  it('mw_version_changed on save: the stale words with Reload, save disabled', async () => {
    vi.mocked(resultsApi.getMaintenance).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putMaintenance).mockRejectedValue(refusal(409, 'mw_version_changed'))
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('mw-save'))
    expect((await screen.findByTestId('mw-stale')).textContent).toContain(MW_STALE_WORDS)
    expect((screen.getByTestId('mw-save') as HTMLButtonElement).disabled).toBe(true)
  })
  it('an unreadable file is replaced only after a named confirmation', async () => {
    vi.mocked(resultsApi.getMaintenance).mockRejectedValue(refusal(409, 'mw_sidecar_unreadable', 'The windows file cannot be read.'))
    vi.mocked(resultsApi.putMaintenance).mockResolvedValue({ version: 1, windows: [] } as never)
    renderIt(); await openIt()
    fireEvent.click(await screen.findByRole('button', { name: 'Replace with no windows' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete and start empty' }))
    await waitFor(() => expect(resultsApi.putMaintenance).toHaveBeenCalledWith(0, [], true))
  })
  it('a folder refusal has no fix here', async () => {
    vi.mocked(resultsApi.getMaintenance).mockRejectedValue(refusal(409, 'mw_lock_unsafe', 'The project folder is not safe.'))
    renderIt(); await openIt()
    expect((await screen.findByTestId('mw-refused')).textContent).toContain('not safe')
    expect(mwRefusal(new Error('x'))).toBeNull()
  })
})
