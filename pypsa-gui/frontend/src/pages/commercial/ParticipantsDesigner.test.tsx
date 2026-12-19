// The participants designer (IC P3 WP3.6): a round trip through the value-flows
// route with the digest it read, a server problem shown beside its section, a
// 412 as "changed elsewhere, reload", and a template's drafts priced in a
// dialog before anything is saved.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StrictMode } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { commercialApi, StaleEditError } from '../../api/commercial'
import ParticipantsDesigner from './ParticipantsDesigner'
import { expectAllButtonsNamed } from '../../test-utils/accessibleName'

vi.mock('../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi,
    getValueFlows: vi.fn(), getDesigner: vi.fn(), putValueFlows: vi.fn(),
    buildTemplate: vi.fn(), appendContracts: vi.fn(),
    getCommercial: vi.fn(() => Promise.resolve(null)) } }
})
const api = vi.mocked(commercialApi)

const CTX = {
  site_party: 'site', contract_parties: ['Solar BV', 'site'], group_members: [],
  default_externals: ['retailer', 'dso', 'market'],
  assets: [
    { component: 'Generator', name: 'grid_supply', bus: 'grid', side: 'grid', ownable: false, flags: [], carrier: 'grid' },
    { component: 'Generator', name: 'pv', bus: 'site', side: 'site', ownable: true, flags: [], carrier: 'solar' },
  ],
  tariff_items: [{ id: 'energy', kind: 'energy', default_payee: 'retailer', stream: 'energy_import' }],
}

