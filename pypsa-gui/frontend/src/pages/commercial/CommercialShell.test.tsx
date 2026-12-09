// Section 7's shell (commercial-finance.md §2, §2.0 and §4; K1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import type { CommercialConfig, FinanceState, ValueFlowsState } from '../../api/types'
import {
  CommercialBlockBody, CommercialShellGuided, EDITOR_FIELDS, contractsRows, financeRows, followsGroup, partiesRows,
  pricesRows,
} from './CommercialShell'
import FIELD_TAGS from './fieldTags.generated.json'

vi.mock('../results/investment/TariffSection', () => ({ default: () => <div data-testid="ic-tariff" /> }))
vi.mock('../results/investment/ContractsEditor', () => ({ default: () => <div data-testid="ic-contracts" /> }))
vi.mock('../results/investment/FinanceInputsEditor', () => ({ default: () => <div data-testid="ic-finance-inputs" /> }))
vi.mock('../results/investment/MarketPackCard', () => ({ default: () => <div data-testid="ic-market-pack" /> }))
vi.mock('./ParticipantsDesigner', () => ({ default: () => <div data-testid="ic-participants" /> }))
vi.mock('../economics/RatesForm', () => ({ default: () => <div data-testid="economics-rates" /> }))
vi.mock('../economics/SolveAssumptionsSummary', () => ({ default: () => <div data-testid="economics-solve" /> }))
vi.mock('../economics/SiteConnectionLink', () => ({ SiteConnectionSummary: () => <div data-testid="site-connection" /> }))
vi.mock('../../components/flowScope/ScopeCards', async (orig) => ({
  ...(await orig<typeof import('../../components/flowScope/ScopeCards')>()),
  AddCardToScope: () => <span>Add Commercial</span>,
}))
const scope = vi.hoisted(() => ({ on: true }))
vi.mock('../../components/flowScope/useFlowScope', () => ({
  useInScope: () => scope.on,
  useFlowScope: () => ({ scope: null, registry: null, isSuccess: true }),
}))

const CFG = {
  poc_link: 'grid', site_party: 'ipp', export_price_ref: { id: 'da_export', version: 2, hash: 'h', source: 'lib' },
  import_tariff: {
    id: 't1', name: 'Grid TOU', jurisdiction: 'DE', currency: 'EUR', items: [
      { id: 'e', kind: 'energy', unit: 'per_kwh', periods: [{ name: 'peak', rate: 0.3 }, { name: 'off', rate: 0.1 }] },
      { id: 'd', kind: 'demand', unit: 'per_kw_month', periods: [{ name: 'all', rate: 12 }] },
      { id: 'f', kind: 'fixed', unit: 'per_month', periods: [{ name: 'all', rate: 50 }] },
    ],
  },
  contracts: [{ type: 'ppa', id: 'wind', kind: 'pay_as_produced', price: 55, tenor_years: 10, changes_dispatch: true }],
} as unknown as CommercialConfig
const FIN: FinanceState = {
  finance: { wacc_nominal: 0.07, inflation: 0.02, analysis_years: 20,
             debt: [{ kind: 'term_loan', gearing: 0.6, rate: 0.05, tenor_years: 15 }] } as never,
  digest: 'd', status: 'ok',
}
const VF: ValueFlowsState = {
  status: 'ok', digest: 'v', value_flows: {
    participants: [{ id: 'ipp', name: 'IPP Co', role: 'asset_owner' }, { id: 'inv', name: 'Investor B', role: 'investor' }],
    asset_owners: [{ asset_id: 'pv', component: 'Generator', owner: 'inv' }],
    export_revenue_to: 'site_party',
  } as never,
}

