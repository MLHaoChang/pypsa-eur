// The party board's offsite PPA cards (SCU04 K7b): the two cards in the board's
// words and money, "not set" and "not on the party board" in warn tone, loading and
// an error with a retry (never an empty board), and one link per card to 7b with Back.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { commercialApi } from '../../api/commercial'
import { OPEN_CONTRACT, onOpenContractRequest } from '../results/investment/contractModel'
import { expectAllButtonsNamed } from '../../test-utils/accessibleName'
import OffsitePpas from './OffsitePpas'

vi.mock('../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi, getCommercial: vi.fn() } }
})
vi.mock('../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi,
    getFinance: vi.fn().mockResolvedValue({ finance: { currency: 'EUR' }, digest: 'f1', status: 'ok' }) } }
})
const api = vi.mocked(commercialApi)

const REF = { id: 'de_day_ahead', version: 2, hash: 'a'.repeat(64), source: 't' }
const VIRTUAL = { type: 'ppa', id: 'vppa_1', kind: 'pay_as_produced', settlement: 'financial', price: 50,
                  tenor_years: 10, seller: 'Wind Far BV', buyer: 'site', asset_ids: ['wind'],
                  reference_price: REF, suspend_on_negative_price: true }
const SLEEVED = { type: 'ppa', id: 'sleeved_1', kind: 'sleeved', price: 55, tenor_years: 10,
                  seller: 'Wind Far BV', buyer: 'site', asset_ids: ['wind'],
                  sleeving_fee_eur_per_mwh: 3, sleeving_party: 'Retailer' }
const ONSITE = { type: 'ppa', id: 'ppa_1', kind: 'pay_as_produced', price: 60, tenor_years: 10,
                 seller: 'Wind Far BV', buyer: 'site', asset_ids: ['pv'] }
const CFD = { type: 'cfd', id: 'cfd_1', strike: 70, tenor_years: 15, asset_ids: ['pv'] }
const PARTICIPANTS = [{ id: 'site', name: 'Main site' }]
const EXTERNALS = ['Wind Far BV', 'Retailer']

