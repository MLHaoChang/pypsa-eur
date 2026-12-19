import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import PartyScenarios, { PartyScenariosTable, SCENARIOS_FAILED, scenarioWords } from './PartyScenarios'
import { signedChange } from '../../../utils/money'
import { partyScenariosApi, type PartyScenarioRow } from '../../../api/partyScenarios'

const row = (o: Partial<PartyScenarioRow>): PartyScenarioRow => ({
  name: 's', project_id: o.name ?? 's', state: 'figure', npv: null, reason: null, message: null, ...o })

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('PartyScenarios (K5 slice 2)', () => {
  it('one row per scenario: signed whole-unit figures, a sentence where there is none', () => {
    render(<PartyScenariosTable currency="EUR" rows={[
      row({ name: 'Big PV', npv: 2_900_000.4 }), row({ name: 'Zero', npv: 0 }),
      row({ name: 'Cut', npv: -1200 }),
      row({ name: 'No rate', state: 'not_established', reason: 'wacc_nominal_missing' }),
      row({ name: 'Old', state: 'out_of_date', message: 'its inputs changed' }),
      row({ name: 'Idle', state: 'not_run' }),
    ]} />)
    const t = screen.getAllByTestId('ic-party-view-scenario').map(r => r.textContent)
    expect(t[0]).toBe(`Big PV${signedChange(2_900_000, 'EUR')}`)
    expect(t[1]).toBe(`Zero${signedChange(0, 'EUR')}`)
    expect(t[2]).toBe(`Cut${signedChange(-1200, 'EUR')}`)
    expect(t[2]).toMatch(/^Cut-/)
    expect(t[0]).toBe('Big PV+€\u00a02.9\u00a0m')
    expect(t[3]).toBe('No rateNot established: the WACC is not set.')
    expect(t[4]).toBe('OldOut of date: its inputs changed. Run it again to see its figure.')
    expect(t[5]).toBe('IdleNot run yet.')
    expect(t.join()).not.toMatch(/wacc_nominal|case_stale/)
  })

  it('has its words for every state', () => {
    for (const s of ['no_report', 'party_missing', 'not_comparable'] as const) {
      expect(scenarioWords(row({ state: s, message: 'x' }))).toMatch(/^[A-Z].*\.$/)
    }
  })

  it('draws nothing without scenarios', () => {
    const { container } = render(<PartyScenariosTable currency="EUR" rows={[]} />)
    expect(container.innerHTML).toBe('')
  })

  const wrap = () => render(
    <QueryClientProvider client={new QueryClient()}><PartyScenarios party="tenant" currency="EUR" /></QueryClientProvider>)

  it('says so when the fetch fails, never hides the block', async () => {
    vi.spyOn(partyScenariosApi, 'get').mockRejectedValue(new Error('boom'))
    wrap()
    expect(screen.getByRole('status').getAttribute('aria-busy')).toBe('true')
    await waitFor(() => expect(screen.getByTestId('ic-party-view-scenarios-error').textContent).toBe(SCENARIOS_FAILED))
  })

  it('shows the table once the figures arrive', async () => {
    vi.spyOn(partyScenariosApi, 'get').mockResolvedValue({ scenarios: [row({ name: 'A', npv: 5 })], omitted: [], not_read: 0, read_cap: 8 })
    wrap()
    await waitFor(() => expect(screen.getByTestId('ic-party-view-scenario')).toBeTruthy())
    expect(partyScenariosApi.get).toHaveBeenCalledWith('tenant')
  })

  it('names a branched scenario that is not listed, with why', async () => {
    vi.spyOn(partyScenariosApi, 'get').mockResolvedValue({
      scenarios: [row({ name: 'Base run', npv: 5 })],
      omitted: [{ name: 'Design C', project_id: 'c', why: 'its investment case has not been run', message: 'Not shown: its investment case has not been run.' }], not_read: 2, read_cap: 8 })
    wrap()
    await waitFor(() => expect(screen.getByTestId('ic-party-view-scenario-omitted')).toBeTruthy())
    expect(screen.getByTestId('ic-party-view-scenario-omitted').textContent)
      .toBe('Design C: not shown because its investment case has not been run.')
    expect(screen.getAllByTestId('ic-party-view-scenario')).toHaveLength(1)
  })

  it('draws the omitted note alone when no scenario has a figure row', () => {
    render(<PartyScenariosTable currency="EUR" rows={[]}
      omitted={[{ name: 'D', project_id: 'd', why: 'it is not solved', message: 'Not shown: it is not solved.' }]} />)
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByTestId('ic-party-view-scenario-omitted').textContent).toBe('D: not shown because it is not solved.')
  })

  it('says how many branched scenarios were not read past the cap', async () => {
    vi.spyOn(partyScenariosApi, 'get').mockResolvedValue({ scenarios: [row({ name: 'A', npv: 5 })], omitted: [], not_read: 3, read_cap: 8 })
    wrap()
    await waitFor(() => expect(screen.getByTestId('ic-party-view-scenarios-not-read')).toBeTruthy())
    expect(screen.getByTestId('ic-party-view-scenarios-not-read').textContent).toBe('Showing the first 8 of 11 branched scenarios.')
  })
})
