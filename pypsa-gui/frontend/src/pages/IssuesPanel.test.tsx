// Regression coverage for Part C's "offer, never rewrite" fix (C4) and the
// carrier_zero_co2 one-click button — added after a review found the
// property that matters most here ("nothing writes co2_emissions without
// the user pressing the button") had NO test guarding it. The logic was
// correct at review time; nothing stopped a future edit from adding an
// effect that fires the mutation on mount. Follows the render/mock/
// userEvent recipe in OverviewPanel.download.test.tsx.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '../api/simulation'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { useSimulationStore } from '../store/simulationStore'
import type { PreflightResult, Carrier } from '../api/types'
import IssuesPanel from './IssuesPanel'

vi.mock('../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/simulation')>()
  return {
    ...actual,
    simulationApi: { ...actual.simulationApi, preflight: vi.fn() },
    resultsApi: { ...actual.resultsApi, getCo2Limit: vi.fn() },
  }
})

vi.mock('../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/network')>()
  return {
    ...actual,
    networkApi: { ...actual.networkApi, getCarriers: vi.fn(), updateCarrier: vi.fn(), bulkUpdate: vi.fn() },
  }
})

// The full cached row — color/nice_name/unit are deliberately NOT the
// Pydantic defaults, so a payload that lost them (the partial-PUT trap
// `updateBusPosMut` documents) is distinguishable from one that kept them.
const GAS_CARRIER: Carrier = {
  name: 'gas', co2_emissions: 0, color: '#112233', nice_name: 'Natural Gas', unit: 'MWh',
}

function carrierZeroCo2Result(message: string): PreflightResult {
  return {
    ok: false,
    errors: 0,
    warnings: 1,
    issues: [{
      severity: 'warning',
      code: 'carrier_zero_co2',
      component_class: 'Carrier',
      name: 'gas',
      message,
      title: 'Fossil carrier has zero CO₂ emissions',
    }],
  }
}

const GAS_MESSAGE =
  "Carrier 'gas' looks like a fossil fuel but has co2_emissions = 0, so every " +
  "emissions figure for it is zero. The catalog value for 'gas' is 0.187 tCO2/MWh."

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <IssuesPanel />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.mocked(simulationApi.preflight).mockReset()
  vi.mocked(networkApi.getCarriers).mockReset()
  vi.mocked(networkApi.updateCarrier).mockReset()
  vi.mocked(resultsApi.getCo2Limit).mockReset().mockResolvedValue(null)
  useUIStore.setState({ currentProject: 'Demo' })
})

afterEach(() => {
  vi.restoreAllMocks()
  useUIStore.setState({ currentProject: null })
})

