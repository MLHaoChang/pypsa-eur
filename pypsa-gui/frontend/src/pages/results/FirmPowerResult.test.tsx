// Firm power after a unit trip (DC 20 (a)): each state of the card, the
// reasons' words table with its generic fallback, and the cost table that
// sums to the model's total cost.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { FirmPowerPayload } from '../../api/firmPower'
import { useUIStore } from '../../store/uiStore'
import FirmPowerResult, {
  GENERIC_REASON, NOT_RUN, OFF, REASONS, TITLE, UNREADABLE, mw, periodName, reasonWords,
} from './FirmPowerResult'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'

const api = vi.hoisted(() => ({ get: vi.fn() }))
const sim = vi.hoisted(() => ({ getStatus: vi.fn() }))
vi.mock('../../api/firmPower', async () => {
  const real = await vi.importActual<typeof import('../../api/firmPower')>('../../api/firmPower')
  return { ...real, firmPowerApi: api }
})
const stale = vi.hoisted(() => ({ value: false }))
vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => stale.value }))
vi.mock('../../api/simulation', async () => {
  const real = await vi.importActual<typeof import('../../api/simulation')>('../../api/simulation')
  return { ...real, simulationApi: { ...real.simulationApi, getStatus: sim.getStatus } }
})

// The backend test's fixture (tests/test_firm_power_route.py): every figure differs.
function payload(over: Partial<FirmPowerPayload> = {}): FirmPowerPayload {
  return {
    on: true,
    reason: null,
    k_setting: 1,
    availability_target: null,
    bess_duration_h: null,
    periods: [{
      period: 'ALL', k: 1, peak_mw: 50, solved_firm_mw: 80, loss_assumed_mw: 25, loss_built_mw: 20,
      forced_by_unbuilt_mw: 5, margin_after_trip_mw: 10, unknown: [], built_units_basis: null,
    }],
    cost_split: {
      rows: [
        { component: 'Generator', name: 'ccgt_new', carrier: 'gas', extendable: true, capacity: 60,
          capex_eur: 684.93, opex_eur: 3200, total_eur: 3884.93, capex_fixed_eur: 0 },
        { component: 'Generator', name: 'genset_1', carrier: 'gas', extendable: false, capacity: 10,
          capex_eur: 0, opex_eur: 0, total_eur: 0, capex_fixed_eur: 0 },
      ],
      by_carrier: { gas: { capex_eur: 684.93, opex_eur: 3200, total_eur: 3884.93 } },
      total_eur: 3884.93,
      residual: { objective_constant: -12.5, unexplained: 0 },
      objective: 3872.43,
    },
    ...over,
  }
}

const text = (el: HTMLElement) => (el.textContent ?? '').replace(/\s+/g, ' ').trim()
const cells = (el: HTMLElement) => [...el.querySelectorAll('td')].map(td => td.textContent).join(' ').replace(/\s+/g, ' ')

function renderIt() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><FirmPowerResult /></QueryClientProvider>)
}

