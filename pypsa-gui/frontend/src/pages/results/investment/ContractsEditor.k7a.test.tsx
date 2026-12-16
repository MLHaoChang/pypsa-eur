// Section 7b, Contracts & PPAs (SCU04 K7a): one list, one editor per type,
// pickers for assets, loads and parties, and the PPA dispatch rule on the form.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { commercialApi, libraryApi } from '../../../api/commercial'
import { networkApi } from '../../../api/network'
import ContractsEditor from './ContractsEditor'
import { OPEN_CONTRACT } from './contractModel'

vi.mock('../../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/commercial')>()
  return { ...actual,
    commercialApi: { ...actual.commercialApi, getCommercial: vi.fn(), getValueFlows: vi.fn(),
                     saveCommercial: vi.fn(), getDesigner: vi.fn() },
    libraryApi: { ...actual.libraryApi, listSeries: vi.fn(), getItem: vi.fn() } }
})
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getLoads: vi.fn() } }
})
vi.mock('../commercialResults', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../commercialResults')>()), useProjectCurrency: () => 'EUR' }))

const api = vi.mocked(commercialApi)
const net = vi.mocked(networkApi)
const lib = vi.mocked(libraryApi)

const asset = (name: string, component: string, site_generator: boolean, carrier = '') =>
  ({ component, name, bus: 'site', side: 'site', ownable: true, flags: [], carrier, site_generator })
const DESIGNER = {
  site_party: 'site', tariff_items: [], contract_parties: [], group_members: [],
  default_externals: ['grid_operator', 'Solar BV'],
  assets: [asset('pv', 'Generator', true, 'solar'), asset('wind', 'Generator', true, 'wind'),
           asset('grid_supply', 'Generator', false, 'grid'), asset('bess', 'StorageUnit', false, 'battery'),
           asset('poc_line', 'Line', false)],
}
const PPA = { type: 'ppa', id: 'ppa1', kind: 'pay_as_produced', price: 80, tenor_years: 15, seller: 'Solar BV',
              buyer: 'site', asset_ids: ['pv'] }
const DR = { type: 'dr', id: 'dr1', availability_eur_per_mw_year: 1000, activation_eur_per_mwh: 100,
             load_ids: ['site_load'], counterparty: 'grid_operator' }

function stored(contracts: unknown[], extra: Record<string, unknown> = {}) {
  api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: structuredClone(contracts),
                                        ...extra } as never)
}
function renderEditor() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ContractsEditor /></QueryClientProvider>)
}
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
const saved = () => (api.saveCommercial.mock.calls[0][0] as unknown as { contracts: Array<Record<string, unknown>> }).contracts
const openRow = async (name: string) => fireEvent.click(await screen.findByRole('button', { name: `Open ${name}` }))
const pickersReady = () => screen.findByLabelText('Contract ppa1 assets (generators): pv')