function renderWith(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  // The keys the editors read: the summary must show the value they edit.
  qc.setQueryData(nk('Demo', 'commercial', 'config'), CFG)
  qc.setQueryData(nk('Demo', 'simulation', 'finance'), FIN)
  qc.setQueryData(nk('Demo', 'value_flows', 'state'), VF)
  qc.setQueryData(nk('Demo', 'solverConfig'), { discount_rate: 0.055 })
  render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

beforeEach(() => { scope.on = true; useUIStore.setState({ currentProject: 'Demo' }) })
afterEach(() => { cleanup(); useUIStore.setState({ currentProject: null }) })

const value = (block: string, label: string) => {
  const dl = screen.getByTestId(`commercial-key-${block}`)
  const dt = within(dl).getByText(label)
  return dt.nextElementSibling?.textContent
}

describe('Guided key parameters (§4) read the editors’ own queries', () => {
  it('7a: the tariff, its energy rate per TOU band, its demand and capacity charges', () => {
    renderWith(<CommercialShellGuided />)
    expect(value('prices', 'Import tariff')).toBe('Grid TOU')
    expect(value('prices', 'Energy rate')).toBe('peak 0.3 EUR/kWh · off 0.1 EUR/kWh')
    expect(value('prices', 'Demand and capacity charges')).toBe('12 EUR/kW·month')
  })

  it('names each item when a block has several of one kind', () => {
    const two = { import_tariff: { id: 't', name: 'T', items: [
      { id: 'day', kind: 'energy', unit: 'per_kwh', periods: [{ name: 'all', rate: 0.02 }] },
      { id: 'levy', kind: 'energy', unit: 'per_kwh', periods: [{ name: 'all', rate: 0.01 }] },
    ] } } as unknown as CommercialConfig
    expect(pricesRows(two)[1].value).toBe('day 0.02 /kWh · levy 0.01 /kWh')
  })

  it('7b, 7c, 7d and 7e', () => {
    renderWith(<CommercialShellGuided />)
    expect(value('contracts', 'PPA wind')).toBe('price 55 · changes dispatch · 10 years')
    expect(value('markets', 'Export price')).toMatch(/version 2/)
    expect(value('markets', 'Wholesale import price')).toBe('Not set')
    // The two rates side by side, each in its editor's unit: RatesForm in %,
    // FinanceInputsEditor as a share.
    expect(value('finance', 'Discount rate for the optimisation (annuity)')).toMatch(/^5\.5 %Annualises/)
    expect(value('finance', 'WACC for the investment case')).toMatch(/^0\.07Discounts/)
    expect(value('finance', 'Analysis years')).toBe('20')
    expect(value('parties', 'Asset owners')).toBe('pv: Investor B')
    expect(value('parties', 'Export revenue goes to')).toBe('The site party, IPP Co')
  })

  it('shows at most three key values per block', () => {
    renderWith(<CommercialShellGuided />)
    for (const id of ['prices', 'contracts', 'markets', 'finance', 'parties']) {
      expect(screen.getByTestId(`commercial-key-${id}`).querySelectorAll('dt').length).toBeLessThanOrEqual(3)
    }
    const many = { contracts: ['a', 'b', 'c', 'd'].map(id => ({ type: 'dr', id })) } as unknown as CommercialConfig
    expect(contractsRows(many).map(r => r.label)).toEqual(['Demand response a', 'Demand response b', 'More contracts'])
    expect(contractsRows(many)[2].value).toBe('2')
  })

  it('says "Not set" for what is missing, never a made-up value', () => {
    expect(pricesRows(null).map(r => r.value)).toEqual(['Not set', 'None', 'None'])
    expect(contractsRows(null)).toEqual([{ label: 'Contracts', value: 'None' }])
    expect(financeRows(null, null).map(r => r.value)).toEqual(['Not set', 'Not set', 'Not set'])
    expect(partiesRows(null, null).map(r => r.value)).toEqual(['Not set', 'Not set'])
  })
})

describe('the collapse rule reads the backend tags', () => {
  it('an editor follows the group only when every field it writes is commercial', () => {
    expect(followsGroup(EDITOR_FIELDS.parties)).toBe(true)
    expect(followsGroup(EDITOR_FIELDS.rates)).toBe(false)
    // The finance editor holds the project currency, which the binding reads.
    expect(FIELD_TAGS.FinanceInputs.currency.cls).toBe('lp_input')
    expect(followsGroup(EDITOR_FIELDS.finance)).toBe(false)
    expect(followsGroup([['FinanceInputs', 'wacc_nominal']])).toBe(true)
  })

  it('every editor field is a tagged field', () => {
    for (const fields of Object.values(EDITOR_FIELDS)) {
      for (const [m, f] of fields) expect((FIELD_TAGS[m] as Record<string, unknown>)[f]).toBeTruthy()
    }
  })
})

describe('the split rule (§2.0): with the Commercial group off', () => {
  it.each([
    ['prices', ['ic-tariff', 'site-connection']],
    ['contracts', ['ic-contracts']],
    ['markets', ['ic-market-pack']],
    ['finance', ['economics-rates', 'economics-solve', 'ic-finance-inputs']],
  ])('%s keeps what the optimisation reads', (block, ids) => {
    scope.on = false
    renderWith(<CommercialBlockBody id={block as never} />)
    for (const id of ids) expect(screen.getByTestId(id)).toBeTruthy()
  })

  it('parties collapse to "Outside scope"', () => {
    scope.on = false
    renderWith(<CommercialBlockBody id="parties" />)
    expect(screen.queryByTestId('ic-participants')).toBeNull()
    expect(screen.getByTestId('commercial-parties-scope').textContent).toMatch(/Outside scope/)
  })

  it('in Guided the block heading and key values stay when its editor collapses', () => {
    scope.on = false
    renderWith(<CommercialShellGuided />)
    const block = screen.getByTestId('commercial-block-parties')
    expect(within(block).getByRole('heading', { name: 'Parties' })).toBeTruthy()
    expect(within(block).getByTestId('commercial-parties-scope')).toBeTruthy()
  })

  it('with the group on, the parties designer shows', () => {
    renderWith(<CommercialBlockBody id="parties" />)
    expect(screen.getByTestId('ic-participants')).toBeTruthy()
  })
})
