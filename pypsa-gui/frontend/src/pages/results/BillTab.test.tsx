// Bill: one row per tariff component per period in the project currency, the total the sum of the
// rows, and the empty states.
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { BillingPayload } from '../../api/commercial'
import { BillTable } from './BillTab'

const base = (per_period: BillingPayload['per_period']): BillingPayload => ({
  summary: {}, flags: [], contracts: { lines: [], flags: [], retail: {} },
  gap_summary: { gates: [], periods: {} }, per_period, gap: {}, provenance: {} })

afterEach(() => cleanup())

describe('BillTable', () => {
  it('lists each component per year with the currency and a summed total', () => {
    render(<BillTable currency="GBP" payload={base({
      '2030': { per_item: { energy: 1200, standing: 300 }, per_item_sampled: { energy: 1000, standing: 250 } },
      '2040': { per_item: { energy: 900 }, per_item_sampled: { energy: 900 } } })} />)
    const y30 = screen.getByTestId('bill-period-2030')
    expect(within(y30).getByTestId('bill-item-energy').textContent).toBe('energy1,000')
    expect(within(y30).getByTestId('bill-item-standing').textContent).toBe('standing250')
    expect(within(y30).getByTestId('bill-total').textContent).toBe('Total1,250')
    expect(y30.textContent).toContain('Amount (GBP)')
    expect(within(screen.getByTestId('bill-period-2040')).getByTestId('bill-total').textContent).toBe('Total900')
  })

  it('leaves an unpriced component out of the total and says so', () => {
    render(<BillTable currency="EUR" payload={base({ _: { per_item_sampled: { energy: 500, demand: null } } })} />)
    expect(screen.getByTestId('bill-item-demand').textContent).toBe('demand—')
    expect(screen.getByTestId('bill-total').textContent).toBe('Total500')
    expect(screen.getByTestId('bill-unpriced').textContent).toContain('1 component')
    expect(screen.getByTestId('bill-period-_').textContent).toContain('Whole run')
  })

  it('says there is no bill without a tariff', () => {
    render(<BillTable currency="EUR" payload={base({})} />)
    expect(screen.getByTestId('bill-empty')).toBeTruthy()
  })
})
