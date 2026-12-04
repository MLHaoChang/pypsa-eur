// Bill: one row per tariff component per period with its unit and amount in the project currency,
// the total the sum of the rows, the match line, and the empty state.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { BillingPayload } from '../../api/commercial'
import { BillTable } from './BillTab'

vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => false }))
vi.mock('./openPanel', () => ({ openPanel: vi.fn() }))

const base = (per_period: BillingPayload['per_period']): BillingPayload => ({
  summary: {}, flags: [], contracts: { lines: [], flags: [], retail: {} },
  gap_summary: { gates: [], periods: {} }, per_period, gap: {}, provenance: {} })
const cells = (id: string, root: HTMLElement = document.body) =>
  within(within(root).getByTestId(id)).getAllByRole('cell').map(c => c.textContent)

afterEach(() => cleanup())

describe('BillTable', () => {
  it('lists each component per year with its unit, the currency and a summed total', () => {
    render(<BillTable currency="GBP" units={{ energy: 'per kWh', standing: 'per month' }} payload={base({
      '2030': { per_item: { energy: 1200, standing: 300 }, per_item_sampled: { energy: 1000, standing: 250 } },
      '2040': { per_item: { energy: 900 }, per_item_sampled: { energy: 900 } } })} />)
    const y30 = screen.getByTestId('bill-period-2030')
    expect(cells('bill-item-energy', y30).slice(0, 2)).toEqual(['Energy', 'per kWh'])
    expect(within(y30).getByTestId('bill-item-standing').textContent).toContain('per month')
    expect(cells('bill-total', y30)[2]).toMatch(/1\.25.?k$/)
    expect(y30.textContent).toContain('Amount (GBP)')
    expect(within(y30).getByTestId('bill-matches-case').textContent).toContain('Investment case')
  })

  it('leaves an unpriced component out of the total and says why', () => {
    render(<BillTable currency="EUR" payload={base({ _: { per_item_sampled: { energy: 500, demand: null } } })} />)
    expect(cells('bill-item-demand')[2]).toBe('—')
    expect(cells('bill-total')[2]).toMatch(/500$/)
    expect(screen.getByTestId('bill-unpriced').textContent).toContain('—: not priced')
    expect(screen.getByTestId('bill-period-_').textContent).toContain('Whole run')
  })

  it('says it is not yet available without a tariff, naming where to set one', () => {
    render(<BillTable currency="EUR" payload={base({})} />)
    expect(screen.getByTestId('bill-empty').textContent).toContain('Not yet available')
    expect(screen.getByTestId('bill-empty').textContent).toContain('Tariffs and contracts')
  })
})
