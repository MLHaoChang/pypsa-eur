// Contracts & revenue: per contract line the volume, the settled price (amount over volume) and the
// amount, the CFE score when the run has one, and the empty state.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { BillingPayload, CfeScorePayload } from '../../api/commercial'
import { CFE_LABEL, ContractsTable, STREAM_LABEL, settledPrice } from './ContractsRevenueTab'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

vi.mock('./openPanel', () => ({ openPanel: vi.fn() }))

const payload = (lines: BillingPayload['contracts']['lines']): BillingPayload => ({
  summary: {}, flags: [], contracts: { lines, flags: [], retail: {} },
  gap_summary: { gates: [], periods: {} }, per_period: {}, gap: {}, provenance: {} })
const line = (o: Partial<BillingPayload['contracts']['lines'][number]>) => ({
  period: null, contract_id: 'ppa1', payer: 'site', payee: 'Solar BV', value_stream: 'ppa_energy',
  quantity_mwh: 200, amount: 2000, flags: [], ...o })
const CFE: CfeScorePayload = { per_period: { _: { score: 0.625 } }, flags: [], notes: [], clean_carriers: [],
  site_buses: [], site_loads: [], onsite_clean_generators: [] }

afterEach(() => cleanup())

describe('ContractsTable', () => {
  it('says to solve again for a contract the last solve charged on the whole output', () => {
    render(<ContractsTable currency="EUR" cfe={null}
      payload={payload([line({ amount: null, flags: ['ppa_recipe_changed'] }), line({ contract_id: 'ppa2' })])} />)
    expect(screen.getByTestId('contracts-old-solve').textContent).toMatch(/^No price or amount for “ppa1”: .*Run the solve again/)
    expect(screen.queryByTestId('contracts-no-price')).toBeNull()
  })

  it('shows volume, price and amount per contract line, the export, a dash reason and the CFE score', () => {
    render(<ContractsTable currency="EUR" cfe={CFE}
      payload={{ ...payload([line({}), line({ contract_id: 'lease1', value_stream: 'lease_payment',
                                             quantity_mwh: null, amount: 5200, payee: 'Leasing GmbH' })]),
                 export: { _: { volume_mwh: 50, revenue: 1500, avg_price: 30 } } }} />)
    const ppa = within(screen.getByTestId('contract-row-ppa1-ppa_energy-0')).getAllByRole('cell').map(c => c.textContent)
    expect(ppa.slice(0, 5)).toEqual(['Ppa1', 'PPA energy', 'Site → Solar BV', '200.0', '10.00'])
    expect(ppa[5]).toMatch(/2.?k$/)
    const lease = within(screen.getByTestId('contract-row-lease1-lease_payment-1')).getAllByRole('cell').map(c => c.textContent)
    expect(lease.slice(3, 5)).toEqual(['—', '—'])
    const exp = within(screen.getByTestId('contract-row-export')).getAllByRole('cell').map(c => c.textContent)
    expect(exp.slice(0, 5)).toEqual(['Export', 'Export revenue', '—', '50.0', '30.00'])
    expect(screen.getByTestId('cfe-score').textContent).toContain(CFE_LABEL)
    expect(screen.getByTestId('cfe-score').textContent).toContain('62.5 %')
    expect(screen.getByTestId('contracts-revenue').textContent).toContain('Price (€/MWh)')
    expect(screen.getByTestId('contracts-revenue').textContent).toContain('Amount (€)')
  })

  it('says under the CFE score what it counts, and nothing when there is nothing to say', () => {
    const words = ['Counts the electricity “electrolyser” drew, in the hour it was drawn.', '“h2” is not electricity, so not counted as load.']
    const { rerender } = render(<ContractsTable currency="EUR" cfe={{ ...CFE, words }} payload={payload([])} />)
    expect(screen.getByTestId('cfe-score-words').textContent).toBe(words.join(' '))
    rerender(<ContractsTable currency="EUR" cfe={{ ...CFE, words: [] }} payload={payload([])} />)
    expect(screen.queryByTestId('cfe-score-words')).toBeNull()
  })

  it('omits the CFE score when the run has none, and says what is missing when no contract is set', () => {
    render(<ContractsTable currency="EUR" cfe={null} payload={payload([])} />)
    expect(screen.getByTestId('contracts-empty').textContent).toContain('Not yet available')
    expect(screen.getByTestId('contracts-empty').textContent).toContain('No contracts are set in Tariffs and contracts.')
    expect(screen.queryByTestId('cfe-score')).toBeNull()
  })

  it('has no price for a line without volume', () => {
    expect(settledPrice(line({ quantity_mwh: 0 }))).toBeNull()
    expect(settledPrice(line({ amount: null }))).toBeNull()
  })

  it('has words for every value stream the settlement emits, so no key is ever shown', () => {
    const src = readFileSync(resolve(__dirname, '../../../../backend/services/commercial/participants.py'), 'utf8')
    const block = /_SETTLEMENT_STREAMS = \{([\s\S]*?)\n\}/.exec(src)?.[1] ?? ''
    const streams = [...block.matchAll(/"(\w+)": "/g)].map(m => m[1])
    expect(streams).toContain('ppa_energy')
    for (const v of [...streams, 'ppa_excess_mwh']) expect(STREAM_LABEL[v], v).toBeTruthy()
  })

  it('shows the inputs link once however many periods there are', () => {
    render(<ContractsTable currency="EUR" cfe={null}
      payload={payload([line({ period: 2030 }), line({ period: 2040 })])} />)
    expect(screen.getAllByTestId('commercial-inputs-link')).toHaveLength(1)
  })
})
