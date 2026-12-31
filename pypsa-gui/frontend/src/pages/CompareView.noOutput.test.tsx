// Compare → Economics: a carrier that is paid for but produces nothing has no
// cost per MWh (E5-14). Its cell reads "Not available (no output)" and the Δ
// too, never 0.00, which reads as the cheapest source. The same holds for one
// period without output, and for spellings of one carrier merged on screen.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../api/projects', () => ({
  projectsApi: { resultsSummary: vi.fn(), compareState: vi.fn() },
}))

import { projectsApi } from '../api/projects'
import { EconomicsTab } from './CompareView'
import { figureName } from '../utils/figureWords'

const NO_OUTPUT = 'Not available (no output)'
type PV = { total: number; by_period: Record<string, number> }
const pv = (a: number, b: number): PV => ({ total: a + b, by_period: { 2030: a, 2040: b } })
const zero = pv(0, 0)

const carrier = (opex: PV, capex: PV, gwh: PV, lcoe: PV | null) => ({
  revenue_meur: zero, opex_meur: opex, gen_cost_meur: opex, storage_charge_cost_meur: zero,
  curtailment_cost_meur: zero, lost_load_cost_meur: zero, capex_meur: capex, dispatch_gwh: gwh,
  lcoe_eur_per_mwh: lcoe,
})

const project = (name: string, by_carrier: Record<string, unknown>) => ({
  project: name, has_solve: true, periods: [2030, 2040],
  economics: { available: true, by_carrier, per_asset_lcoh: [] },
})

function renderTab(a: Record<string, unknown>, b: Record<string, unknown>) {
  vi.mocked(projectsApi.resultsSummary).mockImplementation(
    (name: string) => Promise.resolve(project(name, name === 'alpha' ? a : b) as never),
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <EconomicsTab a="alpha" b="beta" />
    </QueryClientProvider>,
  )
}

const lcoeRow = async () => {
  const [td] = await screen.findAllByText(figureName('carrier_lcoe'), { selector: 'td' })
  return [...td.closest('tr')!.querySelectorAll('td')].slice(-3).map(c => c.textContent ?? '')
}

// 1 M€ + 1 M€ over 10 GWh in 2040 only: 300 €/MWh over both periods, 200 in 2040.
const late = carrier(pv(0, 1), pv(1, 1), pv(0, 10), { total: 300, by_period: { 2040: 200 } })
const idle = carrier(zero, pv(1, 1), zero, null)

describe('Compare economics: a paid carrier without output', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('has no cost per MWh and no Δ', async () => {
    renderTab({ gas: late }, { gas: idle })
    expect(await lcoeRow()).toEqual(['€\u00a0300.00/MWh', NO_OUTPUT, NO_OUTPUT])
  })

  it('has none in a period without output', async () => {
    renderTab({ gas: late }, { gas: late })
    await lcoeRow()
    fireEvent.click(screen.getByRole('button', { name: '2030' }))
    expect(await lcoeRow()).toEqual([NO_OUTPUT, NO_OUTPUT, NO_OUTPUT])
    fireEvent.click(screen.getByRole('button', { name: '2040' }))
    expect((await lcoeRow())[0]).toBe('€\u00a0200.00/MWh')
  })

  it('keeps the figure of a carrier whose other spelling is idle, with both costs', async () => {
    renderTab({ Gas: idle, gas: late }, { gas: late })
    // 1 M€ OPEX + 4 M€ CAPEX over 10 GWh.
    expect((await lcoeRow())[0]).toBe('€\u00a0500.00/MWh')
  })

  it('has none for a carrier the scenario does not have', async () => {
    renderTab({ gas: late }, {})
    expect(await lcoeRow()).toEqual(['€\u00a0300.00/MWh', NO_OUTPUT, NO_OUTPUT])
  })
})
