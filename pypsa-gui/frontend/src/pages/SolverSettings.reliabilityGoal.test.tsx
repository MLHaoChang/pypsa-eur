// Expert's home of the reliability goal (W3b-R): the one editor replaces the
// ENS target input in Solver settings › Network; edits go into the draft and
// the panel's Save sends only what changed.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render as rtlRender, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import type { SolverConfig } from '../api/types'
import { goal } from '../test/fixtures/reliabilityGoal'
import { ReliabilityAssumptions, solverSettingsSaveBody } from './SolverSettings'
import { CO2_LIMIT_HINT, CO2_LIMIT_ZERO } from '../components/reliabilityGoal/ReliabilityGoalEditor'
import { CO2_LIMIT_ERROR } from '../hooks/useReliabilityGoal'

// The goal editor's labels read the hover-help catalogue (a query).
const render = (ui: ReactElement) => rtlRender(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

afterEach(() => cleanup())

const DRAFT = {
  voll: 3000, ens_cap_permyriad: null, ens_zone_cap_multiple: null, reserve_margin: null,
  target_lole_h: null, mc_draws: null, site_archetype: null,
  dsr_price_eur_per_mwh: 0, dsr_share_of_load: 0, dsr_buses: [],
} as unknown as SolverConfig

describe('Solver settings — the reliability goal', () => {
  it('is the anchor "Change in Scenarios & optimisation ›" scrolls to', () => {
    const { container } = render(<ReliabilityAssumptions draft={DRAFT} patch={vi.fn()} />)
    expect(container.querySelector('#solver-reliability-goal')).toBeTruthy()
    // one ENS input: the editor's
    expect(screen.getAllByText(/ENS target/).length).toBe(1)
  })

  it('shows the stored goal\'s values, the same the Goal card shows', () => {
    render(<ReliabilityAssumptions draft={DRAFT} patch={vi.fn()}
      goal={goal({ target_lole_h: [2, 'template'], mc_draws: [800, 'stored'] })}
      goalEdits={{}} onGoalEdits={vi.fn()} />)
    expect((screen.getByTestId('solver-goal-lole') as HTMLInputElement).value).toBe('2')
    expect((screen.getByTestId('solver-goal-draws') as HTMLInputElement).value).toBe('800')
  })

  it('a valid edit goes into the draft; Save then sends only that field', () => {
    const patch = vi.fn()
    render(<ReliabilityAssumptions draft={DRAFT} patch={patch} />)
    fireEvent.change(screen.getByTestId('solver-goal-lole'), { target: { value: '3' } })
    expect(patch).toHaveBeenLastCalledWith({ target_lole_h: 3 })
    const next = { ...DRAFT, ...patch.mock.calls.at(-1)![0] } as SolverConfig
    expect(solverSettingsSaveBody(next, DRAFT)).toEqual({ target_lole_h: 3 })
  })

  it('an invalid edit never reaches the draft and is named', () => {
    const patch = vi.fn()
    render(<ReliabilityAssumptions draft={DRAFT} patch={patch} />)
    fireEvent.change(screen.getByTestId('solver-goal-draws'), { target: { value: '2.5' } })
    expect(patch).not.toHaveBeenCalled()
    expect(screen.getByTestId('solver-goal-error').textContent).toMatch(/Draws at the first look/)
  })

  it('keeps the ENS warning for a generous target', () => {
    render(<ReliabilityAssumptions draft={{ ...DRAFT, ens_cap_permyriad: 500 }} patch={vi.fn()} />)
    expect(screen.getByText(/500‱ = 5% of demand deliberately unserved/)).toBeTruthy()
  })
})

// DC review 02: the CO₂ limit, below the reliability goal, the same field as Guided's Goal card.
describe('Solver settings — the CO₂ limit', () => {
  it('reads the draft\'s limit; empty is "no limit" with the hint, 0 is a limit', () => {
    const patch = vi.fn()
    render(<ReliabilityAssumptions draft={DRAFT} patch={patch} />)
    const input = screen.getByTestId('solver-goal-co2') as HTMLInputElement
    expect(input.value).toBe('')
    expect(screen.getByTestId('solver-goal-co2-note').textContent).toBe(CO2_LIMIT_HINT)
    fireEvent.change(input, { target: { value: '0' } })
    expect(patch).toHaveBeenLastCalledWith({ co2_limit_t_per_yr: 0 })
    expect(screen.getByTestId('solver-goal-co2-note').textContent).toBe(CO2_LIMIT_ZERO)
    const next = { ...DRAFT, ...patch.mock.calls.at(-1)![0] } as SolverConfig
    expect(solverSettingsSaveBody(next, DRAFT)).toEqual({ co2_limit_t_per_yr: 0 })
  })

  it('a stored limit shows; a negative one never reaches the draft and is named under the field', () => {
    const patch = vi.fn()
    render(<ReliabilityAssumptions draft={{ ...DRAFT, co2_limit_t_per_yr: 1200 }} patch={patch} />)
    expect((screen.getByTestId('solver-goal-co2') as HTMLInputElement).value).toBe('1200')
    fireEvent.change(screen.getByTestId('solver-goal-co2'), { target: { value: '-1' } })
    expect(patch).not.toHaveBeenCalled()
    expect(screen.getByTestId('solver-goal-co2-error').textContent).toBe(CO2_LIMIT_ERROR)
    // Screen readers hear the error and tie it to the field (UX 30, blocker 2).
    const err = screen.getByTestId('solver-goal-co2-error')
    expect(err.getAttribute('role')).toBe('status')
    expect(screen.getByTestId('solver-goal-co2').getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByTestId('solver-goal-co2').getAttribute('aria-describedby')).toBe(err.id)
    expect(err.id).not.toBe('')
    expect(screen.queryByTestId('solver-goal-error')).toBeNull()
  })
})