beforeEach(() => {
  OPEN_CONTRACT.clear()
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided', contractStart: null })
  stored([PPA])
  api.getValueFlows.mockResolvedValue({ value_flows: null, digest: 'd', status: 'not_set' })
  api.getDesigner.mockResolvedValue(structuredClone(DESIGNER) as never)
  api.saveCommercial.mockResolvedValue({} as never)
  net.getLoads.mockResolvedValue([{ name: 'site_load' }, { name: 'office' }] as never)
  lib.listSeries.mockResolvedValue([])
  lib.getItem.mockRejectedValue(new Error('not in this test'))
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('7b: the contract list', () => {
  it('one row per contract in words, "·" between fields, money through the shared helper', async () => {
    stored([PPA, DR, { type: 'lease', id: 'lease1', lessor: 'Leasing GmbH', lessee: 'site', annual_payment: 120000,
                       tenor_years: 1, asset_ids: ['bess'] }])
    renderEditor()
    const row = await screen.findByTestId('ce-row-0')
    await waitFor(() => expect(row.textContent).toContain('PPA · ppa1 · Solar BV, site · pv · € 80 per MWh · 15 years'))
    expect(screen.getByTestId('ce-row-1').textContent).toContain('Demand response · dr1 · grid_operator · site_load · € 1 k per MW-year')
    expect(screen.getByTestId('ce-row-2').textContent).toContain('Lease · lease1 · Leasing GmbH, site · bess · € 120 k a year · 1 year')
    // No editor is open until a row is opened; the type select names the types in words.
    expect(screen.queryByTestId('ce-contract-0')).toBeNull()
    const types = Array.from((screen.getByLabelText('New contract type') as HTMLSelectElement).options).map(o => o.text)
    expect(types).toEqual(['PPA', 'CfD', 'Demand response', 'Lease', 'Energy as a service', 'Retail'])
  })

  it('one editor open at a time; edits survive switching rows', async () => {
    stored([PPA, DR])
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.change(await screen.findByLabelText('Contract ppa1 price (€ per MWh)'), { target: { value: '70' } })
    await openRow('Demand response dr1')
    expect(screen.queryByTestId('ce-contract-0')).toBeNull()
    expect(screen.getByTestId('ce-contract-1')).toBeTruthy()
    expect(screen.getByTestId('ce-dirty').textContent).toContain('Unsaved changes')
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0].price).toBe(70)
  })

  it('Discard returns to the stored contracts; Remove has an undo', async () => {
    stored([PPA, DR])
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.change(await screen.findByLabelText('Contract ppa1 price (€ per MWh)'), { target: { value: '70' } })
    fireEvent.click(within(screen.getByTestId('ce-dirty')).getByRole('button', { name: 'Discard' }))
    expect(screen.queryByTestId('ce-dirty')).toBeNull()
    expect((screen.getByLabelText('Contract ppa1 price (€ per MWh)') as HTMLInputElement).value).toBe('80')
    await openRow('Demand response dr1')
    fireEvent.click(screen.getByRole('button', { name: 'Remove Contract dr1' }))
    expect(screen.queryByTestId('ce-row-1')).toBeNull()
    fireEvent.click(within(screen.getByTestId('ce-removed')).getByRole('button', { name: 'Undo' }))
    expect(screen.getByTestId('ce-row-1').textContent).toContain('dr1')
    expect(screen.queryByTestId('ce-dirty')).toBeNull()
  })

  it('a row says what is missing and opens its editor', async () => {
    stored([{ ...PPA, price: undefined }])
    renderEditor()
    const missing = await screen.findByTestId('ce-row-missing')
    expect(missing.textContent).toBe('Missing: price (€ per MWh) ›')
    fireEvent.click(missing)
    expect(screen.getByTestId('ce-contract-0')).toBeTruthy()
    save()
    expect((await screen.findByText(/fill in the required fields/)).textContent).toContain('not saved')
    expect(api.saveCommercial).not.toHaveBeenCalled()
  })
})

describe('7b: pickers', () => {
  it('a PPA offers only generators; picking one writes its name', async () => {
    renderEditor()
    await openRow('PPA ppa1')
    await pickersReady()
    const group = screen.getByRole('group', { name: 'Contract ppa1 assets (generators)' })
    expect(within(group).queryByLabelText(/bess/)).toBeNull()
    expect(within(group).queryByLabelText(/poc_line/)).toBeNull()
    fireEvent.click(within(group).getByLabelText('Contract ppa1 assets (generators): wind'))
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0].asset_ids).toEqual(['pv', 'wind'])
  })

  it('a stored asset no longer in the network stays, marked, and is saved as stored', async () => {
    stored([{ ...PPA, asset_ids: ['pv', 'old_pv'] }])
    renderEditor()
    await openRow('PPA ppa1')
    const gone = await screen.findByTestId('ce-not-in-network')
    expect(gone.textContent).toContain('old_pv')
    expect(screen.getByRole('button', { name: 'Missing: asset ›' })).toBeTruthy()
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0].asset_ids).toEqual(['pv', 'old_pv'])
  })

  it('while the assets load the stored names show; a failed read offers a retry, never an empty pick', async () => {
    let resolve!: (v: unknown) => void
    api.getDesigner.mockReturnValueOnce(new Promise(r => { resolve = r }) as never)
    renderEditor()
    await openRow('PPA ppa1')
    const group = screen.getByRole('group', { name: 'Contract ppa1 assets (generators)' })
    expect(group.textContent).toContain('Loading the assets…')
    expect(group.textContent).toContain('pv')
    expect(within(group).queryByRole('checkbox')).toBeNull()
    await act(async () => { resolve(structuredClone(DESIGNER)) })
    await pickersReady()
    cleanup(); OPEN_CONTRACT.clear()
    api.getDesigner.mockRejectedValueOnce(new Error('down'))
    renderEditor()
    await openRow('PPA ppa1')
    const failed = await screen.findByText(/The assets could not be read/)
    fireEvent.click(within(failed).getByRole('button', { name: 'Retry' }))
    await pickersReady()
  })

  it('a demand response picks loads from section 4', async () => {
    stored([DR])
    renderEditor()
    await openRow('Demand response dr1')
    fireEvent.click(await screen.findByLabelText('Contract dr1 loads: office'))
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0].load_ids).toEqual(['site_load', 'office'])
  })

  it('parties are picked from the board; a stored party not on it is kept and saved', async () => {
    stored([{ ...PPA, seller: 'Old Seller' }])
    api.getValueFlows.mockResolvedValue({ status: 'ok', digest: 'd', value_flows: {
      participants: [{ id: 'site', name: 'Campus', role: 'host' }, { id: 'ipp', name: 'Solar IPP', role: 'owner' }],
      externals: ['grid_operator'] } } as never)
    renderEditor()
    await openRow('PPA ppa1')
    const seller = await screen.findByLabelText('Contract ppa1 seller') as HTMLSelectElement
    expect(Array.from(seller.options).map(o => o.text))
      .toEqual(['Pick a party', 'Campus', 'Solar IPP', 'grid_operator', 'Old Seller (not on the party board)'])
    expect(seller.value).toBe('Old Seller')
    expect(screen.getByTestId('ce-not-on-board')).toBeTruthy()
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0].seller).toBe('Old Seller')
  })

  it('"Missing: asset ›" opens section 5\'s list with a way back to 7b, never with unsaved edits', async () => {
    stored([{ ...PPA, asset_ids: ['old_pv'] }])
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.click(await screen.findByRole('button', { name: 'Missing: asset ›' }))
    // Guided: section 5's card, and a Back pill named for 7b.
    expect(useUIStore.getState()).toMatchObject({ activeSection: 'assets', activeSlidePanel: 'hubDesign' })
    expect(useUIStore.getState().flowReturn?.label).toBe('Contracts & PPAs')
    // Expert: the Generators table; Back lands on the Contracts tab.
    act(() => useUIStore.setState({ uiMode: 'expert', flowReturn: null, economicsTabRequest: null }))
    fireEvent.click(screen.getByRole('button', { name: 'Missing: asset ›' }))
    expect(useUIStore.getState()).toMatchObject({ activeSection: 'assets', bottomTabRequest: 'Generators' })
    expect(useUIStore.getState().flowReturn).toMatchObject({ label: 'Contracts & PPAs', economicsBack: 'contracts' })
    fireEvent.change(screen.getByLabelText('Contract ppa1 price (€ per MWh)'), { target: { value: '70' } })
    expect(screen.queryByRole('button', { name: 'Missing: asset ›' })).toBeNull()
    expect(screen.getByText('Save or discard the changes first, then add it.')).toBeTruthy()
  })
})