function show(contracts: unknown[] | null, { dirty = false, externals = EXTERNALS } = {}) {
  api.getCommercial.mockResolvedValue(contracts === null ? null : { poc_link: 'import', contracts } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>
    <OffsitePpas participants={PARTICIPANTS} externals={externals} dirty={dirty} />
  </QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided', flowReturn: null })
  OPEN_CONTRACT.clear()
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('OffsitePpas', () => {
  it('shows a financial and a sleeved PPA, and no card for an on-site PPA or a CfD', async () => {
    const { container } = show([ONSITE, VIRTUAL, CFD, SLEEVED])
    const fin = await screen.findByTestId('offsite-card-vppa_1')
    expect(screen.queryByTestId('offsite-card-ppa_1')).toBeNull()
    expect(screen.queryByTestId('offsite-card-cfd_1')).toBeNull()
    expect(within(fin).getByRole('heading').textContent).toBe('Financial PPA · vppa_1')
    expect(fin.textContent).toContain('SellerWind Far BV')
    expect(fin.textContent).toContain('BuyerMain site')
    await waitFor(() => expect(fin.textContent).toContain('Price€ 50 per MWh'))
    expect(fin.textContent).toContain('Reference price seriesDe day ahead (version 2)')
    expect(fin.textContent).toContain('Settles the difference each interval on the covered output')
    expect(fin.textContent).toContain('Not paid in intervals with a negative reference price.')
    expect(within(fin).getByTestId('offsite-no-flow').textContent)
      .toBe('No energy flows under it: it is not in the Energy flow chart.')
    const sl = screen.getByTestId('offsite-card-sleeved_1')
    expect(within(sl).getByRole('heading').textContent).toBe('Sleeved PPA · sleeved_1')
    expect(sl.textContent).toContain('Sleeving partyRetailer')
    expect(sl.textContent).toContain('Sleeving fee€ 3 per MWh')
    expect(within(sl).queryByTestId('offsite-no-flow')).toBeNull()
    // No ids or enums in the visible text beyond the contract's own name.
    for (const word of ['pay_as_produced', 'financial)', 'de_day_ahead', 'sleeving_party']) {
      expect(container.textContent).not.toContain(word)
    }
    expectAllButtonsNamed(container)
  })

  it('says a baseload PPA settles on its fixed shape, with no negative-price clause', async () => {
    show([{ type: 'ppa', id: 'base_1', kind: 'baseload', price: 48, tenor_years: 10, seller: 'Wind Far BV',
            buyer: 'site', asset_ids: ['wind'], baseload_mw: 3, reference_price: REF }])
    const card = await screen.findByTestId('offsite-card-base_1')
    expect(card.textContent).toContain('Baseload3 MW')
    expect(card.textContent).toContain('on the fixed baseload, not on the output')
    expect(card.textContent).not.toContain('negative reference price')
  })

  it('shows every missing value as "not set" and an unknown party as not on the board, in warn tone', async () => {
    show([{ ...VIRTUAL, price: null, reference_price: null, seller: 'Gone GmbH' },
          { ...SLEEVED, sleeving_fee_eur_per_mwh: null, sleeving_party: null }])
    const fin = await screen.findByTestId('offsite-card-vppa_1')
    const sl = screen.getByTestId('offsite-card-sleeved_1')
    expect(within(fin).getAllByTestId('offsite-not-set')).toHaveLength(2)     // price, reference
    expect(within(sl).getAllByTestId('offsite-not-set')).toHaveLength(2)      // party, fee: never 0
    expect(sl.textContent).not.toMatch(/€\s?0 per MWh/)
    const chip = within(fin).getByTestId('offsite-not-on-board')
    expect(chip.textContent).toBe('not on the party board')
    expect(chip.className).toContain('text-warn')
    for (const el of screen.getAllByTestId('offsite-not-set')) expect(el.className).toContain('text-warn')
  })

  it('reads as loading, then as an error with a retry: never as no offsite PPA', async () => {
    api.getCommercial.mockReturnValueOnce(new Promise(() => {}) as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = render(<QueryClientProvider client={qc}>
      <OffsitePpas participants={PARTICIPANTS} externals={EXTERNALS} dirty={false} /></QueryClientProvider>)
    expect(screen.getByTestId('offsite-loading')).toBeTruthy()
    expect(screen.queryByTestId('offsite-empty')).toBeNull()
    view.unmount()
    api.getCommercial.mockRejectedValueOnce(new Error('500'))
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OffsitePpas participants={PARTICIPANTS} externals={EXTERNALS} dirty={false} /></QueryClientProvider>)
    const err = await screen.findByTestId('offsite-unread')
    expect(screen.queryByTestId('offsite-empty')).toBeNull()
    api.getCommercial.mockResolvedValueOnce({ poc_link: 'import', contracts: [VIRTUAL] } as never)
    fireEvent.click(within(err).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('offsite-card-vppa_1')).toBeTruthy()
  })

  it('with none, links to Contracts & PPAs, with Back to the board', async () => {
    show([ONSITE])
    const empty = await screen.findByTestId('offsite-empty')
    expect(empty.textContent).toBe('No offsite PPA. Add a financial or sleeved PPA in Contracts & PPAs ›.')
    fireEvent.click(within(empty).getByRole('button', { name: 'Contracts & PPAs ›' }))
    expect(useUIStore.getState().flowReturn).not.toBeNull()
    expect(OPEN_CONTRACT.size).toBe(0)
  })

  it('"Edit in Contracts & PPAs" opens that contract in 7b, Guided and Expert, with Back', async () => {
    const heard: string[] = []
    const off = onOpenContractRequest((p, id) => heard.push(`${p}:${id}`))
    show([VIRTUAL, SLEEVED])
    const card = await screen.findByTestId('offsite-card-sleeved_1')
    expect(within(card).getAllByRole('button')).toHaveLength(1)               // one link per card
    fireEvent.click(within(card).getByRole('button', { name: 'Edit in Contracts & PPAs ›' }))
    expect(heard).toEqual(['Demo:sleeved_1'])
    expect(useUIStore.getState().flowReturn?.mode).toBe('guided')
    useUIStore.setState({ uiMode: 'expert', flowReturn: null })
    fireEvent.click(within(screen.getByTestId('offsite-card-vppa_1'))
      .getByRole('button', { name: 'Edit in Contracts & PPAs ›' }))
    const ui = useUIStore.getState()
    expect(OPEN_CONTRACT.get('Demo')).toBe('vppa_1')
    expect(ui.economicsTabRequest).toBe('contracts')
    expect(ui.flowReturn?.economicsBack).toBe('parties')
    off()
  })

  it('with unsaved board edits, the jump waits for Save or Discard', async () => {
    show([VIRTUAL], { dirty: true })
    const card = await screen.findByTestId('offsite-card-vppa_1')
    expect(within(card).queryByRole('button')).toBeNull()
    expect(card.textContent).toContain('Save or discard the party changes first, then open it.')
  })
})
