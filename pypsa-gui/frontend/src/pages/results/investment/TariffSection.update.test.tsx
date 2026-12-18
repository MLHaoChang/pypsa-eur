// SCU 05 L3 on the tariff: the update waits for a save or discard of the builder's edits, and the
// builder starts again from the new version once the pin moved.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { commercialApi, StaleEditError } from '../../../api/commercial'
import type { UpdateEntry } from '../../../api/types'
import TariffSection from './TariffSection'

vi.mock('../../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi, getCommercial: vi.fn(), getPocState: vi.fn(),
    getLibraryUpdates: vi.fn(), saveCommercialIf: vi.fn() } }
})
const api = vi.mocked(commercialApi)
const hash = (c: string) => c.repeat(64)
const REF1 = { kind: 'tariff' as const, id: 'nl-tou', version: 1, hash: hash('a') }
const REF2 = { ...REF1, version: 2, hash: hash('b') }
const tariff = (rate: number) => ({ id: 'nl-tou', name: 'NL TOU', jurisdiction: 'NL', valid_from: '2030-01-01',
  items: [{ id: 'energy', kind: 'energy', unit: 'per_kwh', periods: [{ name: 'day', rate }] }] })
const ENTRY: UpdateEntry = { slot: 'tariff', contract_id: null, pinned: REF1, latest: REF2,
  changes: [{ key: 'items', old: 0.2, new: 0.25, present_old: true, present_new: true }] }
const RATE = 'Item energy period 1 rate'

function renderSection() {
  useUIStore.setState({ currentProject: 'Demo' })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  api.getCommercial.mockResolvedValue({ poc_link: 'import', import_tariff: tariff(0.2), import_tariff_ref: REF1 } as never)
  api.getPocState.mockResolvedValue({ poc_link: 'import', open: false } as never)
  api.getLibraryUpdates.mockResolvedValue([structuredClone(ENTRY)])
  return render(<QueryClientProvider client={qc}><TariffSection /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('TariffSection: update available', () => {
  it('waits for a save or discard while the builder has edits', async () => {
    renderSection()
    const button = await screen.findByRole('button', { name: 'Update to version 2' }) as HTMLButtonElement
    expect(button.disabled).toBe(false)
    fireEvent.change(await screen.findByLabelText(RATE), { target: { value: '0.3' } })
    await waitFor(() => expect((screen.getByRole('button', { name: 'Update to version 2' }) as HTMLButtonElement).disabled).toBe(true))
    expect(screen.getByText(/Save or discard the changes first/)).toBeTruthy()
  })

  it('shows the new version in the builder once the pin moved', async () => {
    renderSection()
    expect(((await screen.findByLabelText(RATE)) as HTMLInputElement).value).toBe('0.2')
    api.saveCommercialIf.mockImplementation((async () => {
      api.getCommercial.mockResolvedValue({ poc_link: 'import', import_tariff: tariff(0.25), import_tariff_ref: REF2 } as never)
      api.getLibraryUpdates.mockResolvedValue([])
      return { stale: false }
    }) as never)
    fireEvent.click(await screen.findByRole('button', { name: 'Update to version 2' }))
    await waitFor(() => expect((screen.getByLabelText(RATE) as HTMLInputElement).value).toBe('0.25'))
  })

  it('words a refused update generically (no raw key, no server text) and refreshes the list', async () => {
    renderSection()
    api.saveCommercialIf.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'import_tariff_ref'], msg: 'Value error, the version is gone' }] } } }))
    fireEvent.click(await screen.findByRole('button', { name: 'Update to version 2' }))
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent).toBe('Not updated: the server refused the new version. Check the item and try again.'))
    await waitFor(() => expect(api.getLibraryUpdates.mock.calls.length).toBeGreaterThan(1))
  })

  it('a stale refusal refreshes the list too', async () => {
    renderSection()
    api.saveCommercialIf.mockRejectedValue(new StaleEditError('moved'))
    fireEvent.click(await screen.findByRole('button', { name: 'Update to version 2' }))
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent).toMatch(/project changed/))
    await waitFor(() => expect(api.getLibraryUpdates.mock.calls.length).toBeGreaterThan(1))
  })
})
