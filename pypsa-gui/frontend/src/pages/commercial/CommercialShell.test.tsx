// Section 7's shell (commercial-finance.md §2, §2.0 and §4; K1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import type { CommercialConfig, FinanceState, ValueFlowsState } from '../../api/types'
import {
  CommercialBlockBody, CommercialShellGuided, contractsRows, financeRows, partiesRows, pricesRows,
} from './CommercialShell'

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
  poc_link: 'grid', export_price_ref: { id: 'da_export', version: 2, hash: 'h', source: 'lib' },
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
    participants: [{ id: 'ipp', name: 'IPP Co', role: 'asset_owner' }],
    asset_owners: [{ asset_id: 'pv', component: 'Generator', owner: 'ipp' }],
    export_revenue_to: 'asset_owner',
  } as never,
}

function renderWith(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  // The keys the editors read: the summary must show the value they edit.
  qc.setQueryData(nk('Demo', 'commercial', 'config'), CFG)
  qc.setQueryData(nk('Demo', 'simulation', 'finance'), FIN)
  qc.setQueryData(nk('Demo', 'value_flows', 'state'), VF)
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
  it('7a: tariff, energy rate per TOU band, demand and capacity charges, export price', () => {
    renderWith(<CommercialShellGuided />)
    expect(value('prices', 'Import tariff')).toBe('Grid TOU')
    expect(value('prices', 'Energy rate')).toBe('peak 0.3 EUR/kWh · off 0.1 EUR/kWh')
    expect(value('prices', 'Demand charge')).toBe('12 EUR/kW·month')
    expect(value('prices', 'Capacity charge')).toBe('none')
    expect(value('prices', 'Export price')).toMatch(/version 2/)
  })

  it('7b, 7d and 7e', () => {
    renderWith(<CommercialShellGuided />)
    expect(value('contracts', 'PPA wind')).toBe('price 55 · changes dispatch · 10 years')
    expect(value('finance', 'WACC for the investment case')).toBe('7 %')
    expect(value('finance', 'Inflation')).toBe('2 %')
    expect(value('finance', 'Analysis years')).toBe('20')
    expect(value('finance', 'Debt share')).toBe('60 %')
    expect(value('parties', 'Owner of pv')).toBe('IPP Co')
    expect(value('parties', 'Export revenue goes to')).toBe('the asset owner')
  })

  it('says "not set" for what is missing, never a made-up value', () => {
    expect(pricesRows(null).map(r => r.value)).toEqual(['not set', 'none', 'none', 'none', 'not set'])
    expect(contractsRows(null)).toEqual([{ label: 'Contracts', value: 'none' }])
    expect(financeRows(null).map(r => r.value)).toEqual(['not set', 'not set', 'not set', 'no debt'])
    expect(partiesRows(null).map(r => r.value)).toEqual(['not set', 'not set'])
  })
})

describe('the split rule (§2.0): with the Commercial group off', () => {
  it.each([
    ['prices', ['ic-tariff', 'site-connection']],
    ['contracts', ['ic-contracts']],
    ['markets', ['ic-market-pack']],
    ['finance', ['economics-rates', 'economics-solve']],
  ])('%s keeps what the optimisation reads', (block, ids) => {
    scope.on = false
    renderWith(<CommercialBlockBody id={block as never} />)
    for (const id of ids) expect(screen.getByTestId(id)).toBeTruthy()
  })

  it.each([
    ['finance', 'ic-finance-inputs'],
    ['parties', 'ic-participants'],
  ])('%s collapses its commercial part to "Outside scope"', (block, id) => {
    scope.on = false
    renderWith(<CommercialBlockBody id={block as never} />)
    expect(screen.queryByTestId(id)).toBeNull()
    expect(screen.getByTestId(`commercial-${block}-scope`).textContent).toMatch(/Outside scope/)
  })

  it('with the group on, both parts show', () => {
    renderWith(<CommercialBlockBody id="finance" />)
    expect(screen.getByTestId('economics-rates')).toBeTruthy()
    expect(screen.getByTestId('ic-finance-inputs')).toBeTruthy()
  })
})