function renderDesigner(strict = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const designer = <QueryClientProvider client={qc}><ParticipantsDesigner /></QueryClientProvider>
  return render(strict ? <StrictMode>{designer}</StrictMode> : designer)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  api.getValueFlows.mockResolvedValue({ value_flows: null, digest: 'd0', status: 'not_set' })
  api.getDesigner.mockResolvedValue(CTX as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ParticipantsDesigner', () => {
  it('names each tariff item by its bill words, never its id', async () => {
    renderDesigner()
    await screen.findByTestId('vf-designer')
    const row = screen.getByLabelText('Payee of energy').closest('label')!
    expect(row.textContent).toContain('Energy bill: energy import')
    expect(row.textContent).not.toContain('(energy)')
  })

  it('saves an edited config with the digest it read', async () => {
    api.putValueFlows.mockResolvedValue({ value_flows: null, digest: 'd1', status: 'ok' })
    const { container } = renderDesigner()
    await screen.findByTestId('vf-designer')
    // Grid-side assets are not assignable.
    expect(screen.queryByLabelText('Owner of Generator grid_supply')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Add participant' }))
    fireEvent.change(screen.getByLabelText('Participant 2 id'), { target: { value: 'dev' } })
    fireEvent.change(screen.getByLabelText('Participant 2 role'), { target: { value: 'developer' } })
    fireEvent.change(screen.getByLabelText('Owner of Generator pv'), { target: { value: 'dev' } })
    fireEvent.change(screen.getByLabelText('Payee of energy'), { target: { value: 'dso' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    await waitFor(() => expect(api.putValueFlows).toHaveBeenCalledTimes(1))
    const [cfg, digest] = api.putValueFlows.mock.calls[0]
    expect(digest).toBe('d0')
    expect(cfg!.participants).toEqual([{ id: 'site', name: 'site', role: 'site_owner' },
                                       { id: 'dev', name: '', role: 'developer' }])
    expect(cfg!.asset_owners).toEqual([{ component: 'Generator', asset_id: 'pv', owner: 'dev' }])
    expect(cfg!.tariff_payees).toEqual([{ item_id: 'energy', payee: 'dso' }])
    await screen.findByText(/Participants saved/)
    expectAllButtonsNamed(container)
  })

  it('shows a 422 problem beside the section it names', async () => {
    const err = Object.assign(new Error('422'), { response: { status: 422, data: { detail: {
      code: 'value_flows_invalid', problems: ["asset 'pv': owner 'x' is unknown",
                                             "tariff payee 'y' is neither a participant nor an external"] } } } })
    api.putValueFlows.mockRejectedValue(err)
    renderDesigner()
    await screen.findByTestId('vf-designer')
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    const alerts = await screen.findAllByRole('alert')
    const assets = screen.getByRole('heading', { name: 'Asset owners' }).parentElement!
    expect(within(assets).getByText(/owner 'x' is unknown/)).toBeTruthy()
    const payees = screen.getByRole('heading', { name: 'Who is paid each tariff item' }).parentElement!
    expect(within(payees).getByText(/tariff payee 'y'/)).toBeTruthy()
    expect(alerts.length).toBe(2)
  })

  it('reads a 412 as changed elsewhere and reloads', async () => {
    api.putValueFlows.mockRejectedValue(new StaleEditError('changed'))
    renderDesigner()
    await screen.findByTestId('vf-designer')
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    const stale = await screen.findByTestId('vf-stale')
    expect(stale.textContent).toContain('changed elsewhere')
    api.getValueFlows.mockResolvedValue({ value_flows: null, digest: 'd9', status: 'not_set' })
    fireEvent.click(within(stale).getByRole('button', { name: 'Reload' }))
    await waitFor(() => expect(screen.queryByTestId('vf-stale')).toBeNull())
    await waitFor(() => expect(api.getValueFlows).toHaveBeenCalledTimes(2))
  })

  it('lists every template in board words, structures then sectors, with no ids', async () => {
    renderDesigner(true)
    await screen.findByTestId('vf-designer')
    const picker = screen.getByLabelText('Party template')
    const groups = Array.from(picker.querySelectorAll('optgroup')).map(g => [
      g.label, Array.from(g.querySelectorAll('option')).map(o => o.textContent)])
    expect(groups).toEqual([
      ['Structure', ['Single owner', 'Behind-the-meter PPA', 'Landlord and tenant',
                     'DSO and developer', 'Energy hub']],
      ['Sector', ['Data centre: the site and an IT tenant',
                  'Commercial and industrial: the site and an energy service company',
                  'Independent power producer: the site and a corporate offtaker',
                  'E-mobility: the site and a site host']]])
    expect(picker.querySelectorAll('option')).toHaveLength(9)
    expect(picker.textContent).not.toMatch(/_/)
  })

  it('prices the C&I template\'s two drafts, named in board words', async () => {
    api.buildTemplate.mockResolvedValue({
      config: { template: 'c_and_i', participants: [
        { id: 'site', name: 'site', role: 'offtaker' },
        { id: 'esco', name: 'Energy service company', role: 'developer' }],
        asset_owners: [{ asset_id: 'pv', component: 'Generator', owner: 'esco' }],
        externals: ['retailer', 'tax_authority', 'om_contractor', 'Solar BV'] },
      draft_contracts: [
        { type: 'ppa', id: 'ppa_draft', kind: 'as_consumed_btm', price: null, tenor_years: 15,
          seller: 'esco', buyer: 'site', asset_ids: ['pv'] },
        { type: 'eaas', id: 'eaas_draft', provider: 'esco', customer: 'site',
          fee_eur_per_year: null, tenor_years: 15, asset_ids: ['bess'] }],
      notes: ['draft_needs:ppa_draft:price', 'draft_needs:eaas_draft:fee_eur_per_year'] })
    api.appendContracts.mockResolvedValue({} as never)
    renderDesigner(true)
    await screen.findByTestId('vf-designer')
    fireEvent.change(screen.getByLabelText('Party template'), { target: { value: 'c_and_i' } })
    fireEvent.click(screen.getByRole('button', { name: 'Build' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(
      'Template: Commercial and industrial: the site and an energy service company')).toBeTruthy()
    expect(dialog.textContent).toContain('Energy service company (developer)')
    expect(within(dialog).getByText(/^Asset owners:/).textContent).toBe(
      'Asset owners: 1 · Externals: retailer, tax authority, O&M contractor, Solar BV')
    const notes = within(dialog).queryByTestId('vf-template-notes')
    expect(notes).toBeNull()                       // its only notes are the drafts' prices
    expect(dialog.textContent).toContain('PPA')
    expect(dialog.textContent).toContain('Energy as a service')
    expect(dialog.textContent).not.toMatch(/draft_needs|_draft|eaas /)
    expect(api.buildTemplate).toHaveBeenCalledWith('c_and_i')
    const use = within(dialog).getByRole('button', { name: 'Save contracts and use' })
    act(() => {
      fireEvent.change(within(dialog).getByLabelText('price (€ per MWh)'), { target: { value: '60' } })
      fireEvent.change(within(dialog).getByLabelText('fee (€ per year)'), { target: { value: '30000' } })
    })
    await waitFor(() => expect(use.hasAttribute('disabled')).toBe(false))
    fireEvent.click(use)
    await waitFor(() => expect(api.appendContracts).toHaveBeenCalledWith([
      expect.objectContaining({ id: 'ppa_draft', price: 60 }),
      expect.objectContaining({ id: 'eaas_draft', fee_eur_per_year: 30000 })]))
  })

  it('prices a template\'s drafts before saving them, and saves nothing on cancel', async () => {
    api.buildTemplate.mockResolvedValue({
      config: { template: 'landlord_tenant', participants: [
        { id: 'landlord', name: 'landlord', role: 'landlord' }, { id: 'site', name: 'site', role: 'tenant' }] },
      draft_contracts: [{ type: 'lease', id: 'lease_draft', lessor: 'landlord', lessee: 'site',
                          annual_payment: null, tenor_years: 10, asset_ids: ['pv'] }],
      notes: ['draft_needs:lease_draft:annual_payment'] })
    api.appendContracts.mockResolvedValue({} as never)
    renderDesigner(true)
    await screen.findByTestId('vf-designer')
    fireEvent.change(screen.getByLabelText('Party template'), { target: { value: 'landlord_tenant' } })
    fireEvent.click(screen.getByRole('button', { name: 'Build' }))
    const dialog = await screen.findByRole('dialog')
    const use = within(dialog).getByRole('button', { name: 'Save contracts and use' })
    expect(use.hasAttribute('disabled')).toBe(true)              // unpriced: cannot be saved
    const payment = within(dialog).getByLabelText('annual payment (€ per year)')
    act(() => {
      fireEvent.change(payment, { target: { value: '40000' } })
      fireEvent.change(payment, { target: { value: '50000' } })
    })
    await waitFor(() => expect(use.hasAttribute('disabled')).toBe(false))
    fireEvent.click(use)
    await waitFor(() => expect(api.appendContracts).toHaveBeenCalledWith([
      expect.objectContaining({ id: 'lease_draft', annual_payment: 50000 })]))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect((screen.getByLabelText('Participant 1 id') as HTMLInputElement).value).toBe('landlord')
    expect(api.putValueFlows).not.toHaveBeenCalled()             // the user still saves
  })

  it('a rebuilt template starts with empty draft inputs (a fresh dialog per build)', async () => {
    api.buildTemplate.mockResolvedValue({
      config: { template: 'landlord_tenant', participants: [
        { id: 'landlord', name: 'landlord', role: 'landlord' }, { id: 'site', name: 'site', role: 'tenant' }] },
      draft_contracts: [{ type: 'lease', id: 'lease_draft', lessor: 'landlord', lessee: 'site',
                          annual_payment: null, tenor_years: 10, asset_ids: ['pv'] }],
      notes: [] })
    renderDesigner()
    await screen.findByTestId('vf-designer')
    fireEvent.change(screen.getByLabelText('Party template'), { target: { value: 'landlord_tenant' } })
    fireEvent.click(screen.getByRole('button', { name: 'Build' }))
    let dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('annual payment (€ per year)'), { target: { value: '50000' } })
    expect((within(dialog).getByLabelText('annual payment (€ per year)') as HTMLInputElement).value).toBe('50000')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Build' }))
    dialog = await screen.findByRole('dialog')
    expect((within(dialog).getByLabelText('annual payment (€ per year)') as HTMLInputElement).value).toBe('')
  })

  it('says what is missing without a commercial config', async () => {
    const { NoCommercialConfigError } = await import('../../api/commercial')
    api.getDesigner.mockRejectedValue(new NoCommercialConfigError('set it up'))
    renderDesigner()
    expect((await screen.findByTestId('vf-designer-unavailable')).textContent)
      .toContain('point of connection')
  })
})

describe('ParticipantsDesigner — review round 1', () => {
  it('saves after a Reload with the NEW digest and the new config (#1)', async () => {
    api.putValueFlows.mockRejectedValueOnce(new StaleEditError('changed'))
    renderDesigner()
    await screen.findByTestId('vf-designer')
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    const stale = await screen.findByTestId('vf-stale')
    api.getValueFlows.mockResolvedValue({ digest: 'd9', status: 'ok', value_flows: {
      participants: [{ id: 'site', name: 'NEW', role: 'site_owner' }] } })
    fireEvent.click(within(stale).getByRole('button', { name: 'Reload' }))
    await waitFor(() => expect((screen.getByLabelText('Participant 1 name') as HTMLInputElement).value)
      .toBe('NEW'))
    api.putValueFlows.mockResolvedValue({ value_flows: null, digest: 'd10', status: 'ok' })
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    await waitFor(() => expect(api.putValueFlows).toHaveBeenCalledTimes(2))
    expect(api.putValueFlows.mock.calls[1][1]).toBe('d9')
  })

  it('shows hub problems with no group contract and can remove the settings (#2)', async () => {
    api.getValueFlows.mockResolvedValue({ digest: 'd0', status: 'ok', value_flows: {
      participants: [{ id: 'site', name: 'site', role: 'site_owner' }],
      hub_members: [{ link: 'import', participant: 'site' }], allocation: { basis: 'energy' } } })
    api.putValueFlows.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: { problems: ['hub_members need a group contract',
                                   'an allocation key needs a group contract'] } } } }))
    renderDesigner()
    await screen.findByTestId('vf-designer')
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    const hub = await screen.findByRole('heading', { name: 'Energy hub' })
    await waitFor(() => expect(within(hub.parentElement!).getAllByRole('listitem').length).toBe(2))
    fireEvent.click(within(hub.parentElement!).getByRole('button', { name: 'Remove hub settings' }))
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Energy hub' })).toBeNull())
    // …and the problems stay visible (the fallback list).
    expect(screen.getAllByText(/need(s)? a group contract/).length).toBe(2)
  })

  it('says why when the state cannot be read (#3)', async () => {
    api.getValueFlows.mockRejectedValue(new Error('boom'))
    renderDesigner()
    expect((await screen.findByTestId('vf-designer-unavailable')).textContent)
      .toContain('could not be loaded')
  })

  it('invalidates the results after appending contracts (#4)', async () => {
    api.buildTemplate.mockResolvedValue({ config: { participants: [] },
      draft_contracts: [{ type: 'lease', id: 'l', annual_payment: null }], notes: [] })
    api.appendContracts.mockResolvedValue({} as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const spy = vi.spyOn(qc, 'invalidateQueries')
    render(<QueryClientProvider client={qc}><ParticipantsDesigner /></QueryClientProvider>)
    await screen.findByTestId('vf-designer')
    fireEvent.click(screen.getByRole('button', { name: 'Build' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('annual payment (€ per year)'), { target: { value: '1' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save contracts and use' }))
    await waitFor(() => expect(spy.mock.calls.some(([f]) =>
      JSON.stringify(f?.queryKey).includes('results'))).toBe(true))
    expect(await screen.findByText(/1 contract\(s\) saved/)).toBeTruthy()
  })

  it('shows a kind rule as the payee and can remove it (#5)', async () => {
    api.getValueFlows.mockResolvedValue({ digest: 'd0', status: 'ok', value_flows: {
      participants: [{ id: 'site', name: 'site', role: 'site_owner' }],
      tariff_payees: [{ kind: 'energy', payee: 'dso' }] } })
    renderDesigner()
    await screen.findByTestId('vf-designer')
    const select = screen.getByLabelText('Payee of energy') as HTMLSelectElement
    expect(select.options[0].textContent).toBe('dso (the energy rule)')
    fireEvent.click(screen.getByRole('button', { name: 'Remove the energy payee rule' }))
    expect((screen.getByLabelText('Payee of energy') as HTMLSelectElement).options[0].textContent)
      .toBe('retailer (default)')
  })

  it('names a stored config that does not validate, keeps the site id, dedupes externals', async () => {
    api.getValueFlows.mockResolvedValue({ digest: 'd0', status: 'value_flows_invalid',
      message: 'participants: bad', value_flows: { participants: 'x' } as never })
    renderDesigner()
    expect((await screen.findByTestId('vf-stored-invalid')).textContent).toContain('participants: bad')
    expect((screen.getByLabelText('Participant 1 id') as HTMLInputElement).readOnly).toBe(true)
    fireEvent.change(screen.getByLabelText('New external'), { target: { value: ' RETAILER ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add external' }))
    expect(screen.getAllByRole('button', { name: /Remove external/i })
      .filter(b => /retailer/i.test(b.getAttribute('aria-label') ?? '')).length).toBe(1)
  })

  it('splits the grid bill 70/30 on the party board and saves shares that sum to 1 (K4)', async () => {
    api.getValueFlows.mockResolvedValue({ digest: 'd0', status: 'ok', value_flows: {
      template: 'custom', externals: ['retailer', 'dso', 'market'],
      participants: [{ id: 'site', name: 'Landlord', role: 'site_owner' },
                     { id: 'tenant', name: 'Tenant', role: 'offtaker' }] } } as never)
    api.putValueFlows.mockResolvedValue({ value_flows: null, digest: 'd1', status: 'ok' })
    const { container } = renderDesigner()
    await screen.findByTestId('party-board-no-splits')
    const lead = within(screen.getByTestId('party-board-splits')).getByText(/The supplier is paid by/)
    expect(lead.textContent).toMatch(/^\s*The supplier is paid by \S/)   // never opens with a party name (UX 50)
    fireEvent.click(screen.getByRole('button', { name: 'Add split' }))
    const site = screen.getByLabelText('Landlord share of Energy bill (all items) (%)')
    expect((site as HTMLInputElement).value).toBe('100')
    fireEvent.change(site, { target: { value: '70' } })
    // 70 % alone: the row says what it needs and Save waits.
    expect(screen.getByTestId('split-total-bill').textContent).toBe('Sums to 70 %. Needs 100 %.')
    const save = screen.getByRole('button', { name: 'Save participants' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    expect(screen.getByTestId('vf-splits-not-ready').textContent).toBe('Each split must sum to 100 % before Save.')
    fireEvent.change(screen.getByLabelText('Tenant share of Energy bill (all items) (%)'),
                     { target: { value: '30' } })
    expect(screen.getByTestId('split-total-bill').textContent).toBe('100 %')
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await waitFor(() => expect(api.putValueFlows).toHaveBeenCalledTimes(1))
    const [cfg] = api.putValueFlows.mock.calls[0]
    expect(cfg!.splits).toEqual([{ stream: 'bill', shares: { site: 0.7, tenant: expect.closeTo(0.3, 12) } }])
    const shares = Object.values(cfg!.splits![0].shares)
    expect(shares.reduce((a, b) => a + b, 0)).toBe(1)
    expectAllButtonsNamed(container)
  })

  it('shows a split problem beside the board and removes a split', async () => {
    api.getValueFlows.mockResolvedValue({ digest: 'd0', status: 'ok', value_flows: {
      template: 'custom', externals: [], splits: [{ stream: 'bill:energy', shares: { site: 1 } }],
      participants: [{ id: 'site', name: 'Site', role: 'site_owner' }] } } as never)
    api.putValueFlows.mockRejectedValue(Object.assign(new Error('422'), { response: { status: 422,
      data: { detail: { code: 'value_flows_invalid',
                        problems: ['split of bill:energy: x is not a participant'] } } } }))
    renderDesigner()
    await screen.findByTestId('split-row-bill:energy')
    fireEvent.click(screen.getByRole('button', { name: 'Save participants' }))
    const board = screen.getByRole('heading', { name: 'Streams between parties' }).parentElement!
    // The refusal opens with the stream's label, never its key.
    expect(await within(board).findByText('Energy bill: energy import: x is not a party on this board.'))
      .toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Energy bill: energy import split' }))
    expect(screen.queryByTestId('split-row-bill:energy')).toBeNull()
  })
})
