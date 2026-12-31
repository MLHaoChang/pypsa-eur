// Economics in Expert, E1 (plan 2026-10-14-economics-in-expert.md): the
// ECONOMICS step opens one panel. Basis holds the rates (the solver config's,
// the query Solver Settings reads) and IC's finance inputs, embedded as they
// are; Asset costs lists what every asset costs and opens its card.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import type { AssetCostsPayload, ProvenanceEntry } from '../../api/assetSchema'

vi.mock('../results/investment/FinanceInputsEditor', () => ({
  default: () => <div data-testid="ic-finance-inputs" />,
}))
// IC's editors, mounted as they are (E0): stubs that show what the panel passes.
vi.mock('../results/investment/TariffSection', () => ({ default: () => <div data-testid="ic-tariff" /> }))
vi.mock('../results/investment/ContractsEditor', () => ({ default: () => <div data-testid="ic-contracts" /> }))
vi.mock('../commercial/ParticipantsDesigner', () => ({ default: () => <div data-testid="ic-participants" /> }))
const getCommercial = vi.hoisted(() => vi.fn())
vi.mock('../../api/commercial', async (orig) => {
  const actual = await orig<typeof import('../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi, getCommercial } }
})
const costs = vi.hoisted(() => vi.fn())
vi.mock('../../api/assetSchema', async (orig) => {
  const actual = await orig<typeof import('../../api/assetSchema')>()
  return { ...actual, assetSchemaApi: { ...actual.assetSchemaApi, costs } }
})
const update = vi.hoisted(() => vi.fn(async (c: unknown) => c))
vi.mock('../../api/simulation', async (orig) => {
  const actual = await orig<typeof import('../../api/simulation')>()
  return {
    ...actual,
    simulationApi: { ...actual.simulationApi, getSolverConfig: vi.fn(async () => ({})), updateSolverConfig: update },
  }
})

import EconomicsPanel from './EconomicsPanel'
import { applyUiNavigate } from '../../components/uiNavigate'
import { RATE_WORDS } from './rateWords'

const STAMP: ProvenanceEntry = { status: 'customised', source: null, source_year: null, currency_year: null,
  range: null, illustrative: false }
const base = { carrier: '', size_column: 'p_nom', size: 10, extendable: false, fom_cost: null, provenance: {} }
const PAYLOAD: AssetCostsPayload = {
  discount_rate: 0.07,
  assets: [
    { ...base, component: 'StorageUnit', name: 'bat', basis: 'EUR/MW', upfront_per_unit: 950_000,
      upfront_total: 9.5e6, capital_cost: 104_000,
      parts: [
        { name: 'power', upfront_per_unit: 150_000, lifetime: 15, fom_share: 0.01, derived_from_capital_cost: false },
        { name: 'energy', upfront_per_unit: 800_000, lifetime: 15, fom_share: 0.02, derived_from_capital_cost: false },
      ] },
    { ...base, component: 'Generator', name: 'legacy', basis: 'EUR/MW', upfront_per_unit: 993_000,
      upfront_total: 9.93e6, capital_cost: 80_000, provenance: { overnight_cost: STAMP },
      parts: [{ name: 'investment', upfront_per_unit: 993_000, lifetime: 30, fom_share: null,
                derived_from_capital_cost: true }] },
    { ...base, component: 'Line', name: 'ab', basis: 'EUR/MVA', size_column: 's_nom', upfront_per_unit: 20_000,
      upfront_total: 2e6, capital_cost: 1500,
      parts: [{ name: 'per_km', upfront_per_unit: 20_000, lifetime: null, fom_share: 0.02,
                derived_from_capital_cost: false }] },
    { ...base, component: 'Generator', name: 'free', basis: 'EUR/MW', upfront_per_unit: null, upfront_total: null,
      capital_cost: 0, parts: [] },
  ],
}

function renderPanel(cfg: Record<string, unknown> = {
  discount_rate: 0.07, inflation_rate: 0, default_lifetime: 25, co2_price: 40, co2_price_per_period: { '2030': 60 },
}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(nk('Demo', 'solverConfig'), cfg)
  render(<QueryClientProvider client={qc}><EconomicsPanel /></QueryClientProvider>)
}

/** Section 7's block 7d, where the LP discount rate sits beside the finance inputs. */
function renderFinance(cfg?: Record<string, unknown>) {
  renderPanel(cfg)
  fireEvent.click(screen.getByRole('tab', { name: 'Finance' }))
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: 'economics', selectedComponent: null })
  costs.mockResolvedValue(PAYLOAD)
  getCommercial.mockResolvedValue({})
})
afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ currentProject: null, activeSlidePanel: null }) })