describe('7b: the PPA dispatch rule on the form', () => {
  it('an eligible PPA offers the box and says the solve still checks the network', async () => {
    renderEditor()
    await openRow('PPA ppa1')
    await pickersReady()
    expect(screen.getByLabelText('Contract ppa1 changes the dispatch')).toBeTruthy()
    expect(screen.getByTestId('ce-dispatch-note').textContent).toMatch(/^This PPA can change the dispatch\. The solve still checks/)
    expect(screen.getByTestId('ce-dispatch-chip').textContent).toBe('Settles after the solve')
    fireEvent.click(screen.getByLabelText('Contract ppa1 changes the dispatch'))
    expect(screen.getByTestId('ce-dispatch-chip').textContent).toBe('Changes the dispatch')
    expect(screen.getByTestId('ce-dispatch-key').textContent).toContain('Changes the dispatch: the solve prices this PPA')
    // All three chips are keyed, the flagged one too (UX 52 ask 3).
    expect(screen.getByTestId('ce-dispatch-key').textContent).toContain('Changes the dispatch: refused')
  })

  it('an ineligible PPA has no box and says why, cause first', async () => {
    stored([{ ...PPA, buyer: 'Offtaker AG', seller: 'site' }])
    renderEditor()
    await openRow('PPA ppa1')
    await pickersReady()
    expect(screen.queryByLabelText('Contract ppa1 changes the dispatch')).toBeNull()
    expect(screen.getByTestId('ce-dispatch-note').textContent).toBe(
      'Settles after the solve: it does not change the dispatch. Only a PPA the site buys from can change it.')
  })

  it('a grid-side generator is refused by the on-site rule', async () => {
    stored([{ ...PPA, asset_ids: ['grid_supply'] }])
    renderEditor()
    await openRow('PPA ppa1')
    await screen.findByLabelText('Contract ppa1 assets (generators): grid_supply')
    expect(screen.getByTestId('ce-dispatch-note').textContent).toContain('Every asset must be an on-site generator')
  })

  it('a stored tick the rule refuses stays shown, flagged, and is saved as stored', async () => {
    stored([{ ...PPA, volume_cap_mwh_per_year: 1000, changes_dispatch: true }])
    renderEditor()
    await openRow('PPA ppa1')
    await pickersReady()
    expect((screen.getByLabelText('Contract ppa1 changes the dispatch') as HTMLInputElement).checked).toBe(true)
    expect(screen.getByTestId('ce-dispatch-note').textContent).toContain('which the solve will refuse')
    // Flagged on the row too, not shown as a plain "settles" (review #2).
    expect(screen.getByTestId('ce-dispatch-chip').textContent).toBe('Changes the dispatch: refused')
    save()
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect(saved()[0]).toMatchObject({ changes_dispatch: true, volume_cap_mwh_per_year: 1000 })
  })
})

