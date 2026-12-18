// The contracts and connection-agreement editors (IC P3 WP3.7c): every P2
// contract type round-trips unchanged, an edit writes the model's field, a 422
// is shown at the contract it names, the Library pin is shown, and the
// connection agreement's capacity fee uses the tariff item editor.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { commercialApi, libraryApi } from '../../../api/commercial'
import { networkApi } from '../../../api/network'
import ContractsEditor from './ContractsEditor'
import { OPEN_CONTRACT, requestOpenContract } from './contractModel'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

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
  ...await importOriginal<typeof import('../commercialResults')>(), useProjectCurrency: () => 'EUR' }))
const api = vi.mocked(commercialApi)
const net = vi.mocked(networkApi)
// The pickers' lists (SCU04 K7a): every stored asset and party name is offered.
const asset = (component: string, name: string, site_generator = false) => ({ component, name, bus: 'b',
  side: 'site', ownable: true, flags: [], carrier: '', site_generator })
const DESIGNER = { site_party: 'site', tariff_items: [], contract_parties: [], group_members: [],
  assets: [asset('Generator', 'pv', true), asset('Generator', 'wind'), asset('StorageUnit', 'bess')],
  default_externals: ['Solar BV', 'gov', 'dso', 'Leasing GmbH', 'Heat Co', 'Energie AG', 'Wind BV'] }
const lib = vi.mocked(libraryApi)
const SERIES = { id: 'da', version: 1, hash: 'h', source: 'upload' }
const PIN = { kind: 'contract' as const, id: 'ppa_lib', version: 3, hash: 'x' }
// One of each P2 type, in the shapes the P2 models hold.
const CONTRACTS = [
  { type: 'ppa', id: 'ppa1', kind: 'pay_as_produced', price: 60, tenor_years: 15, seller: 'Solar BV',
    buyer: 'site', asset_ids: ['pv'], pricing: 'market_plus_premium', premium_eur_per_mwh: -2.5,
    reference_price: SERIES, indexation_pct_per_year: 2, base_year: 2030, library_ref: PIN },
  { type: 'cfd', id: 'cfd1', strike: 70, tenor_years: 10, asset_ids: ['pv'], counterparty: 'gov',
    reference: 'monthly_capture', suspend_on_negative_price: true },
  { type: 'dr', id: 'dr1', availability_eur_per_mw_year: 1000, activation_eur_per_mwh: 100,
    load_ids: ['site_load'], counterparty: 'dso', contracted_mw: 2, max_events: 20 },
  { type: 'lease', id: 'lease1', lessor: 'Leasing GmbH', lessee: 'site', annual_payment: 120000,
    tenor_years: 10, asset_ids: ['bess'] },
  { type: 'eaas', id: 'eaas1', provider: 'Heat Co', customer: 'site', fee_eur_per_mwh: 12,
    tenor_years: 8, asset_ids: ['bess'] },
  { type: 'retail', id: 'retail1', retailer: 'Energie AG', customer: 'site', tariff_id: 't', tenor_years: 2 },
]
const CONNECTION = { kind: 'firm', import_cap_mw: 70, available_from: '2030-01-01',
  capacity_fee: { id: 'fee', kind: 'capacity', unit: 'per_kw_year', periods: [{ name: 'all', rate: 45 }] } }

/** Open one contract's editor by its row (one is open at a time). */
async function openRow(name: string) {
  fireEvent.click(await screen.findByRole('button', { name: `Open ${name}` }))
}
/** A field's own line in the editor (its label text, control and chips). */
const fieldRow = (el: HTMLElement) => el.closest<HTMLElement>('div.flex.gap-2')!

function renderEditor() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ContractsEditor /></QueryClientProvider>)
}

