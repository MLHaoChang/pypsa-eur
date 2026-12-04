// Contracts & revenue: per contract line the volume, the settled price (amount over volume) and the
// amount, the CFE score when the run has one, and the empty state.
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { BillingPayload, CfeScorePayload } from '../../api/commercial'
import { ContractsTable, settledPrice } from './ContractsRevenueTab'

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
  it('shows volume, price and amount per contract line, and the CFE score', () => {
    render(<ContractsTable currency="EUR" cfe={CFE}
      payload={payload([line({}), line({ contract_id: 'lease1', value_stream: 'lease_payment',
                                         quantity_mwh: null, amount: 5200, payee: 'Leasing GmbH' })])} />)
    const ppa = within(screen.getByTestId('contract-line-ppa1-ppa_energy')).getAllByRole('cell').map(c => c.textContent)
    expect(ppa).toEqual(['ppa1', 'PPA energy', 'site → Solar BV', '200.0', '10.00', '2,000'])
    const lease = within(screen.getByTestId('contract-line-lease1-lease_payment')).getAllByRole('cell').map(c => c.textContent)
    expect(lease.slice(3)).toEqual(['—', '—', '5,200'])
    expect(screen.getByTestId('cfe-score').textContent).toContain('62.5 %')
  })

  it('omits the CFE score when the run has none, and says when no contract settled', () => {
    render(<ContractsTable currency="EUR" cfe={null} payload={payload([])} />)
    expect(screen.getByTestId('contracts-empty')).toBeTruthy()
    expect(screen.queryByTestId('cfe-score')).toBeNull()
  })

  it('has no price for a line without volume', () => {
    expect(settledPrice(line({ quantity_mwh: 0 }))).toBeNull()
    expect(settledPrice(line({ amount: null }))).toBeNull()
  })
})