describe('7b: Back from a jump', () => {
  it('Back from Expert lands on the Contracts tab; a party jump to 7e has a Back too', async () => {
    const { returnToOrigin } = await import('../../../layout/flowNavigation')
    stored([{ ...PPA, seller: 'Old Seller' }])
    act(() => useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'economics', flowReturn: null }))
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.click((await screen.findAllByRole('button', { name: 'Missing: party ›' }))[0])
    expect(useUIStore.getState().economicsTabRequest).toBe('parties')
    act(() => useUIStore.setState({ economicsTabRequest: null }))
    act(() => returnToOrigin())
    expect(useUIStore.getState()).toMatchObject({ activeSlidePanel: 'economics', economicsTabRequest: 'contracts' })
  })
})

describe('7b: no guessed verdicts', () => {
  it('while the assets load a ticked PPA keeps its box and gets no verdict; a failed read offers a retry', async () => {
    stored([{ ...PPA, changes_dispatch: true }])
    let resolve!: (v: unknown) => void
    api.getDesigner.mockReturnValueOnce(new Promise(r => { resolve = r }) as never)
    renderEditor()
    await openRow('PPA ppa1')
    expect(screen.queryByTestId('ce-dispatch-chip')).toBeNull()
    expect(screen.getByTestId('ce-dispatch-note').textContent).toMatch(/^Checking whether/)
    expect((screen.getByLabelText('Contract ppa1 changes the dispatch') as HTMLInputElement).checked).toBe(true)
    await act(async () => { resolve(structuredClone(DESIGNER)) })
    await waitFor(() => expect(screen.getByTestId('ce-dispatch-chip').textContent).toBe('Changes the dispatch'))
    cleanup(); OPEN_CONTRACT.clear()
    api.getDesigner.mockRejectedValueOnce(new Error('down'))
    renderEditor()
    await openRow('PPA ppa1')
    const note = await screen.findByText(/is not known: the assets could not be read/)
    expect(screen.queryByTestId('ce-dispatch-chip')).toBeNull()
    fireEvent.click(within(note).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByTestId('ce-dispatch-chip').textContent).toBe('Changes the dispatch'))
  })

  it('a stored asset of a class the type cannot take is named so, not "not in the network"', async () => {
    stored([{ ...PPA, asset_ids: ['pv', 'bess'] }])
    renderEditor()
    await openRow('PPA ppa1')
    expect((await screen.findByTestId('ce-not-for-type')).textContent).toContain('bess')
    expect(screen.queryByTestId('ce-not-in-network')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Missing: asset/ })).toBeNull()
  })

  it('a contract of an unknown type shows no raw type in its row', async () => {
    stored([{ type: 'swap', id: 'x1' }])
    renderEditor()
    expect((await screen.findByTestId('ce-row-0')).textContent).toContain('Contract of an unknown type · x1')
    expect(screen.getByTestId('ce-row-0').textContent).not.toContain('swap')
  })
})

describe('7b: drafts', () => {
  it('the open contract is still open after a jump away and back', async () => {
    stored([PPA, DR])
    const first = renderEditor()
    await openRow('Demand response dr1')
    first.unmount()
    renderEditor()
    expect(await screen.findByTestId('ce-contract-1')).toBeTruthy()
  })

  it('a project switch starts again from that project\'s stored list', async () => {
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.change(await screen.findByLabelText('Contract ppa1 price (€ per MWh)'), { target: { value: '70' } })
    stored([DR])
    act(() => useUIStore.setState({ currentProject: 'Other' }))
    expect(await screen.findByTestId('ce-row-0')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('ce-row-0').textContent).toContain('dr1'))
    expect(screen.queryByTestId('ce-dirty')).toBeNull()
  })

  it('a new stored revision replaces an unedited form', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ContractsEditor /></QueryClientProvider>)
    await screen.findByTestId('ce-row-0')
    stored([PPA, DR])
    await act(async () => { await qc.invalidateQueries() })
    await waitFor(() => expect(screen.getByTestId('ce-row-1').textContent).toContain('dr1'))
  })
})
