// Bill: one row per tariff component per period with its unit and amount in the project currency,
// the total the sum of the rows, the match line, and the empty state.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { BillingPayload } from '../../api/commercial'
import { BillTable } from './BillTab'
import { UNIT_WORDS } from './commercialResults'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent } from '@testing-library/react'
import { openPanel } from './openPanel'
import { useUIStore } from '../../store/uiStore'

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
    expect(y30.textContent).toContain('Amount (£)')
    expect(within(y30).getByTestId('bill-matches-case').textContent).toContain('Investment case')
  })

  it('says what the plan counts more than this bill, and nothing when the two agree', () => {
    const payload = base({ _: { per_item_sampled: { demand: 500 } } })
    render(<BillTable currency="EUR" payload={payload} />)
    expect(screen.queryByTestId('bill-demand-note')).toBeNull()
    cleanup()
    render(<BillTable currency="EUR" payload={{ ...payload, demand_charge_note: 'The plan counts more.' }} />)
    expect(screen.getByTestId('bill-demand-note').textContent).toBe('The plan counts more.')
  })

  it('leaves an unpriced component out of the total and says why', () => {
    render(<BillTable currency="EUR" payload={base({ _: { per_item_sampled: { energy: 500, demand: null } } })} />)
    expect(cells('bill-item-demand')[2]).toBe('—')
    expect(cells('bill-total')[2]).toMatch(/500$/)
    expect(screen.getByTestId('bill-unpriced').textContent).toContain('1 component is not priced for this run, so it is left out of the total.')
    expect(screen.getByTestId('bill-period-_').textContent).toContain('Whole run')
  })

  it('says it is not yet available without a tariff, naming where to set one', () => {
    render(<BillTable currency="EUR" payload={base({})} />)
    expect(screen.getByTestId('bill-empty').textContent).toContain('Not yet available')
    expect(screen.getByTestId('bill-empty').textContent).toContain('Tariffs and contracts')
  })

  it('shows the inputs link once however many periods there are, and Back returns to Results', () => {
    useUIStore.setState({ flowReturn: null })
    render(<BillTable currency="EUR" payload={base({
      '2030': { per_item_sampled: { energy: 1 } }, '2040': { per_item_sampled: { energy: 2 } } })} />)
    const link = screen.getAllByTestId('commercial-inputs-link')
    expect(link).toHaveLength(1)
    fireEvent.click(link[0])
    expect(openPanel).toHaveBeenCalledWith('commercial', 'economics')
    expect(useUIStore.getState().flowReturn).not.toBeNull()
  })

  it('has words for every tariff unit the model allows, so no key is ever shown', () => {
    const src = readFileSync(resolve(__dirname, '../../../../backend/models/commercial.py'), 'utf8')
    const units = /TariffUnit = Literal\[([^\]]*)\]/.exec(src)?.[1].match(/"(\w+)"/g)?.map(u => u.replace(/"/g, '')) ?? []
    expect(units.length).toBeGreaterThan(3)
    for (const u of units) expect(UNIT_WORDS[u], u).toBeTruthy()
  })
})