describe('the Finance tab (7d)', () => {
  it('embeds IC’s finance inputs beside the rates', () => {
    renderFinance()
    expect(screen.getByTestId('ic-finance-inputs')).toBeTruthy()
    expect((screen.getByLabelText(RATE_WORDS.lp) as HTMLInputElement).value).toBe('7')
  })

  it('saves only the two rates, as shares, through the solver config', async () => {
    renderFinance({ discount_rate: 0.07, inflation_rate: 0.02, solver_name: 'highs' })
    fireEvent.change(screen.getByLabelText(RATE_WORDS.lp), { target: { value: '5.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save rates' }))
    await waitFor(() => expect(update).toHaveBeenCalled())
    const sent = update.mock.calls[0][0] as Record<string, number>
    expect(Object.keys(sent).sort()).toEqual(['discount_rate', 'inflation_rate'])
    expect(sent.discount_rate).toBeCloseTo(0.055, 12)
    expect(sent.inflation_rate).toBeCloseTo(0.02, 12)
  })

  it('offers the real rate only to a project whose annuities leave the inflation out, and sends only that', async () => {
    renderFinance({ discount_rate: 0.07, inflation_rate: 0.02, annuity_rate_basis: 'real' })
    expect(screen.queryByTestId('economics-rates-nominal')).toBeNull()
    expect(screen.getByTestId('economics-rates').textContent).toContain('Sizing takes the inflation rate out')
    cleanup()
    renderFinance({ discount_rate: 0.07, inflation_rate: 0, annuity_rate_basis: 'nominal' })
    expect(screen.queryByTestId('economics-rates-nominal')).toBeNull()
    cleanup()
    renderFinance({ discount_rate: 0.07, inflation_rate: 0.02, annuity_rate_basis: 'nominal' })
    expect(screen.getByTestId('economics-rates-nominal').textContent)
      .toContain('so the yearly cost of each investment comes out higher than with the new way')
    // The help says what this project does, like the note under it.
    const help = screen.getByTestId('economics-rates').textContent!
    expect(help).toContain('This project sizes with this rate as it is, see the note below.')
    expect(help).toContain('Used only for the weight of each investment period, see the note below.')
    expect(help).toContain('Sizing uses 7.00 %.')
    expect(help).not.toContain('Sizing takes the inflation rate out')
    expect(help).not.toContain('Takes price rises out')
    fireEvent.click(screen.getByRole('button', { name: 'Take inflation out of the yearly costs' }))
    await waitFor(() => expect(update).toHaveBeenCalledWith({ annuity_rate_basis: 'real' }))
  })

  it('shows the rate the sizing uses for the values in the form', () => {
    renderFinance({ discount_rate: 0.07, inflation_rate: 0.02 })
    const rates = screen.getByTestId('economics-rates')
    expect(rates.textContent).toContain('Sizing uses 4.90 %.')
    fireEvent.change(screen.getByLabelText(`${RATE_WORDS.inflationLp} (%)`), { target: { value: '0' } })
    expect(rates.textContent).toContain('Sizing uses 7.00 %.')
    fireEvent.change(screen.getByLabelText(`${RATE_WORDS.inflationLp} (%)`), { target: { value: '9' } })
    expect(rates.textContent).not.toContain('Sizing uses')
  })

  it('says why the server refused a rate', async () => {
    update.mockRejectedValueOnce({ response: { data: { detail: { message: 'Refused: no usable real rate. Nothing was changed.' } } } })
    renderFinance({ discount_rate: 0.07, inflation_rate: 0.02 })
    fireEvent.change(screen.getByLabelText(`${RATE_WORDS.inflationLp} (%)`), { target: { value: '9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save rates' }))
    expect((await screen.findByRole('alert')).textContent).toContain('no usable real rate')
  })

  it('cannot save an unchanged or empty rate', () => {
    renderFinance()
    const save = screen.getByRole('button', { name: 'Save rates' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(RATE_WORDS.lp), { target: { value: '' } })
    expect(save.disabled).toBe(true)
  })
})

describe('the Asset costs tab', () => {
  async function openTab() {
    renderPanel()
    fireEvent.click(screen.getByRole('tab', { name: 'Asset costs' }))
    await screen.findByTestId('asset-cost-StorageUnit-bat')
  }

  it('shows a battery’s two parts per kW, as on its card', async () => {
    await openTab()
    const row = screen.getByTestId('asset-cost-StorageUnit-bat')
    expect(row.textContent).toContain('power 150 + energy 800 €/kW')
    expect(row.textContent).toContain('104 €/kW/yr')
  })

  it('keeps branch money per MVA and marks a lifetime of its own kind: none means the project default', async () => {
    await openTab()
    const row = screen.getByTestId('asset-cost-Line-ab')
    expect(row.textContent).toContain('20,000')
    expect(row.textContent).toContain('€/MVA')
    expect(row.textContent).toContain('25 y (default)')
  })

  it('flags a cost back-calculated from a typed capital cost, with its provenance chip', async () => {
    await openTab()
    const row = screen.getByTestId('asset-cost-Generator-legacy')
    expect(within(row).getByText('from capital cost')).toBeTruthy()
    expect(screen.getByTestId('asset-cost-prov-Generator-legacy').getAttribute('data-status')).toBe('customised')
    expect(screen.queryByTestId('asset-cost-prov-StorageUnit-bat')).toBeNull()      // nothing recorded, no chip
  })

  it('says which assets are not priced', async () => {
    await openTab()
    expect(screen.getByTestId('asset-cost-Generator-free').textContent).toContain('not priced')
    expect(screen.getByText(/1 not priced/)).toBeTruthy()
  })

  it('a row opens the asset’s card: the panel closes and the asset is selected', async () => {
    await openTab()
    fireEvent.click(screen.getByTestId('asset-cost-StorageUnit-bat'))
    expect(useUIStore.getState().activeSlidePanel).toBeNull()
    expect(useUIStore.getState().selectedComponent).toEqual({ type: 'StorageUnit', name: 'bat' })
  })
})

describe('navigation', () => {
  it.each(['Economics', 'economics'])('the assistant’s ui_open_panel %s opens the panel', (id) => {
    useUIStore.setState({ activeSlidePanel: null })
    applyUiNavigate({ kind: 'navigate', panel_id: id })
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
  })
})

describe('E2: the site connection and IC’s editors', () => {
  it('a project with no site connection gets "not set" and a link to Connection & grid, not a form', async () => {
    getCommercial.mockResolvedValue({})
    useUIStore.setState({ uiMode: 'expert' })
    renderPanel()
    const line = await screen.findByTestId('site-connection-summary')
    expect(line.textContent).toMatch(/not set/)
    expect(screen.queryByTestId('site-connection-form')).toBeNull()
    fireEvent.click(within(line).getByRole('button', { name: 'Edit in Connection & grid ›' }))
    expect(useUIStore.getState().activeSection).toBe('connection')
    expect(useUIStore.getState().activeSlidePanel).toBe('campusElectrical')
  })

  it('a project with one gets its summary line', async () => {
    getCommercial.mockResolvedValue({ poc_link: 'grid_import', export_link: 'grid_export', timezone: 'UTC' })
    renderPanel()
    const line = await screen.findByTestId('site-connection-summary')
    expect(line.textContent).toMatch(/imports through grid_import, exports through grid_export, site time UTC/)
  })

  it('has one tab per section-7 block, then Asset costs, and opens on 7a', () => {
    renderPanel()
    expect(screen.getAllByRole('tab').map(t => t.textContent)).toEqual(
      ['Prices & tariffs', 'Contracts & PPAs', 'Markets & value streams', 'Finance', 'Parties', 'Asset costs'])
    expect(screen.getByRole('tab', { name: 'Prices & tariffs' }).getAttribute('aria-selected')).toBe('true')
  })

  it.each([
    ['Prices & tariffs', 'ic-tariff'], ['Contracts & PPAs', 'ic-contracts'],
    ['Finance', 'ic-finance-inputs'], ['Parties', 'ic-participants'],
  ])('the %s tab mounts its editor', (tab, id) => {
    renderPanel()
    fireEvent.click(screen.getByRole('tab', { name: tab }))
    expect(screen.getByTestId(id)).toBeTruthy()
  })

  it('opens on the block another page asks for', () => {
    useUIStore.setState({ economicsTabRequest: 'parties' })
    renderPanel()
    expect(screen.getByRole('tab', { name: 'Parties' }).getAttribute('aria-selected')).toBe('true')
    expect(useUIStore.getState().economicsTabRequest).toBeNull()
  })

  it('has no Library tab: the commercial library is one page, opened from a link', () => {
    renderPanel()
    expect(screen.queryByRole('tab', { name: 'Library' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open the commercial library' }))
    expect(useUIStore.getState().activeSlidePanel).toBe('library')
  })
})

describe('the solve assumptions on the Finance tab', () => {
  it('shows the default lifetime and CO₂ price read-only, each linking to Solver Settings', async () => {
    renderFinance()
    const life = await screen.findByTestId('economics-default-lifetime')
    expect(life.textContent).toContain('25 years')
    const co2 = screen.getByTestId('economics-co2-price')
    expect(co2.textContent).toContain('€\u00a040/tCO₂')
    expect(co2.textContent).toContain('Per-period overrides: 1')
    expect(within(life).queryByRole('textbox')).toBeNull()
    fireEvent.click(within(co2).getByRole('button', { name: /Edit in Scenarios & optimisation/ }))
    expect(useUIStore.getState().solverBlockRequest).toBe('economic')
    expect(useUIStore.getState().activeSlidePanel).toBe('simparams')
  })
})
