import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { readOnlyMessage } from '../../../utils/mutationGuard'
import { useUIStore } from '../../../store/uiStore'
import { marketPricesApi, type ProjectMarketPrices } from '../../../api/marketPrices'
import { CaisoOasisPrices } from './CaisoOasisPrices'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

vi.mock('../../../api/marketPrices', () => ({
  marketPricesApi: { project: vi.fn(), uploadCaisoOasis: vi.fn() },
}))
const api = vi.mocked(marketPricesApi)

const INFO: ProjectMarketPrices = {
  token_set: false, can_set_token: false, can_fetch: true, last_year: 2025, zones: [],
  pin_zone: null, chosen_zone: null, zone: null,
}
const RESULT = {
  ref: { id: 'caiso-dam-n1', version: 1, source: 'CAISO OASIS (user download)', hash: 'a'.repeat(64),
    vintage_year: null, provider: null, semantics: { version: 1, hash: 'b'.repeat(64) } },
  market: 'DAM' as const, node: 'N1', fetched: '2026-12-01', resolution: 'PT1H',
  first: '2026-11-30T08:00Z', last: '2026-12-01T07:00Z', rows: 24, label: 'CAISO DAM LMP N1',
}

function show(info: Partial<ProjectMarketPrices> = {}) {
  api.project.mockResolvedValue({ ...INFO, ...info })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><CaisoOasisPrices /></QueryClientProvider>)
}
function fill() {
  fireEvent.change(screen.getByTestId('caiso-node'), { target: { value: 'N1' } })
  const f = new File(['a,b'], 'lmp.csv', { type: 'text/csv' })
  fireEvent.change(screen.getByTestId('caiso-file'), { target: { files: [f] } })
  return f
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', readOnly: false, readOnlyReason: 'writable' })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CaisoOasisPrices', () => {
  it('stays disabled until a node and a file are chosen, then uploads and states the semantics', async () => {
    api.uploadCaisoOasis.mockResolvedValue(RESULT)
    const { container } = show()
    await screen.findByTestId('caiso-prices')
    const add = screen.getByTestId('caiso-add') as HTMLButtonElement
    expect(add.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('caiso-date'), { target: { value: '2026-12-01' } })
    const f = fill()
    expect(add.disabled).toBe(false)
    fireEvent.click(add)
    const ok = await screen.findByTestId('caiso-landed')
    expect(api.uploadCaisoOasis).toHaveBeenCalledWith('Demo', 'DAM', 'N1', f, '2026-12-01')
    expect(ok.textContent).toContain('Stored as CAISO DAM LMP N1 (version 1): Day-ahead (DAM)')
    expect(ok.textContent).not.toContain('PT1H')
    expect(ok.textContent).not.toContain('caiso-dam-n1')
    expect(ok.textContent).toContain('Day-ahead (DAM) · node N1 · 24 prices, 2026-11-30T08:00Z to 2026-12-01T07:00Z · hourly')
    expect(ok.textContent).toContain('stored as a day-ahead price, nominal USD/MWh')
    expectAllButtonsNamed(container)
  })

  it('a landing from an older server without a name falls back to the series id in words', async () => {
    api.uploadCaisoOasis.mockResolvedValue({ ...RESULT, label: undefined })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-landed')).textContent)
      .toContain('Stored as Caiso-dam-n1 (version 1):')
  })

  it('RTM is described as not a day-ahead price', async () => {
    show()
    await screen.findByTestId('caiso-prices')
    fireEvent.change(screen.getByTestId('caiso-market'), { target: { value: 'RTM' } })
    expect(screen.getByText(/Real-time \(RTM\) prices are stored as a real-time price \(not a day-ahead price\)/)).toBeTruthy()
  })

  it('a refused file shows the refusal message', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { data: { detail:
      { kind: 'caiso_bad_row', message: 'Line 2 is node OTHER, not N1; one node per file.' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent)
      .toBe('File: Line 2 is node OTHER, not N1; one node per file. Download the file again from OASIS and add it.')
    expect(screen.queryByTestId('caiso-landed')).toBeNull()
  })

  it('a viewer sees the controls disabled and why', async () => {
    show({ can_fetch: false })
    await screen.findByTestId('caiso-prices')
    expect((screen.getByTestId('caiso-prices') as HTMLFieldSetElement).disabled).toBe(true)
    expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('caiso-blocked').textContent).toContain('view this project')
  })

  it('a read-only project disables the control too', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
    await waitFor(() => expect(api.uploadCaisoOasis).not.toHaveBeenCalled())
  })

  it('a missing-column refusal is put in plain words, with no spec, hash or caveat', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 422, data: { detail:
      { kind: 'caiso_missing_column', message: 'The file has no NODE column. Expected the layout, pinned from the spec (sha256 b68b557b) and unverified', columns: ['NODE'] } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).toBe(
      'File: it is missing the NODE column of an OASIS LMP file. '
      + 'Download PRC_LMP (day-ahead) or PRC_INTVL_LMP (real-time) from OASIS and add it.')
  })

  it('a file with many missing columns names the first three and counts the rest', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 422, data: { detail:
      { kind: 'caiso_missing_column', message: 'The file has no A_X, B_X, C_X, D_X, E_X column. Expected the layout.', columns: ['A_X', 'B_X', 'C_X', 'D_X', 'E_X'] } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent)
      .toContain('missing the A_X, B_X, C_X and 2 more columns of an OASIS LMP file.')
  })

  it('the missing columns come from the list, never from the message text', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 422, data: { detail:
      { kind: 'caiso_missing_column', message: 'Spalten fehlen.', columns: ['MW', 'NODE'] } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent)
      .toContain('missing the MW, NODE columns of an OASIS LMP file.')
  })

  it('a missing-column refusal without a list shows the server message and names no column', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 422, data: { detail:
      { kind: 'caiso_missing_column', message: 'The file has no NODE column.' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent)
      .toBe('File: The file has no NODE column. Download the file again from OASIS and add it.')
  })

  it('a too-large upload shows the next step the server names', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 413, data: { detail:
      { kind: 'caiso_body_too_large', message: 'The upload is larger than 16 MB. Download a shorter period from OASIS and add it again.' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).toBe(
      'File: The upload is larger than 16 MB. Download a shorter period from OASIS and add it again.')
  })

  it('a read-only project says why once', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    show()
    const panel = await screen.findByTestId('caiso-prices')
    const why = readOnlyMessage('viewer') as string
    expect(panel.textContent?.split(why).length).toBe(2)
  })

  it('a too-large upload shows the server text without "download again"', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 413, data: { detail:
      { kind: 'caiso_body_too_large', message: 'The upload is larger than 16 MB.' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).toBe('File: The upload is larger than 16 MB.')
  })

  it('a project switch empties the panel: no node, no result, Add disabled', async () => {
    api.uploadCaisoOasis.mockResolvedValue(RESULT)
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    await screen.findByTestId('caiso-landed')
    act(() => { useUIStore.setState({ currentProject: 'Other' }) })
    await screen.findByTestId('caiso-prices')
    expect((screen.getByTestId('caiso-node') as HTMLInputElement).value).toBe('')
    expect(screen.queryByTestId('caiso-landed')).toBeNull()
    expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows a string detail (project lock) and never an object or a status', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { status: 409, data: { detail: 'The project is locked by Ana.' } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).toBe('The project is locked by Ana.')
  })

  it('an unreadable refusal falls back to words, not [object Object]', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { data: { detail: { code: 'x' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).not.toContain('[object')
    expect(screen.getByTestId('caiso-refusal').textContent).toBe('File: the file could not be added. Try again in a moment.')
  })

  it('the button is disabled while the request is in flight, so a double click sends once', async () => {
    let done: (v: typeof RESULT) => void = () => {}
    api.uploadCaisoOasis.mockReturnValue(new Promise(r => { done = r }))
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    const add = screen.getByTestId('caiso-add') as HTMLButtonElement
    fireEvent.click(add)
    await waitFor(() => expect(add.disabled).toBe(true))
    fireEvent.click(add)
    expect(api.uploadCaisoOasis).toHaveBeenCalledTimes(1)
    done(RESULT)
    await screen.findByTestId('caiso-landed')
  })

  describe('download date is the UTC date (the server refuses a later one)', () => {
    const tz = process.env.TZ
    afterEach(() => { vi.useRealTimers(); process.env.TZ = tz })

    it('at local 00:30 east of UTC the default and the maximum stay on the UTC day', async () => {
      process.env.TZ = 'Pacific/Auckland'
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date('2026-12-18T11:30:00Z')) // Auckland: 2026-12-19 00:30
      expect(new Date().getDate()).toBe(19)              // local day is ahead of UTC's 18th
      api.uploadCaisoOasis.mockResolvedValue(RESULT)
      show()
      await screen.findByTestId('caiso-prices')
      expect((screen.getByTestId('caiso-date') as HTMLInputElement).value).toBe('2026-12-18')
      fill()
      fireEvent.change(screen.getByTestId('caiso-date'), { target: { value: '2026-12-19' } })
      expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
      fireEvent.change(screen.getByTestId('caiso-date'), { target: { value: '2026-12-18' } })
      fireEvent.click(screen.getByTestId('caiso-add'))
      await screen.findByTestId('caiso-landed')
      expect(api.uploadCaisoOasis.mock.calls[0][4]).toBe('2026-12-18')
    })
  })
})