beforeEach(() => {
  stale.value = false
  useUIStore.setState({ currentProject: 'p', uiMode: 'guided' })
  sim.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 1, solve_time: 1 })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Firm power after a unit trip card', () => {
  it('shows each period and the cost by technology', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    expect(text(await screen.findByTestId('firm-power-lead'))).toBe('Units lost (k): 1')
    expect(screen.getByTestId('summary-firm-power').querySelector('h3')?.textContent).toBe(TITLE)
    expect(cells(screen.getByTestId('firm-power-period-ALL'))).toBe('Whole run 1 50.0 80.0 10.0')
    expect(screen.queryByTestId('firm-power-loss')).toBeNull()
    fireEvent.click(screen.getByTestId('firm-power-loss-fold'))
    expect(cells(screen.getByTestId('firm-power-loss'))).toBe('Whole run 25.0 20.0 5.0')
    expect(cells(screen.getByTestId('firm-power-cost-gas'))).toBe('Gas € 685 € 3.2 k € 3.88 k')
    expect(text(screen.getByTestId('firm-power-closure'))).toBe(
      "Total of the rows: € 3.88 k · cost of existing capacity (not in the model's cost): -€ 12.5 · "
      + "other terms in the model's cost: € 0 · sums to the model's total cost: € 3.87 k")
    expect(screen.queryByTestId('firm-power-unrecorded')).toBeNull()
    fireEvent.click(screen.getByTestId('firm-power-assets-fold'))
    expect(screen.getByTestId('firm-power-assets').querySelectorAll('tbody tr')).toHaveLength(2)
  })

  it('reads a target and a battery duration in the lead', async () => {
    api.get.mockResolvedValue(payload({ availability_target: 0.9999, bess_duration_h: 4 }))
    renderIt()
    expect(text(await screen.findByTestId('firm-power-lead'))).toBe(
      'Units lost (k): 1 · availability target 99.99 % · batteries credited for 4 h')
  })

  it('says the rule is off and names no action, the cost still shown', async () => {
    api.get.mockResolvedValue(payload({ on: false, periods: null }))
    renderIt()
    expect(text(await screen.findByTestId('firm-power-off'))).toBe(OFF)
    expect(screen.getByTestId('firm-power-cost')).toBeTruthy()
  })

  it('reads a lost record as unknown, never off', async () => {
    api.get.mockResolvedValue(payload({ on: null, reason: 'record_missing', periods: null }))
    renderIt()
    expect(text(await screen.findByTestId('firm-power-unknown'))).toBe(REASONS.record_missing)
    expect(screen.queryByTestId('firm-power-off')).toBeNull()
  })

  it('marks a figure the solve did not record', async () => {
    const p = payload()
    p.periods = [{ ...p.periods![0], margin_after_trip_mw: null, unknown: ['margin_after_trip_mw'] }]
    api.get.mockResolvedValue(p)
    renderIt()
    expect(cells(await screen.findByTestId('firm-power-period-ALL'))).toBe('Whole run 1 50.0 80.0 unknown')
    expect(text(screen.getByTestId('firm-power-unrecorded'))).toBe(REASONS.not_recorded)
  })

  it('words a refused cost split by its code', async () => {
    api.get.mockResolvedValue(payload({ cost_split: {
      refused: 'the cost split reads single-period networks; this one has investment periods',
      code: 'cost_split_multi_period', error_kind: 'cost_split_multi_period' } }))
    renderIt()
    const line = await screen.findByTestId('firm-power-split-refused')
    expect(text(line)).toBe(REASONS.cost_split_multi_period)
    expect(text(screen.getByTestId('summary-firm-power'))).not.toContain('single-period')
  })

  it('reads an empty body as not available, never breaking the tab', async () => {
    api.get.mockResolvedValue({})
    renderIt()
    expect(text(await screen.findByTestId('firm-power-split-refused'))).toBe(GENERIC_REASON)
    expect(text(screen.getByTestId('firm-power-unknown'))).toBe(GENERIC_REASON)
  })

  it('reads Not run yet when nothing was solved', async () => {
    api.get.mockResolvedValue(null)
    renderIt()
    expect(await screen.findByText(NOT_RUN)).toBeTruthy()
    expect(screen.getByTestId('summary-firm-power').querySelector('[data-state="not_run"]')).toBeTruthy()
  })

  it('reads out of date after an input edit', async () => {
    stale.value = true
    api.get.mockResolvedValue(payload())
    renderIt()
    expect(text(await screen.findByTestId('firm-power-out-of-date'))).toBe(OUT_OF_DATE_TEXT)
    expect(screen.queryByTestId('firm-power-periods')).toBeNull()
  })

  it('says so when the result cannot be read', async () => {
    api.get.mockRejectedValue(new Error('500'))
    renderIt()
    expect(text(await screen.findByTestId('firm-power-unreadable'))).toBe(UNREADABLE)
  })

  it('shows a busy region while loading', async () => {
    api.get.mockReturnValue(new Promise(() => {}))
    renderIt()
    expect((await screen.findByTestId('firm-power-loading')).getAttribute('aria-busy')).toBe('true')
  })

  it('renders nothing while a solve runs', async () => {
    sim.getStatus.mockResolvedValue({ running: true })
    api.get.mockResolvedValue(payload())
    renderIt()
    await vi.waitFor(() => expect(screen.queryByTestId('summary-firm-power')).toBeNull())
    expect(api.get).not.toHaveBeenCalled()
  })

  it('shows the same card in Expert', async () => {
    useUIStore.setState({ uiMode: 'expert' })
    api.get.mockResolvedValue(payload())
    renderIt()
    expect(cells(await screen.findByTestId('firm-power-period-ALL'))).toBe('Whole run 1 50.0 80.0 10.0')
  })
})

describe('words', () => {
  it('gives an unknown reason the generic sentence', () => {
    expect(reasonWords('some_new_code')).toBe(GENERIC_REASON)
    expect(reasonWords(null)).toBe(GENERIC_REASON)
    expect(reasonWords('cost_split_refused')).toBe(REASONS.cost_split_refused)
  })
  it('names the periods and the MW', () => {
    expect(periodName('ALL')).toBe('Whole run')
    expect(periodName('2030')).toBe('2030')
    expect(mw(null)).toBe('unknown')
    expect(mw(12.34)).toBe('12.3')
  })
})