beforeEach(() => {
  OPEN_CONTRACT.clear()                        // no editor left open by an earlier test
  useUIStore.setState({ currentProject: 'Demo' })
  api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site',
    contracts: structuredClone(CONTRACTS), connection: structuredClone(CONNECTION) } as never)
  api.getValueFlows.mockResolvedValue({ value_flows: null, digest: 'd', status: 'not_set' })
  lib.listSeries.mockResolvedValue([SERIES])
  api.getDesigner.mockResolvedValue(structuredClone(DESIGNER) as never)
  net.getLoads.mockResolvedValue([{ name: 'site_load' }] as never)
  api.saveCommercial.mockResolvedValue({} as never)
  lib.getItem.mockRejectedValue(new Error('not in this test'))
  useUIStore.setState({ contractStart: null })
})

// SCU06 S2b: a common Library contract as the start of a project contract.
const M = '\u2060fill-in:'
const CFD_REF = { kind: 'contract' as const, id: 'eu-cfd', version: 1, hash: 'c' }
const CFD_ITEM = { type: 'cfd', id: 'eu-cfd', strike: 85, tenor_years: 18, reference: 'interval',
  generator_owner: `${M}generator_owner`, counterparty: `${M}counterparty`, asset_ids: [`${M}asset`] }
function startFromLibrary() {
  lib.getItem.mockResolvedValue({ ref: CFD_REF, payload: structuredClone(CFD_ITEM) as never,
                                  meta: { source: 'illustrative' } })
  useUIStore.getState().startContractFrom({ ref: CFD_REF, payload: structuredClone(CFD_ITEM) })
}
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ContractsEditor', () => {
  it('opens the contract a party board card asks for, in this project only (SCU04 K7b)', async () => {
    renderEditor()
    await screen.findByTestId('ce-row-5')
    expect(screen.queryByTestId('ce-contract-3')).toBeNull()
    act(() => requestOpenContract('Other', 'lease1'))
    expect(screen.queryByTestId('ce-contract-3')).toBeNull()
    act(() => requestOpenContract('Demo', 'lease1'))
    expect(await screen.findByTestId('ce-contract-3')).toBeTruthy()
    expect(OPEN_CONTRACT.get('Demo')).toBe('lease1')
  })

  it('round-trips every P2 contract type unchanged and shows the Library pin', async () => {
    const { container } = renderEditor()
    await screen.findByTestId('ce-row-5')
    await openRow('PPA ppa1')
    expect(screen.getByTestId('ce-contract-0').textContent).toContain('Copied from Library item “ppa_lib” v3')
    // Type-specific fields: the premium only under market_plus_premium.
    expect(screen.getByLabelText('Contract ppa1 premium (€ per MWh)')).toBeTruthy()
    expect(screen.queryByLabelText('Contract ppa1 sleeving party')).toBeNull()
    // The pickers loaded (designer and loads) before the save: still a byte-equal round trip.
    expect((await screen.findByRole('checkbox', { name: 'Contract ppa1 assets (generators): pv' }) as HTMLInputElement).checked).toBe(true)
    expect((await screen.findByLabelText('Contract ppa1 seller') as HTMLSelectElement).value).toBe('Solar BV')
    await openRow('Demand response dr1')
    expect((await screen.findByRole('checkbox', { name: 'Contract dr1 loads: site_load' }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalledWith({ contracts: CONTRACTS }))
    expectAllButtonsNamed(container)
  })

  it('an edit writes the field; clearing an optional field removes it', async () => {
    renderEditor()
    await openRow('Lease lease1')
    fireEvent.change(screen.getByLabelText('Contract lease1 annual payment (€ per year)'), { target: { value: '99000' } })
    await openRow('Demand response dr1')
    fireEvent.change(screen.getByLabelText('Contract dr1 max events'), { target: { value: '' } })
    await openRow('Lease lease1')                                  // the edits stay in the draft
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Contract lease1 assets: pv' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    const saved = (api.saveCommercial.mock.calls[0][0] as { contracts: typeof CONTRACTS }).contracts
    expect(saved[3]).toMatchObject({ annual_payment: 99000, asset_ids: ['bess', 'pv'] })
    expect('max_events' in saved[2]).toBe(false)
  })

  it('adds a contract of a chosen type with the site as the buyer', async () => {
    renderEditor()
    await screen.findByTestId('ce-row-5')
    fireEvent.change(screen.getByLabelText('New contract type'), { target: { value: 'lease' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add contract' }))
    const added = screen.getByTestId('ce-contract-6')
    expect((await within(added).findByLabelText('Contract lease_7 lessee') as HTMLSelectElement).value).toBe('site')
  })

  it('shows a 422 at the contract it names', async () => {
    api.saveCommercial.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'contracts', 0, 'ppa'],
                         msg: 'Value error, a baseload PPA settles price against the reference; market_plus_premium is refused' }] } } }))
    renderEditor()
    await openRow('PPA ppa1')
    fireEvent.change(screen.getByLabelText('Contract ppa1 kind'), { target: { value: 'baseload' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    const alert = await within(screen.getByTestId('ce-contract-0')).findByRole('alert')
    expect(alert.textContent).toContain('market_plus_premium is refused')
    expect(screen.getByTestId('ce-row-1').textContent).not.toContain('refused')
    await openRow('CfD cfd1')
    expect(within(screen.getByTestId('ce-contract-1')).queryByRole('alert')).toBeNull()
  })

  it('edits the connection agreement and its capacity fee through the item editor', async () => {
    renderEditor()
    const conn = await screen.findByTestId('ce-connection')
    fireEvent.change(within(conn).getByLabelText('Import cap (MW)'), { target: { value: '60' } })
    fireEvent.change(within(conn).getByLabelText('Item fee period 1 rate'), { target: { value: '50' } })
    fireEvent.change(within(conn).getByLabelText('Envelope series'), { target: { value: 'da@1' } })
    fireEvent.click(within(conn).getByRole('button', { name: 'Save the connection agreement' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    const saved = (api.saveCommercial.mock.calls[0][0] as { connection: typeof CONNECTION & { envelope: unknown } }).connection
    expect(saved.import_cap_mw).toBe(60)
    expect(saved.capacity_fee.periods[0].rate).toBe(50)
    expect(saved.envelope).toEqual(SERIES)
  })

  // ── WP3.7c review round 1 ────────────────────────────────────────────────
  it('drops a field its kind or pricing no longer shows (#1)', async () => {
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: [
      { ...CONTRACTS[0], kind: 'sleeved', sleeving_party: 'Sleever', sleeving_fee_eur_per_mwh: 3,
        floor: 10, cap: 90 }] } as never)
    renderEditor()
    await openRow('PPA ppa1')
    expect(await screen.findByLabelText('Contract ppa1 sleeving party')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Contract ppa1 kind'), { target: { value: 'pay_as_produced' } })
    fireEvent.change(screen.getByLabelText('Contract ppa1 pricing'), { target: { value: 'fixed' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    const [saved] = (api.saveCommercial.mock.calls[0][0] as unknown as { contracts: Array<Record<string, unknown>> }).contracts
    for (const k of ['sleeving_party', 'sleeving_fee_eur_per_mwh', 'premium_eur_per_mwh', 'floor', 'cap']) {
      expect(k in saved).toBe(false)
    }
    expect(saved).toMatchObject({ kind: 'pay_as_produced', pricing: 'fixed', seller: 'Solar BV' })
  })

  it('edits a PPA share and its financial settlement, whose negative-price clause defaults on (IPP 01)', async () => {
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: [
      { ...CONTRACTS[0], pricing: 'fixed', premium_eur_per_mwh: undefined, seller: 'site',
        buyer: 'Offtaker' }] } as never)
    renderEditor()
    await openRow('PPA ppa1')
    expect(screen.queryByLabelText('Contract ppa1 suspended at negative prices')).toBeNull()
    fireEvent.change(screen.getByLabelText("Contract ppa1 share of the plant's output"), { target: { value: '0.7' } })
    fireEvent.change(screen.getByLabelText('Contract ppa1 settlement'), { target: { value: 'financial' } })
    const clause = screen.getByLabelText('Contract ppa1 suspended at negative prices') as HTMLInputElement
    expect(clause.checked).toBe(true)
    fireEvent.click(clause)
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    const [saved] = (api.saveCommercial.mock.calls[0][0] as unknown as { contracts: Array<Record<string, unknown>> }).contracts
    expect(saved).toMatchObject({ share: 0.7, settlement: 'financial', suspend_on_negative_price: false })
  })

  it('refuses a blank required party before the server sees it (#2)', async () => {
    renderEditor()
    await screen.findByTestId('ce-row-5')
    fireEvent.click(screen.getByRole('button', { name: 'Add contract' }))           // a PPA, no seller
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    const alert = await within(screen.getByTestId('ce-contract-6')).findByRole('alert')
    expect(alert.textContent).toContain('seller: required')
    expect(api.saveCommercial).not.toHaveBeenCalled()
    expect(screen.getByTestId('ce-row-0').textContent).not.toContain('refused')
    await openRow('PPA ppa1')
    expect(within(screen.getByTestId('ce-contract-0')).queryByRole('alert')).toBeNull()
  })

  it('shows an envelope the Library no longer lists as such, and can clear it (#3)', async () => {
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: [],
      connection: { ...CONNECTION, kind: 'non_firm_dynamic', envelope: { ...SERIES, version: 0, hash: 'old' } } } as never)
    renderEditor()
    const conn = await screen.findByTestId('ce-connection')
    const env = within(conn).getByLabelText('Envelope series') as HTMLSelectElement
    expect(env.value).toBe('da@0')
    expect(env.selectedOptions[0].textContent).toBe('Da (version 0) (not listed)')
    fireEvent.change(env, { target: { value: '' } })
    fireEvent.click(within(conn).getByRole('button', { name: 'Save the connection agreement' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect((api.saveCommercial.mock.calls[0][0] as { connection: { envelope: unknown } }).connection.envelope)
      .toBeNull()
  })

  it('keeps the connection agreement when the server refuses its removal (#4)', async () => {
    api.saveCommercial.mockRejectedValue(Object.assign(new Error('409'), { response: { status: 409,
      data: { detail: { code: 'solver_in_flight', message: 'a solve is running' } } } }))
    renderEditor()
    const conn = await screen.findByTestId('ce-connection')
    fireEvent.click(within(conn).getByRole('button', { name: 'Remove the connection agreement' }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('not saved'))
    expect(screen.getByTestId('ce-connection')).toBeTruthy()
    api.saveCommercial.mockResolvedValue({} as never)
    fireEvent.click(within(screen.getByTestId('ce-connection'))
      .getByRole('button', { name: 'Remove the connection agreement' }))
    await waitFor(() => expect(screen.queryByTestId('ce-connection')).toBeNull())
    expect(api.saveCommercial).toHaveBeenLastCalledWith({ connection: null })
  })

  it('shows an untagged P0-era contract by its fields and an unknown type read-only (#5)', async () => {
    const legacy = { id: 'old_cfd', strike: 55, tenor_years: 5, asset_ids: ['pv'] }
    const odd = { type: 'swap', id: 'x1', notional: 3 }
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site',
      contracts: [legacy, odd] } as never)
    renderEditor()
    await openRow('CfD old_cfd')
    const first = screen.getByTestId('ce-contract-0')
    expect(first.querySelector('legend')!.textContent).toBe('CfD old_cfd')
    expect((within(first).getByLabelText('Contract old_cfd strike (€ per MWh)') as HTMLInputElement).value).toBe('55')
    await openRow('contract x1')
    expect(screen.getByTestId('ce-contract-1').textContent).toContain('kept as stored')
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalledWith(
      { contracts: [{ ...legacy, type: 'cfd' }, odd] }))
  })

  it('sends an integer field as typed, never truncated (#6)', async () => {
    renderEditor()
    await openRow('Lease lease1')
    fireEvent.change(screen.getByLabelText('Contract lease1 tenor (years)'), { target: { value: '2.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    expect((api.saveCommercial.mock.calls[0][0] as { contracts: Array<{ tenor_years: number }> })
      .contracts[3].tenor_years).toBe(2.5)
  })

  it('clears positional errors when a contract is removed (#7)', async () => {
    api.saveCommercial.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'contracts', 1, 'cfd', 'strike'], msg: 'bad strike' }] } } }))
    renderEditor()
    await openRow('CfD cfd1')
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    expect((await within(screen.getByTestId('ce-contract-1')).findByRole('alert')).textContent)
      .toContain('strike: bad strike')
    await openRow('PPA ppa1')
    fireEvent.click(screen.getByRole('button', { name: 'Remove Contract ppa1' }))
    await waitFor(() => expect(screen.queryAllByRole('alert')).toHaveLength(0))
  })

  it('shows a connection refusal at the connection agreement (#8) and a binding one at its contract (#9)', async () => {
    api.saveCommercial.mockRejectedValueOnce(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: [{ loc: ['body', 'commercial', 'connection'], msg: 'Value error, needs an envelope' }] } } }))
    renderEditor()
    const conn = await screen.findByTestId('ce-connection')
    await openRow('PPA ppa1')
    fireEvent.click(within(conn).getByRole('button', { name: 'Save the connection agreement' }))
    expect((await within(conn).findByRole('alert')).textContent).toBe('Value error, needs an envelope')
    api.saveCommercial.mockRejectedValueOnce(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: { code: 'commercial_binding_invalid',
                        message: "ppa contract 'ppa1': asset 'ghost' is not a generator" } } } }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    expect((await within(screen.getByTestId('ce-contract-0')).findByRole('alert')).textContent)
      .toContain("asset 'ghost'")
  })

  it('refuses to overwrite contracts changed since they were loaded (#10)', async () => {
    renderEditor()
    await screen.findByTestId('ce-row-5')
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site',
      contracts: [...structuredClone(CONTRACTS), { ...CONTRACTS[3], id: 'lease_from_chat' }] } as never)
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('changed since they were loaded'))
    expect(api.saveCommercial).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Reload the contracts' }))
    await screen.findByTestId('ce-row-6')
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalledTimes(1))
  })

  it('starts a new agreement with no import cap and offers its fee only as a capacity item (#11, #12)', async () => {
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: [] } as never)
    renderEditor()
    fireEvent.click(await screen.findByRole('button', { name: 'Add a connection agreement' }))
    const conn = await screen.findByTestId('ce-connection')
    expect((within(conn).getByLabelText('Import cap (MW)') as HTMLInputElement).value).toBe('')
    fireEvent.click(within(conn).getByRole('button', { name: 'Add a capacity fee' }))
    const kind = within(conn).getByLabelText('Item capacity_fee charge type') as HTMLSelectElement
    const unit = within(conn).getByLabelText('Item capacity_fee unit') as HTMLSelectElement
    // Only what the connection's fee supports (a per_kwh unit failed at the solve; round 2).
    expect([...kind.options].map(o => o.value)).toEqual(['capacity'])
    expect([...unit.options].map(o => o.value)).toEqual(['per_kw_year', 'per_kw_month'])
    fireEvent.change(unit, { target: { value: 'per_kw_month' } })
    fireEvent.click(within(conn).getByRole('button', { name: 'Save the connection agreement' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalled())
    const saved = (api.saveCommercial.mock.calls[0][0] as { connection: { import_cap_mw: unknown;
      capacity_fee: { kind: string; unit: string } } }).connection
    expect(saved.import_cap_mw).toBeNull()
    expect(saved.capacity_fee).toMatchObject({ kind: 'capacity', unit: 'per_kw_month' })
  })

  it('keeps an untagged contract its type while a field is cleared (round 2)', async () => {
    api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site', contracts: [
      { id: 'old', provider: 'Heat Co', customer: 'site', fee_eur_per_mwh: 12, tenor_years: 8,
        asset_ids: ['bess'] }] } as never)
    renderEditor()
    await openRow('Energy as a service old')
    const box = screen.getByTestId('ce-contract-0')
    fireEvent.change(within(box).getByLabelText('Contract old fee (€ per MWh)'), { target: { value: '' } })
    expect(screen.getByTestId('ce-contract-0').querySelector('legend')!.textContent).toBe('Energy as a service old')
  })

  it('adds a Library contract as an unsaved copy: new id, library_ref kept, the fill-ins blank', async () => {
    startFromLibrary()
    renderEditor()
    // The copy opens by itself, to fill in its values.
    const added = await screen.findByTestId('ce-contract-6')
    expect(useUIStore.getState().contractStart).toBeNull()
    expect(screen.getByRole('status').textContent).toBe('Added cfd_7, a copy of Library item “eu-cfd” v1. '
      + 'Generator owner, Counterparty and Assets (generators) need your own values, then save the contracts.')
    expect(added.textContent).toContain('Copied from Library item “eu-cfd” v1')
    // The parties are pickers now: blank, prompting for the user's own party.
    for (const f of ['generator owner', 'counterparty']) {
      const box = await within(added).findByLabelText(`Contract cfd_7 ${f}`) as HTMLSelectElement
      expect([box.value, box.selectedOptions[0].textContent]).toEqual(['', 'Pick your own party'])
      // The prompt is visible text on the field's own line, once.
      expect(within(fieldRow(box)).getAllByText('Fill in your own')).toHaveLength(1)
    }
    // The assets picker: nothing picked (the marker is never a name), loaded.
    await within(added).findByRole('checkbox', { name: 'Contract cfd_7 assets (generators): pv' })
    const ids = within(added).getByRole('group', { name: 'Contract cfd_7 assets (generators)' })
    expect(within(ids).getAllByRole('checkbox').filter(b => (b as HTMLInputElement).checked)).toHaveLength(0)
    expect(within(fieldRow(ids)).getAllByText('Fill in your own')).toHaveLength(1)
    expect(within(screen.getByTestId('ce-row-6')).getByTestId('ce-unsaved').textContent).toBe('Not saved yet')
    expect(within(screen.getByTestId('ce-row-0')).queryByTestId('ce-unsaved')).toBeNull()
    expect(api.saveCommercial).not.toHaveBeenCalled()
    expectAllButtonsNamed(screen.getByTestId('ce-row-6'))
  })

  it('refuses the save while a fill-in is left, untouched ids included; saves once each is replaced', async () => {
    startFromLibrary()
    renderEditor()
    // The copy opens by itself, to fill in its values.
    const added = await screen.findByTestId('ce-contract-6')
    // The assets picker shown but left untouched: the marker stays.
    await within(added).findByRole('checkbox', { name: 'Contract cfd_7 assets (generators): wind' })
    fireEvent.change(await within(added).findByLabelText('Contract cfd_7 generator owner'), { target: { value: 'Wind BV' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    // One line beside the save button, in the server's words; nothing else.
    expect((await screen.findByTestId('ce-fill-refusal')).textContent).toBe(
      'The contracts were not saved: in cfd_7, Counterparty and Assets (generators) need your own values.')
    expect(within(added).queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('status')).toBeNull()
    expect(api.saveCommercial).not.toHaveBeenCalled()
    // The next edit clears the refusal: it named the list as it was.
    fireEvent.change(within(added).getByLabelText('Contract cfd_7 generator owner'), { target: { value: 'gov' } })
    expect(screen.queryByTestId('ce-fill-refusal')).toBeNull()
    fireEvent.change(within(added).getByLabelText('Contract cfd_7 generator owner'), { target: { value: 'Wind BV' } })
    // The stored list after the save holds the copy: its "Not saved yet" goes.
    api.saveCommercial.mockImplementation(async (patch) => {
      api.getCommercial.mockResolvedValue({ poc_link: 'import', site_party: 'site',
        contracts: structuredClone((patch as { contracts: unknown }).contracts),
        connection: structuredClone(CONNECTION) } as never)
      return {} as never
    })
    fireEvent.change(within(added).getByLabelText('Contract cfd_7 counterparty'), { target: { value: 'gov' } })
    fireEvent.click(within(added).getByRole('checkbox', { name: 'Contract cfd_7 assets (generators): wind' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the contracts' }))
    await waitFor(() => expect(api.saveCommercial).toHaveBeenCalledTimes(1))
    const sent = (api.saveCommercial.mock.calls[0][0] as unknown as { contracts: Array<Record<string, unknown>> }).contracts[6]
    expect(sent).toEqual({ ...CFD_ITEM, id: 'cfd_7', generator_owner: 'Wind BV', counterparty: 'gov',
                           asset_ids: ['wind'], library_ref: CFD_REF })
    expect(screen.queryByTestId('ce-fill-refusal')).toBeNull()
    await waitFor(() => expect(within(screen.getByTestId('ce-row-6')).queryByTestId('ce-unsaved')).toBeNull())
  })

  it('a second "starting point" for the same item version points to the unsaved copy, adds none', async () => {
    startFromLibrary()
    renderEditor()
    await screen.findByTestId('ce-row-6')
    act(() => { startFromLibrary() })
    expect((await screen.findByRole('status')).textContent)
      .toBe('An unsaved copy of Library item “eu-cfd” v1 is already in the list: cfd_7.')
    expect(screen.queryByTestId('ce-row-7')).toBeNull()
    expect(useUIStore.getState().contractStart).toBeNull()
  })

  it('"›" on the copied-from line opens that item in the Commercial library, with a way back', async () => {
    startFromLibrary()
    useUIStore.setState({ activeSlidePanel: 'economics', flowReturn: null, libraryFocus: null })
    renderEditor()
    // The copy opens by itself, to fill in its values.
    const added = await screen.findByTestId('ce-contract-6')
    fireEvent.click(within(added).getByRole('button', { name: 'Open “eu-cfd” v1 in the Commercial library' }))
    const ui = useUIStore.getState()
    expect(ui.activeSlidePanel).toBe('library')
    expect(ui.libraryFocus).toEqual({ kind: 'contract', id: 'eu-cfd', version: 1 })
    expect(ui.flowReturn?.panel).toBe('economics')
  })

  it('labels a price copied from an illustrative item until the user changes it', async () => {
    startFromLibrary()
    renderEditor()
    // The copy opens by itself, to fill in its values.
    const added = await screen.findByTestId('ce-contract-6')
    const strike = within(added).getByLabelText('Contract cfd_7 strike (€ per MWh)')
    await waitFor(() => expect(fieldRow(strike).textContent).toContain('Illustrative EU default'))
    expect(within(added).getByTestId('ce-illustrative-key').textContent).toBe(
      "Illustrative EU default: a value inside a published range, not your contract's. Replace it with your own.")
    // The tenor is not a price: no label.
    expect(fieldRow(within(added).getByLabelText('Contract cfd_7 tenor (years)')).textContent)
      .not.toContain('Illustrative')
    fireEvent.change(strike, { target: { value: '90' } })
    expect(fieldRow(strike).textContent).not.toContain('Illustrative')
    expect(within(added).queryByTestId('ce-illustrative-key')).toBeNull()
    // Set back to the default: the label is back (the value rule).
    fireEvent.change(strike, { target: { value: '85' } })
    expect(fieldRow(strike).textContent).toContain('Illustrative EU default')
    // ppa1's pin is not illustrative (its item cannot be read): never labelled.
    await openRow('PPA ppa1')
    expect(within(screen.getByTestId('ce-contract-0')).queryByTestId('ce-illustrative')).toBeNull()
  })

  it('a non-illustrative Library source is never labelled', async () => {
    startFromLibrary()
    lib.getItem.mockResolvedValue({ ref: CFD_REF, payload: structuredClone(CFD_ITEM) as never,
                                    meta: { source: 'upload' } })
    renderEditor()
    await screen.findByTestId('ce-contract-6')
    await waitFor(() => expect(lib.getItem).toHaveBeenCalledWith('contract', 'eu-cfd', 1))
    await new Promise(r => setTimeout(r, 0))
    expect(screen.getByTestId('ce-contract-6')).toBeTruthy()
    expect(screen.queryByTestId('ce-illustrative')).toBeNull()
  })
})