describe('IssuesPanel — carrier_zero_co2 fix button', () => {
  it('does NOT call updateCarrier just from rendering the warning', async () => {
    // This is the regression guard for C4: "nothing may change
    // co2_emissions without the user pressing the button." A future effect
    // that fires the mutation on mount, or a mutation wired to the wrong
    // event, would pass every other assertion in this file and only this
    // one would catch it.
    vi.mocked(simulationApi.preflight).mockResolvedValue(carrierZeroCo2Result(GAS_MESSAGE))
    vi.mocked(networkApi.getCarriers).mockResolvedValue([GAS_CARRIER])

    renderPanel()

    await waitFor(() => expect(screen.getByText('carrier_zero_co2')).toBeDefined())
    await screen.findByRole('button', { name: /Set gas to 0\.187/ })

    expect(networkApi.updateCarrier).not.toHaveBeenCalled()
  })

  it('spreads the cached carrier row and overrides only co2_emissions on click', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue(carrierZeroCo2Result(GAS_MESSAGE))
    vi.mocked(networkApi.getCarriers).mockResolvedValue([GAS_CARRIER])
    vi.mocked(networkApi.updateCarrier).mockResolvedValue({ name: 'gas' } as never)

    renderPanel()

    const button = await screen.findByRole('button', { name: /Set gas to 0\.187/ })
    await userEvent.click(button)

    await waitFor(() => expect(networkApi.updateCarrier).toHaveBeenCalledTimes(1))
    // The full spread, not bare {co2_emissions} — color/nice_name/unit must
    // survive the PUT. A partial payload here would silently reset them to
    // Pydantic defaults via the backend's remove+add _update_component.
    expect(networkApi.updateCarrier).toHaveBeenCalledWith('gas', {
      name: 'gas', co2_emissions: 0.187, color: '#112233', nice_name: 'Natural Gas', unit: 'MWh',
    })
  })

  it('never fires a second update from a double-click', async () => {
    let release: (v: unknown) => void = () => {}
    vi.mocked(simulationApi.preflight).mockResolvedValue(carrierZeroCo2Result(GAS_MESSAGE))
    vi.mocked(networkApi.getCarriers).mockResolvedValue([GAS_CARRIER])
    vi.mocked(networkApi.updateCarrier).mockReturnValue(
      new Promise((res) => { release = res }) as never,
    )

    renderPanel()
    const button = await screen.findByRole('button', { name: /Set gas to 0\.187/ })

    await userEvent.click(button)
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(true))
    await userEvent.click(button)

    expect(networkApi.updateCarrier).toHaveBeenCalledTimes(1)
    release({ name: 'gas' })
  })

  it('renders the warning but no fix button when the message carries no catalog value', async () => {
    // _check_carrier_emissions omits the "catalog value" sentence entirely
    // for a fossil-looking carrier the catalog doesn't cover — there is
    // nothing to pre-fill, and C4 forbids offering a button with no value
    // the user can see before pressing. The warning itself must still show.
    const noHintMessage =
      "Carrier 'coal' looks like a fossil fuel but has co2_emissions = 0, so " +
      "every emissions figure for it is zero."
    vi.mocked(simulationApi.preflight).mockResolvedValue({
      ok: false, errors: 0, warnings: 1,
      issues: [{
        severity: 'warning', code: 'carrier_zero_co2', component_class: 'Carrier',
        name: 'coal', message: noHintMessage, title: 'Fossil carrier has zero CO₂ emissions',
      }],
    })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([
      { name: 'coal', co2_emissions: 0, color: '', nice_name: 'coal', unit: 'MWh' },
    ])

    renderPanel()

    await waitFor(() => expect(screen.getByText(noHintMessage)).toBeDefined())
    expect(screen.queryByRole('button', { name: /Set coal/ })).toBeNull()
    expect(networkApi.updateCarrier).not.toHaveBeenCalled()
  })
})

// ADR-0001 ("Unresolvable figures ship as null, never as a defaulted zero"):
// a preflight fetch that FAILS must render as its own "could not check"
// state, never as the same "no issues found" picture a genuine clean result
// produces. Before this fix, `data` was simply `undefined` on error and the
// panel fell through to the `!data` branch ("Loading validation…" forever)
// rather than surfacing the failure — worse, a consumer reading only
// `errors`/`warnings` off the query would see them coerced to falsy/absent
// and could mistake that for "clean". These tests pin the distinction.
describe('IssuesPanel — preflight fetch failure vs. a genuine clean result (ADR-0001)', () => {
  it('shows a could-not-check state, not "no issues found", when the preflight fetch errors', async () => {
    vi.mocked(simulationApi.preflight).mockRejectedValue(new Error('Network unreachable'))
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])

    renderPanel()

    await screen.findByText('Could not run the validation check')
    expect(screen.getByText(/Network unreachable/)).toBeTruthy()
    // The clean-result copy must NOT appear — that would be exactly the
    // "defaulted zero" ADR-0001 forbids: a failure reads as success.
    expect(screen.queryByText('All checks passed')).toBeNull()
  })

  it('still renders the genuine clean state on a real zero-issue success (regression guard)', async () => {
    // Proves the fix above did not just make every state "unknown" — a real
    // successful response with zero issues must still read as clean.
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])

    renderPanel()

    await screen.findByText('All checks passed')
    expect(screen.queryByText('Could not run the validation check')).toBeNull()
  })

  it('renders the issue list unchanged on a successful fetch that reports findings', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({
      ok: false,
      errors: 1,
      warnings: 0,
      issues: [{
        severity: 'error', code: 'bus_ref_unknown', component_class: 'Load',
        name: 'Load 1', message: "bus='Bus 5' does not match any bus",
        title: 'Connected bus does not exist',
      }],
    })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])

    renderPanel()

    await screen.findByText('bus_ref_unknown')
    expect(screen.getByText(/does not match any bus/)).toBeTruthy()
    // Q8: the finding leads with the server's plain title; the code stays beside it.
    expect(screen.getByTestId('issue-title').textContent).toBe('Connected bus does not exist')
    expect(screen.queryByText('Could not run the validation check')).toBeNull()
    expect(screen.queryByText('All checks passed')).toBeNull()
  })
})

