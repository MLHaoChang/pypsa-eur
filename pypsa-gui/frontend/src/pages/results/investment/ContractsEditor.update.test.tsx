// SCU 05 L3 through the editor: the one click builds from the STORED config (the fresh read), says
// why the server refused (its own field errors), and refreshes the list after every refusal.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { commercialApi, libraryApi, StaleEditError } from '../../../api/commercial'
import { networkApi } from '../../../api/network'
import type { UpdateEntry } from '../../../api/types'
import ContractsEditor from './ContractsEditor'
import { OPEN_CONTRACT } from './contractModel'

vi.mock('../../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/commercial')>()
  return { ...actual,
    commercialApi: { ...actual.commercialApi, getCommercial: vi.fn(), getValueFlows: vi.fn(), getDesigner: vi.fn(),
                     saveCommercial: vi.fn(), getLibraryUpdates: vi.fn(), saveCommercialIf: vi.fn() },
    libraryApi: { ...actual.libraryApi, listSeries: vi.fn(), getItem: vi.fn() } }
})
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getLoads: vi.fn() } }
})
vi.mock('../commercialResults', async (importOriginal) => ({
  ...await importOriginal<typeof import('../commercialResults')>(), useProjectCurrency: () => 'EUR' }))
const api = vi.mocked(commercialApi)
const hash = (c: string) => c.repeat(64)
const PIN = { kind: 'contract' as const, id: 'ppa_lib', version: 3, hash: hash('a') }
const LATEST = { ...PIN, version: 4, hash: hash('b') }
const STORED = { poc_link: 'import', site_party: 'site',
  contracts: [{ type: 'ppa', id: 'ppa1', kind: 'pay_as_produced', price: 60, tenor_years: 15, seller: 'Solar BV',
                buyer: 'site', asset_ids: ['pv'], library_ref: PIN }] }
const ENTRY: UpdateEntry = { slot: 'contract', contract_id: 'ppa1', pinned: PIN, latest: LATEST,
  changes: [{ key: 'price', old: 60, new: 65, present_old: true, present_new: true }] }

beforeEach(() => {
  OPEN_CONTRACT.clear()
  useUIStore.setState({ currentProject: 'Demo', contractStart: null })
  api.getCommercial.mockResolvedValue(structuredClone(STORED) as never)
  api.getValueFlows.mockResolvedValue({ value_flows: null, digest: 'd', status: 'not_set' })
  api.getDesigner.mockResolvedValue({ site_party: 'site', tariff_items: [], contract_parties: [], group_members: [],
    assets: [], default_externals: ['Solar BV'] } as never)
  api.getLibraryUpdates.mockResolvedValue([structuredClone(ENTRY)])
  vi.mocked(libraryApi.listSeries).mockResolvedValue([])
  vi.mocked(networkApi.getLoads).mockResolvedValue([] as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

async function openAndFindUpdate() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ContractsEditor /></QueryClientProvider>)
  fireEvent.click(await screen.findByRole('button', { name: 'Open PPA ppa1' }))
  return await screen.findByRole('button', { name: 'Update to version 4' })
}

describe('ContractsEditor: update available', () => {
  it('builds the update from the stored config the click reads, never from nothing', async () => {
    let patch: unknown = 'unset'
    api.saveCommercialIf.mockImplementation((async (build: (s: unknown) => unknown) => {
      patch = build(structuredClone(STORED))
      return { stale: !patch }
    }) as never)
    fireEvent.click(await openAndFindUpdate())
    await waitFor(() => expect(screen.getByText(/Updated to version 4/)).toBeTruthy())
    const next = (patch as { contracts: Array<{ price: number; library_ref: { version: number } }> }).contracts[0]
    expect(next.library_ref.version).toBe(4)
    expect(next.price).toBe(65)
  })

  it('words a refused update by the editor\'s field, never the raw key or server text, and refreshes the list', async () => {
    api.saveCommercialIf.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'contracts', 0, 'price'], msg: 'Value error, price must be positive' }] } } }))
    fireEvent.click(await openAndFindUpdate())
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent).toMatch(/^Not updated: the .+ in the new version is not valid\./))
    const text = screen.getByTestId('library-update-note').textContent ?? ''
    expect(text).not.toMatch(/price must be positive|Value error|contracts\.0/)   // no raw key, no server text
    await waitFor(() => expect(api.getLibraryUpdates.mock.calls.length).toBeGreaterThan(1))
  })

  it('words a refusal naming no field the editor knows with the generic sentence', async () => {
    api.saveCommercialIf.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'contracts', 0, 'some_internal_key'], msg: 'Value error, boom' }] } } }))
    fireEvent.click(await openAndFindUpdate())
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent)
      .toBe('Not updated: the server refused the new version. Check the item and try again.'))
  })

  it('a stale refusal says the project moved and refreshes the list', async () => {
    api.saveCommercialIf.mockRejectedValue(new StaleEditError('moved'))
    fireEvent.click(await openAndFindUpdate())
    await waitFor(() => expect(screen.getByTestId('library-update-note').textContent).toMatch(/project changed/))
    await waitFor(() => expect(api.getLibraryUpdates.mock.calls.length).toBeGreaterThan(1))
  })
})