describe('IssuesPanel — infeasible card names the constraint (homer-parity 05)', () => {
  afterEach(() => useSimulationStore.getState().setLastFailure(null))

  it('shows the constraint name, need/reach and a link that opens Off-grid constraints', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    useSimulationStore.getState().setLastFailure({
      category: 'infeasible', title: 'No feasible solution', hint: 'Generic hint.', detail: 'infeasible',
      constraint_hints: [{
        constraint: 'Minimum renewable fraction', setting: 'offgrid',
        text: 'the target of 100% (row min_renewable_fraction) needs 55,347.1 MWh of renewable electricity served; the renewable generators can produce at most 46,539.8 MWh.',
      }],
    })
    renderPanel()
    const hint = await screen.findByTestId('failure-constraint-hint')
    expect(hint.textContent).toContain('Minimum renewable fraction')
    expect(hint.textContent).toContain('needs 55,347.1 MWh')
    expect(hint.textContent).toContain('at most 46,539.8 MWh')
    await userEvent.click(screen.getByRole('button', { name: /Open Off-grid constraints/ }))
    expect(useUIStore.getState().solverBlockRequest).toBe('offgrid')
  })

  it('shows a broken size limit in plain words, not as the solver\'s answer (E1-22)', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    const line = 'Generator “b”: 90 MW built in 2030, but the limit is 0 to 10 MW'
    useSimulationStore.getState().setLastFailure({ category: 'limits_per_period_broken',
      title: 'The result breaks a size limit', hint: 'A fault in the app.', detail: `limits_per_period_broken: ${line}` })
    renderPanel()
    expect((await screen.findByText(line)).textContent).toBe(line)
  })

  it('links an operating reserve hint to Solver settings › Dispatch › Operating reserve', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    useSimulationStore.getState().setLastFailure({
      category: 'infeasible', title: 'No feasible solution', hint: 'Generic hint.', detail: 'infeasible',
      constraint_hints: [{ constraint: 'Operating reserve', setting: 'reserve', text: 'needs 12 MW at 03:00; at most 9 MW.' }],
    })
    renderPanel()
    await screen.findByTestId('failure-constraint-hint')
    expect(screen.queryByRole('button', { name: /Open Off-grid constraints/ })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /Open Operating reserve/ }))
    expect(useUIStore.getState().solverBlockRequest).toBe('reserve')
  })

  it.each(['guided', 'expert'] as const)('links a carbon-free energy target hint to the field, named by its label, with Back (%s, DC chain 24)', async mode => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    useUIStore.setState({ uiMode: mode })
    useSimulationStore.getState().setLastFailure({
      category: 'infeasible', title: 'No feasible solution', hint: 'Generic hint.', detail: 'infeasible',
      constraint_hints: [{ constraint: 'Carbon-free energy target', setting: 'goal',
        text: '90 % hourly-matched carbon-free energy needs 2,160 MWh of the site\'s 2,400 MWh met by carbon-free supply in the same hour.' }],
    })
    renderPanel()
    expect((await screen.findByTestId('failure-constraint-hint')).textContent).toMatch(/Carbon-free energy target.*90 %/)
    expect(screen.queryByRole('button', { name: /Open Off-grid constraints/ })).toBeNull()
    const link = screen.getByTestId('failure-constraint-hint-goal')
    expect(link.textContent?.trim()).toBe('Carbon-free energy target')
    await userEvent.click(link)
    expect(useUIStore.getState().solverBlockRequest).toBe('cfe')
    expect(useUIStore.getState().uiMode).toBe(mode)
    expect(useUIStore.getState().flowReturn).not.toBeNull()
  })

  it('lists every hint, and adds nothing when the list is empty', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    const base = { category: 'infeasible', title: 'No feasible solution', hint: 'Generic hint.', detail: 'infeasible' }
    useSimulationStore.getState().setLastFailure({
      ...base,
      constraint_hints: [
        { constraint: 'Minimum renewable fraction', setting: 'offgrid', text: 'needs 10 MWh; at most 5 MWh.' },
        { constraint: 'Operating reserve', setting: 'other', text: 'needs 12 MW; at most 9 MW.' },
      ],
    })
    const view = renderPanel()
    expect((await screen.findAllByTestId('failure-constraint-hint')).length).toBe(2)
    // Only the off-grid row carries the link.
    expect(screen.getAllByRole('button', { name: /Open Off-grid constraints/ }).length).toBe(1)
    view.unmount()
    useSimulationStore.getState().setLastFailure({ ...base, constraint_hints: [] })
    renderPanel()
    await screen.findByText('No feasible solution')
    expect(screen.queryByTestId('failure-constraint-hint')).toBeNull()
  })
})

describe('IssuesPanel — the CO₂ limit refusal in the last-solve failure banner (DC review 02)', () => {
  const SENTENCE = 'CO₂ limit: no design meets 100 t CO₂/yr. The least reachable is 420 t CO₂/yr. One extra solve without the limit found it.'
  afterEach(() => {
    useSimulationStore.getState().setLastFailure(null)
    useUIStore.setState({ uiMode: 'expert' })
  })
  const failed = () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] })
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    useSimulationStore.getState().setLastFailure({
      category: 'infeasible', title: 'No feasible solution', hint: 'Generic hint.', detail: 'infeasible',
    })
  }

  it('Expert: shows the solve\'s sentence and a link to Solver settings when a first solve fails', async () => {
    vi.mocked(resultsApi.getCo2Limit).mockResolvedValue({
      limit_t_per_yr: 100,
      refusal: { code: 'co2_cap_unreachable', message: SENTENCE, least_t_per_yr: { all: 420 },
        without_limit: 'feasible', extra_solves: 1 },
    })
    useUIStore.setState({ uiMode: 'expert' })
    failed()
    renderPanel()
    const refusal = await screen.findByTestId('results-co2-refusal')
    expect(refusal.textContent).toContain(SENTENCE)
    await userEvent.click(screen.getByRole('button', { name: 'Raise the limit in Solver settings ›' }))
    expect(useUIStore.getState().solverBlockRequest).toBe('goal')
  })

  it('adds nothing to the banner when the solve refused no CO₂ limit', async () => {
    failed()
    renderPanel()
    await screen.findByText('No feasible solution')
    await waitFor(() => expect(resultsApi.getCo2Limit).toHaveBeenCalled())
    expect(screen.queryByTestId('results-co2-refusal')).toBeNull()
    expect(screen.queryByTestId('hub-co2-refusal')).toBeNull()
  })
})

describe('IssuesPanel — battery wear counted twice', () => {
  it('clears the running cost only when the button is pressed', async () => {
    vi.mocked(simulationApi.preflight).mockResolvedValue({
      ok: true, errors: 0, warnings: 1,
      issues: [{
        severity: 'warning', code: 'battery_wear_counted_twice', component_class: 'StorageUnit', name: 'bess',
        message: 'This battery has a running cost of 2 EUR/MWh.', title: 'Battery wear may be counted twice',
      }],
    } as PreflightResult)
    vi.mocked(networkApi.getCarriers).mockResolvedValue([])
    vi.mocked(networkApi.bulkUpdate).mockReset().mockResolvedValue({ updated: 1, fields: ['marginal_cost'] })
    renderPanel()
    const button = await screen.findByRole('button', { name: 'Set running cost to 0' })
    expect(networkApi.bulkUpdate).not.toHaveBeenCalled()
    await userEvent.click(button)
    await waitFor(() => expect(networkApi.bulkUpdate).toHaveBeenCalledWith(
      { component_class: 'StorageUnit', names: ['bess'], updates: { marginal_cost: 0 } }))
  })
})
