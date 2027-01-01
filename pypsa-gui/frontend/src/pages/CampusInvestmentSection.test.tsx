// The investment section of the campus electrical panel (plan C9). It holds the
// panel to what the backend sent:
// - the table of what was bought, one row per need, in euro with thousands separators;
// - the unresolved needs, highlighted, each with its reason;
// - the escalation history, collapsed until opened;
// - the electrical cost per period beside the hub's own system cost, their sum and
//   the electrical share, or the electrical cost alone when the hub's cannot be had;
// - who pays the bay of the grid connection;
// - the compliance table re-checked with the assets replacing "not re-checked";
// - nothing at all when the run did not invest.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { CampusMilp, CampusState, CampusResults, CostBasis, InvestmentRow, MilpResults, TapRow } from '../api/campusElectrical'
import CampusElectricalPanel from './campusTestParts'
import { formatEur } from './CampusInvestmentSection'

const store = vi.hoisted(() => ({ currentProject: 'Hub A' as string | null }))
vi.mock('../store/uiStore', () => ({
  // improvePrefill subscribes to the store at import (#1757).
  useUIStore: Object.assign((sel: (s: { currentProject: string | null }) => unknown) => sel({ currentProject: store.currentProject }), { subscribe: () => () => {} }),
}))

const api = vi.hoisted(() => ({
  state: vi.fn(), draft: vi.fn(), save: vi.fn(), run: vi.fn(), gridCodes: vi.fn(),
  library: vi.fn(), saveLibrary: vi.fn(), resetLibrary: vi.fn(),
  startMilp: vi.fn(), milpStatus: vi.fn(), cancelMilp: vi.fn(),
}))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const row = (over: Partial<InvestmentRow>): InvestmentRow => ({
  need: 'transformer GRID_IMPORT', library_id: 'TR_110_20_63', kind: 'transformer', units: 1, length_km: null,
  invest_period: 2030, capex_eur: 2_150_000, opex_eur_per_a: 32_250, annualised_eur_per_a: 193_519.65,
  existing: false, status: 'chosen', reason: null, ...over,
})

const results = (over: Partial<CampusResults> = {}): CampusResults => ({
  selection: [{ period: 2030, hour: 158, reasons: ['max_consumption_mw'] }],
  transformers: [], compensation: [], short_circuit: [],
  compliance: [
    { check: 'pcc_reactive', status_as_is: 'fail', status_with_measures: 'pass', value: 16.75, limit: 13.15,
      unit: 'Mvar', worst_period: 2030, worst_hour: 158, clause: 'agreement', source: 'assumed', detail: 'recommended' },
    { check: 'pcc_voltage', status_as_is: 'pass', status_with_measures: 'not_rechecked', value: 1.0, limit: 0.9,
      unit: 'pu', worst_period: 2030, worst_hour: 0, clause: 'DCC Annex II', source: 'code', detail: 'as is detail' },
  ],
  requirement: { q_limit_mvar: 13.15, clause: 'agreement', source: 'assumed', profile: 'eu_rfg_dcc_ce', pf: 0.95,
                 p_ref_mw: 40, p_ref_from: 'peak' },
  investment: [
    row({}),
    row({ need: 'switchgear GRID', library_id: 'SG_110_31p5', kind: 'switchgear', units: 2, capex_eur: 800_000,
          annualised_eur_per_a: 68_007.31 }),
    row({ need: 'cable CBL_1', library_id: 'CB_20_240', kind: 'cable', units: 2, length_km: 1.5, existing: true,
          status: 'kept', capex_eur: 0, annualised_eur_per_a: 0 }),
    row({ need: 'reactive', library_id: null, kind: 'none', units: 0, invest_period: 2030, capex_eur: 0,
          annualised_eur_per_a: 0, status: 'not_needed' }),
  ],
  cost: [{ period: 2030, capex_eur: 2_950_000, annualised_eur_per_a: 261_526.96 }],
  compliance_invested: [
    { check: 'pcc_reactive', status_as_is: 'fail', status_with_measures: 'pass', value: 16.75, limit: 13.15,
      unit: 'Mvar', worst_period: 2030, worst_hour: 158, clause: 'agreement', source: 'assumed',
      detail: 'as is: fails', value_with_measures: 11.93, detail_with_measures: 'with the assets: inside the band' },
    { check: 'pcc_voltage', status_as_is: 'pass', status_with_measures: 'pass', value: 1.0, limit: 0.9,
      unit: 'pu', worst_period: 2030, worst_hour: 0, clause: 'DCC Annex II', source: 'code',
      detail: 'as is detail', value_with_measures: 0.9794, detail_with_measures: 'worst at MV (intact)' },
    { check: 'cable_loading', status_as_is: 'pass', status_with_measures: 'pass', value: null, limit: 100,
      unit: '%', worst_period: null, worst_hour: null, clause: 'equipment rating', source: 'assumed',
      detail: 'no cable', value_with_measures: null, detail_with_measures: 'no cable' },
  ],
  history: [],
  unresolved: [],
  scope: { pcc_switchgear: 'campus' },
  ...over,
})

const stateWith = (res: CampusResults | null, over: Partial<CampusState> = {}): CampusState => ({
  campus_yaml: 'campus:\n  pcc: {bus: GRID}\n', skipped: [], profiles: { eu_rfg_dcc_ce: 'EU RfG' },
  settings: null, results: res, stale: false,
  hub_cost: { basis: 'per_period', per_period: { '2030': 1_000_000 }, total: 10_000_000 },
  hub_cost_reason: null, ...over,
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><CampusElectricalPanel /></QueryClientProvider>)
}

beforeEach(() => {
  store.currentProject = 'Hub A'
  vi.clearAllMocks()
  api.state.mockResolvedValue(stateWith(results()))
  api.gridCodes.mockResolvedValue({ shipped: {}, published: [], drafts: [], documents: [], extraction_available: false })
  api.milpStatus.mockResolvedValue(null)
  api.library.mockResolvedValue({ yaml: 'x: 1', is_default: true })
})
afterEach(() => cleanup())

describe('formatEur', () => {
  it.each([
    [193519.65, '€193,520'],
    [999_999, '€999,999'],
    [1_000_000, '€1.00 M'],
    [6_890_000, '€6.89 M'],
    [-2_500_000, '-€2.50 M'],
    [0, '€0'],
  ])('formats %s as %s', (v, out) => expect(formatEur(v)).toBe(out))

  it('shows a dash for a missing or non-finite number', () => {
    expect(formatEur(null)).toBe('—')
    expect(formatEur(NaN)).toBe('—')
  })
})

describe('investment: what was bought', () => {
  it('has one row per need with the asset, units, period, capex and annualised cost', async () => {
    renderPanel()
    const t = await screen.findByTestId('invest-transformer GRID_IMPORT')
    expect(t.textContent).toContain('TR 110 20 63')
    expect(within(t).getByTitle('TR_110_20_63').textContent).toBe('TR 110 20 63')
    expect(t.textContent).toContain('2030')
    expect(t.textContent).toContain('€2.15 M')
    expect(t.textContent).toContain('€193,520')
    expect(t.textContent).toContain('no')                         // existing
    const sg = screen.getByTestId('invest-switchgear GRID')
    expect(sg.textContent).toContain('SG 110 31p5')
    expect(sg.textContent).toContain('2')
    expect(sg.textContent).toContain('€800,000')
    expect(sg.textContent).toContain('€68,007')
  })

  it('marks an existing asset that was kept, and a need that needs nothing', async () => {
    renderPanel()
    const kept = await screen.findByTestId('invest-cable CBL_1')
    expect(kept.textContent).toContain('yes')
    expect(kept.textContent).toContain('kept')
    expect(kept.textContent).toContain('1.5 km')
    const none = screen.getByTestId('invest-reactive')
    expect(none.textContent).toContain('not needed')
    expect(none.textContent).toContain('—')
  })

  it('says costs are cited or assumed reference values, not quotes', async () => {
    renderPanel()
    const section = await screen.findByTestId('campus-investment')
    expect(section.textContent).toMatch(/reference values from cited public\s+sources \(marked Published source\) or assumed/i)
    expect(section.textContent).toMatch(/not quotes/i)
  })

  it('shows an item that is not costed without a price, never as €0, and says how many there are', async () => {
    api.state.mockResolvedValue(stateWith(results({
      not_costed: 2,
      investment: [row({}), row({
        need: 'cable CBL_2', library_id: null, kind: 'cable', units: 0, invest_period: null, capex_eur: null,
        opex_eur_per_a: null, annualised_eur_per_a: null, status: 'not_costed', action: null,
        reason: 'nothing to buy: loaded to at most 40.0 %',
      })],
    })))
    renderPanel()
    const line = await screen.findByTestId('invest-cable CBL_2')
    expect(line.textContent).toContain('not costed')
    expect(line.textContent).toContain('nothing to buy: loaded to at most 40.0 %')
    expect(line.textContent).not.toMatch(/€/)
    expect([...line.querySelectorAll('td')].slice(3, 8).map(c => c.textContent)).toEqual(['—', '—', '—', '—', '—'])
    expect(screen.getByTestId('invest-not-costed').textContent)
      .toBe('2 items have no cost and are not in these costs. The Investment table gives the reasons.')
  })

  it.each([
    [1, /^1 item has no cost and is not in these costs\. The .* gives the reason\.$/],
    [null, /^This run did not record which items have no cost\./],
    [undefined, /^This run did not record which items have no cost\./],
  ])('says how many items the costs leave out (%s)', async (count, words) => {
    api.state.mockResolvedValue(stateWith(results({ not_costed: count })))
    renderPanel()
    expect((await screen.findByTestId('invest-not-costed')).textContent).toMatch(words)
  })

  it('says nothing about items left out when there are none', async () => {
    api.state.mockResolvedValue(stateWith(results({ not_costed: 0 })))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-not-costed')).toBeNull()
  })

  it('shows a status it does not know as it is', async () => {
    api.state.mockResolvedValue(stateWith(results({ investment: [row({ status: 'leased' as InvestmentRow['status'] })] })))
    renderPanel()
    expect((await screen.findByTestId('invest-transformer GRID_IMPORT')).textContent).toContain('leased')
  })

  it('says who pays the bay of the grid connection: the campus', async () => {
    renderPanel()
    expect((await screen.findByTestId('invest-scope')).textContent).toBe('Bay of the grid connection: costed to the campus')
  })

  it('says who pays the bay of the grid connection: the grid operator', async () => {
    api.state.mockResolvedValue(stateWith(results({ scope: { pcc_switchgear: 'grid_operator' } })))
    renderPanel()
    expect((await screen.findByTestId('invest-scope')).textContent)
      .toBe('Bay of the grid connection: paid by the grid operator, not costed')
  })

  it('says where the reason for more bays than connections is, when it bought a board', async () => {
    renderPanel()
    expect((await screen.findByTestId('invest-bays')).textContent)
      .toBe('Why a board has more bays than connections is in the equipment schedule.')
    cleanup()
    api.state.mockResolvedValue(stateWith(results({ investment: [row({})] })))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-bays')).toBeNull()
  })

  it('shows no scope line when the backend reports none', async () => {
    api.state.mockResolvedValue(stateWith(results({ scope: null })))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-scope')).toBeNull()
  })

  it('is absent when the run did not invest', async () => {
    api.state.mockResolvedValue(stateWith(results({
      investment: null, cost: null, compliance_invested: null, history: null, unresolved: null, scope: null,
    })))
    renderPanel()
    await screen.findByTestId('compliance-pcc_reactive')
    expect(screen.queryByTestId('campus-investment')).toBeNull()
  })
})

// Part three, D1a: the rate and the money year the costs stand on, in one plain line.
const basis = (over: Partial<CostBasis> = {}): CostBasis => ({
  discount_rate: 0.07, discount_rate_from: 'asset library', price_year: 2026, price_year_from: 'asset library',
  library_price_year: 2026, price_year_mismatch: false, currency: 'EUR', ...over,
})

describe('investment: the cost basis', () => {
  it('says the rate and the price year, and where each came from', async () => {
    api.state.mockResolvedValue(stateWith(results({ cost_basis: basis() })))
    renderPanel()
    expect((await screen.findByTestId('invest-cost-basis')).textContent)
      .toBe('Annualised at 7 % (from asset library); costs in 2026 money (from asset library).')
    expect(screen.queryByTestId('invest-price-year-mismatch')).toBeNull()
  })

  it('names the project as the source of the rate and the year', async () => {
    api.state.mockResolvedValue(stateWith(results({ cost_basis: basis({
      discount_rate: 0.035, discount_rate_from: 'project solver config',
      price_year_from: 'project finance inputs',
    }) })))
    renderPanel()
    expect((await screen.findByTestId('invest-cost-basis')).textContent)
      .toBe('Annualised at 3.5 % (from project solver config); costs in 2026 money (from project finance inputs).')
    cleanup()
    api.state.mockResolvedValue(stateWith(results({ cost_basis: basis({
      discount_rate: 0.049, inflation_rate: 0.02, discount_rate_from: 'project solver config',
    }) })))
    renderPanel()
    expect((await screen.findByTestId('invest-cost-basis')).textContent)
      .toContain('Annualised at 4.9 % after 2 % inflation (from project solver config);')
  })

  it('says when the project states another money year, and that the investment case converts the costs when it can', async () => {
    const differs = (over: Partial<CostBasis>) => stateWith(results({ cost_basis: basis({
      discount_rate_from: 'project solver config', price_year: 2024, price_year_from: 'project finance inputs',
      price_year_mismatch: true, ...over,
    }) }))
    api.state.mockResolvedValue(differs({ case_converts: true }))
    renderPanel()
    const line = await screen.findByTestId('invest-cost-basis')
    expect(line.textContent).toContain('costs in 2026 money (from asset library)')   // what the library's costs are in
    const warn = screen.getByTestId('invest-price-year-mismatch')
    const said = "The project's finance inputs state 2024 money, but the library's costs are in 2026 money. "
      + 'This study uses them as they are.'
    expect(warn.textContent).toBe(`${said} The investment case converts them at its capex escalation.`)
    // A state, not an alarm (UX).
    expect(warn.getAttribute('role')).toBeNull()
    // A real case, one without a capex escalation, or a study read before the field: nothing is promised.
    for (const case_converts of [false, undefined]) {
      cleanup()
      api.state.mockResolvedValue(differs({ case_converts }))
      renderPanel()
      expect((await screen.findByTestId('invest-price-year-mismatch')).textContent).toBe(said)
    }
  })

  it('shows no line when the backend sent no basis', async () => {
    api.state.mockResolvedValue(stateWith(results({ cost_basis: null })))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-cost-basis')).toBeNull()
  })
})

describe('investment: unresolved needs and history', () => {
  it('highlights an unresolved need with its reason', async () => {
    const reason = 'campus_voltage: 0.88 pu; a reactive escalation did not reduce the excursion; needs a tap change'
    api.state.mockResolvedValue(stateWith(results({
      investment: [row({}), row({ need: 'reactive', library_id: null, kind: 'none', units: 0, capex_eur: 0,
                                  annualised_eur_per_a: 0, status: 'unresolved', reason })],
      unresolved: [{ need: 'reactive', reason }],
    })))
    renderPanel()
    const box = await screen.findByTestId('unresolved')
    expect(box.textContent).toContain('reactive')
    expect(box.textContent).toContain('needs a tap change')
    expect(box.getAttribute('role')).toBe('alert')
    expect(screen.getByTestId('invest-reactive').textContent).toContain('unresolved')
    expect(screen.getByTestId('invest-reactive').className).toMatch(/err|danger|red/)
    expect(screen.getByTestId('invest-transformer GRID_IMPORT').className).not.toMatch(/err|danger|red/)
  })

  it('a need that is open because two links may be one connection is not the library\'s fault, and has no price', async () => {
    const why = 'the project does not say whether the links “a” and “b” are one connection.'
    const open = { reason: `Not judged: ${why}`, not_judged: why }
    const none = { library_id: null, kind: 'none', units: 0, capex_eur: 0, annualised_eur_per_a: 0, status: 'unresolved' as const }
    api.state.mockResolvedValue(stateWith(results({
      investment: [row({ need: 'cable A', ...none, ...open }), row({ need: 'cable B', ...none, ...open }),
        row({ need: 'switchgear GRID', reason: `Bays: ${why}`, bays_as_drawn: 'Bays are counted for the links as drawn.' })],
      unresolved: [{ need: 'cable A', ...open }, { need: 'cable B', ...open }],
    })))
    renderPanel()
    const box = await screen.findByTestId('needs-not-judged')
    expect(box.textContent).toBe('2 needs are not judged: nothing is bought and no price is given'
      + 'cable A, cable B: The project does not say whether the links “a” and “b” are one connection.')
    expect(screen.queryByTestId('unresolved')).toBeNull()
    expect(document.body.textContent).toContain(
      'Without the 2 needs that are not judged. Switchgear bays are counted for the links as drawn.')
    // the reason stands once, in the box
    expect(screen.getByTestId('invest-switchgear GRID').textContent).toContain('Bays are counted for the links as drawn.')
    expect(screen.getByTestId('invest-switchgear GRID').textContent).not.toContain(why)
    const line = screen.getByTestId('invest-cable A')
    expect(line.textContent).not.toContain('0')
    expect(line.textContent).toMatch(/——no\s*not judged$/)
    expect(line.className).not.toMatch(/danger/)
  })

  it('shows no unresolved box when every need is met', async () => {
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('unresolved')).toBeNull()
  })

  it('keeps the escalation history collapsed, with its count, until opened', async () => {
    api.state.mockResolvedValue(stateWith(results({
      history: [{ iteration: 1, need: 'transformer GRID_IMPORT', from: 'TR_110_20_40', to: 'TR_110_20_63',
                  check: 'transformer_loading', detail: '104 % at h158' }],
    })))
    renderPanel()
    const details = (await screen.findByTestId('invest-history')) as HTMLDetailsElement
    expect(details.open).toBe(false)
    expect(within(details).getByText(/Escalation history \(1\)/)).toBeTruthy()
    await userEvent.click(within(details).getByText(/Escalation history/))
    expect(details.open).toBe(true)
    expect(details.textContent).toContain('TR_110_20_40')
    expect(details.textContent).toContain('TR_110_20_63')
    expect(details.textContent).toContain('104 % at h158')
  })

  it('shows the sentence of the cable rule without the name of the check', async () => {
    const detail = 'the chosen cable no longer passes: CB1, 2 x C400, uses 104.3 % of its usable current'
    api.state.mockResolvedValue(stateWith(results({
      history: [{ iteration: 1, need: 'cable CB1', from: 'A', to: 'B', check: 'cable_rule', detail }],
    })))
    renderPanel()
    const details = await screen.findByTestId('invest-history')
    expect(details.textContent).toContain(`— ${detail}`)
    expect(details.textContent).not.toContain('cable_rule')
  })

  it('says there was no escalation when the history is empty', async () => {
    renderPanel()
    expect((await screen.findByTestId('invest-history')).textContent).toMatch(/Escalation history \(0\)/)
    expect(screen.getByTestId('invest-history').textContent).toMatch(/no escalation/i)
  })
})

describe('investment: cost per period beside the hub', () => {
  it('shows the electrical annualised cost, the hub system cost, their sum and the electrical share', async () => {
    renderPanel()
    const r = await screen.findByTestId('cost-2030')
    expect(r.textContent).toContain('€2.95 M')                     // capex invested
    expect(r.textContent).toContain('€261,527')                    // electrical, annualised
    expect(r.textContent).toContain('€1.00 M')                     // hub
    expect(r.textContent).toContain('€1.26 M')                     // sum
    expect(r.textContent).toContain('20.7 %')                      // 261527 / 1261527
  })

  it('uses the hub total, labelled as solved, for a single-period project', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      hub_cost: { basis: 'single_period', per_period: null, total: 2_000_000 },
    }))
    renderPanel()
    const r = await screen.findByTestId('cost-2030')
    expect(r.textContent).toContain('€2.00 M')
    expect(r.textContent).toContain('11.6 %')                      // 261527 / 2261527
    expect(screen.getByTestId('campus-investment').textContent).toMatch(/single period.*cost as solved/i)
  })

  it('shows the total alone, labelled, when the project has several periods but only a total', async () => {
    api.state.mockResolvedValue(stateWith(results({
      cost: [{ period: 2030, capex_eur: 1, annualised_eur_per_a: 100_000 }, { period: 2040, capex_eur: 2, annualised_eur_per_a: 150_000 }],
    }), { hub_cost: { basis: 'single_period', per_period: null, total: 5_000_000 } }))
    renderPanel()
    const section = await screen.findByTestId('campus-investment')
    expect(section.textContent).toMatch(/no per-period split/i)
    expect(section.textContent).toContain('€5.00 M')
    expect(screen.getByTestId('cost-2030').textContent).not.toContain('%')
    expect(screen.getByTestId('cost-2040').textContent).toContain('€150,000')
  })

  it('shows a dash for a period the hub has no figure for', async () => {
    api.state.mockResolvedValue(stateWith(results({
      cost: [{ period: 2030, capex_eur: 1, annualised_eur_per_a: 100_000 }, { period: 2040, capex_eur: 2, annualised_eur_per_a: 150_000 }],
    }), { hub_cost: { basis: 'per_period', per_period: { '2030': 900_000 }, total: 1 } }))
    renderPanel()
    expect((await screen.findByTestId('cost-2030')).textContent).toContain('10.0 %')
    const r = screen.getByTestId('cost-2040')
    expect(r.textContent).toContain('€150,000')
    expect(r.textContent).not.toContain('%')
  })

  it('says why the hub cost is missing and shows the electrical cost alone', async () => {
    api.state.mockResolvedValue(stateWith(results(), { hub_cost: null, hub_cost_reason: 'no cost statistics' }))
    renderPanel()
    const r = await screen.findByTestId('cost-2030')
    expect(r.textContent).toContain('€261,527')
    expect(r.textContent).not.toContain('%')
    expect(screen.getByTestId('campus-investment').textContent).toMatch(/hub system cost is not available: no cost statistics/i)
  })

  it('labels the cost as reported alongside, not part of the hub optimisation', async () => {
    renderPanel()
    expect((await screen.findByTestId('campus-investment')).textContent)
      .toMatch(/reported alongside the hub's cost; the hub's optimisation is unchanged/i)
  })
})

describe('compliance with the investment', () => {
  it('replaces "not re-checked" with the re-solved result and value', async () => {
    renderPanel()
    const v = await screen.findByTestId('compliance-pcc_voltage')
    expect(v.textContent).not.toContain('not re-checked')
    expect(v.textContent).toContain('0.979')                       // value_with_measures
    expect(v.textContent).toContain('worst at MV (intact)')
    const q = screen.getByTestId('compliance-pcc_reactive')
    expect(q.textContent).toContain('11.93')
    expect(q.textContent).toContain('with the assets: inside the band')
    expect(screen.getByTestId('compliance-cable_loading').textContent).toContain('Cable loading')
  })

  it('keeps the recommendation and "not re-checked" when the run did not invest', async () => {
    api.state.mockResolvedValue(stateWith(results({
      investment: null, cost: null, compliance_invested: null, history: null, unresolved: null, scope: null,
    })))
    renderPanel()
    const v = await screen.findByTestId('compliance-pcc_voltage')
    expect(v.textContent).toContain('not re-checked')
    expect(v.textContent).toContain('as is detail')
    await waitFor(() => expect(screen.queryByTestId('compliance-cable_loading')).toBeNull())
  })

  it('shows each re-solved value with its own worst hour and case, never the as-is hour', async () => {
    // the browser run's case: as is worst at h158, re-checked worst at h117 in the outage of SITE_TRANSFO
    const base = results()
    api.state.mockResolvedValue(stateWith(results({
      compliance_invested: [...base.compliance_invested!, {
        check: 'campus_voltage', status_as_is: 'fail', status_with_measures: 'pass', value: 0.884, limit: 0.9,
        unit: 'pu', worst_period: 2030, worst_hour: 158, worst_case: 'N-1:SITE_TRANSFO', clause: 'design',
        source: 'assumed', detail: 'as is', value_with_measures: 0.9003, detail_with_measures: 'worst at IT_BUS',
        worst_period_with_measures: 2030, worst_hour_with_measures: 117, worst_case_with_measures: 'N-1:SITE_TRANSFO',
      }],
    })))
    renderPanel()
    const cell = await screen.findByTestId('compliance-worst-campus_voltage')
    expect(cell.textContent).toBe('0.900 pu 2030 · h117 · N-1:SITE_TRANSFO')
    expect(cell.textContent).not.toContain('h158')
  })

  it('gives no hour beside a re-solved value from a run that did not keep it', async () => {
    renderPanel()
    const cell = await screen.findByTestId('compliance-worst-pcc_reactive')
    expect(cell.textContent).toContain('11.93')
    expect(cell.textContent).not.toContain('h158')
  })

  it('shows the as-is value with its own hour and case when the run did not invest', async () => {
    const base = results()
    api.state.mockResolvedValue(stateWith(results({
      compliance: [...base.compliance, {
        check: 'transformer_loading', status_as_is: 'fail', status_with_measures: 'pass', value: 112.5, limit: 100,
        unit: '%', worst_period: 2030, worst_hour: 158, worst_case: 'N-1:TR1', clause: 'equipment rating',
        source: 'assumed', detail: 'worst TR2 (N-1:TR1)' }],
      investment: null, cost: null, compliance_invested: null, history: null, unresolved: null, scope: null,
    })))
    renderPanel()
    expect((await screen.findByTestId('compliance-worst-transformer_loading')).textContent)
      .toBe('112.500 % 2030 · h158 · N-1:TR1')
  })

  it('shows the whole band as the limit of a voltage row, and the single limit otherwise', async () => {
    const base = results()
    api.state.mockResolvedValue(stateWith(results({
      compliance_invested: base.compliance_invested!.map(c => (c.check === 'pcc_voltage'
        ? { ...c, limit: 0.9, limit_min: 0.9, limit_max: 1.118 } : c)),
    })))
    renderPanel()
    expect((await screen.findByTestId('compliance-limit-pcc_voltage')).textContent).toBe('0.900–1.118 pu')
    expect(screen.getByTestId('compliance-limit-pcc_reactive').textContent).toBe('13.150 Mvar')
  })

  it('shows the single limit of a voltage row from a run before the band was kept', async () => {
    renderPanel()
    expect((await screen.findByTestId('compliance-limit-pcc_voltage')).textContent).toBe('0.900 pu')
  })

  it('says in the header that the with-assets column is an AC re-solve', async () => {
    renderPanel()
    expect((await screen.findByText(/With the assets \(AC re-solved\)/))).toBeTruthy()
  })
})


describe('the hours the purchases were checked at', () => {
  it('says that every hour of the project was checked', async () => {
    api.state.mockResolvedValue(stateWith(results({ scope: { pcc_switchgear: 'campus', hours_total: 168 } })))
    renderPanel()
    expect((await screen.findByTestId('invest-hours')).textContent).toBe('Checked at every hour of the project (168).')
    expect(screen.queryByTestId('invest-out-of-date')).toBeNull()
  })

  it('says how many hours have no solution, and claims nothing for them', async () => {
    api.state.mockResolvedValue(stateWith(results({ scope: { pcc_switchgear: 'campus', hours_total: 168, hours_judged: 167 } })))
    renderPanel()
    expect((await screen.findByTestId('invest-hours')).textContent).toBe(
      "Checked at 167 of the project's 168 hours. 1 hour has no load flow solution, so it does not count as passed.")
  })

  it('reads purchases checked at the critical hours only as out of date', async () => {
    api.state.mockResolvedValue(stateWith(results({ investment_out_of_date: true })))
    renderPanel()
    expect((await screen.findByTestId('invest-out-of-date')).textContent).toMatch(/^Out of date: .*another hour/)
    expect(screen.queryByTestId('invest-hours')).toBeNull()
  })
})

describe('the joint optimisation beside the least-cost choice', () => {
  const milpResults = (over: Partial<MilpResults> = {}): MilpResults => ({
    investment: [row({ library_id: 'TR_110_20_50', capex_eur: 1_800_000, annualised_eur_per_a: 150_000 }),
                 row({ need: 'reactive', library_id: null, kind: 'none', units: 0, capex_eur: 0,
                       annualised_eur_per_a: 0, status: 'not_needed' })],
    cost: [{ period: 2030, capex_eur: 1_800_000, annualised_eur_per_a: 150_000 }],
    compliance_invested: [],
    history: [
      { iteration: 0, cost: 261_526.96, feasible: true, accepted: true, choice: 'transformer GRID_IMPORT: 1 x TR63',
        note: 'the least-cost choice, re-solved as the warm start' },
      { iteration: 1, cost: 150_000, feasible: true, accepted: true, choice: 'transformer GRID_IMPORT: 1 x TR50', note: '' },
    ],
    comparison: [
      { need: 'transformer GRID_IMPORT', c8_choice: '1 x TR_110_20_63', milp_choice: '1 x TR_110_20_50',
        c8_annualised_eur_per_a: 193_519.65, milp_annualised_eur_per_a: 150_000 },
      { need: 'reactive', c8_choice: 'none', milp_choice: 'none', c8_annualised_eur_per_a: 0,
        milp_annualised_eur_per_a: 0 },
    ],
    summary: { method: 'milp', fallback: false, reason: '', stop: 'converged', c8_cost: 261_526.96,
               milp_cost: 150_000, c8_feasible: true, iterations: 1 },
    fallback: null,
    stop: 'converged',
    ...over,
  })
  const withMilp = (milp: Partial<CampusMilp> & { results: MilpResults | null }) =>
    stateWith(results(), { milp: { status: null, stale: false, ...milp } })

  it('is absent before a joint optimisation has finished', async () => {
    api.state.mockResolvedValue(withMilp({ results: null }))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('campus-milp')).toBeNull()
  })

  it('shows its cost against the least cost, need by need, and its purchases', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults() }))
    renderPanel()
    const block = await screen.findByTestId('campus-milp')
    expect(within(block).getByTestId('milp-summary').textContent)
      .toMatch(/Joint optimisation €150,000\/a against least cost €261,527\/a, €111,527\/a less\. 1 iteration after the warm start, converged/)
    const t = within(block).getByTestId('milp-compare-transformer GRID_IMPORT').textContent!
    expect(t).toContain('1 x TR_110_20_63')
    expect(t).toContain('€193,520')
    expect(t).toContain('1 x TR_110_20_50')
    expect(t).toContain('€150,000')
    expect(within(block).getByTestId('milp-invest-transformer GRID_IMPORT').textContent).toContain('TR 110 20 50')
    // the least-cost table is untouched
    expect(screen.getByTestId('invest-transformer GRID_IMPORT').textContent).toContain('TR 110 20 63')
    expect(within(block).queryByTestId('milp-fallback')).toBeNull()
    expect(within(block).queryByTestId('milp-cancelled')).toBeNull()
  })

  it('says that every hour was checked and for how many hours the choice was made', async () => {
    const summary = { ...milpResults().summary, hours_total: 168, hours_in_set: 19, rounds: 2, seconds: 610, limit_rounds: 5,
                      limit_seconds: 3600, plant_from: 'joint' as const }
    api.state.mockResolvedValue(withMilp({ results: milpResults({ summary }) }))
    renderPanel()
    expect((await screen.findByTestId('milp-hours')).textContent).toBe(
      'The purchase shown is from the joint optimisation. It was checked at every hour of the project (168). The joint '
      + 'optimisation chose for 19 of these hours, in 2 of at most 5 rounds, so its cost is optimal for those 19 hours only.')
  })

  it('names the least-cost choice when it stands, without a claim on its cost', async () => {
    const summary = { ...milpResults().summary, hours_total: 168, hours_in_set: 15, rounds: 1, limit_rounds: 5,
                      plant_from: 'least_cost' as const, stop: 'limit' as const }
    api.state.mockResolvedValue(withMilp({ results: milpResults({ summary, stop: 'limit' }) }))
    renderPanel()
    const text = (await screen.findByTestId('milp-hours')).textContent!
    expect(text).toContain('is from the least-cost choice')
    expect(text).toMatch(/in 1 of at most 5 rounds\.$/)
    expect(screen.getByTestId('milp-summary').textContent).toContain('stopped at the search limit')
  })

  it('reads a result from before every hour was checked as out of date', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults() }))
    renderPanel()
    expect((await screen.findByTestId('milp-hours')).textContent).toMatch(/^Out of date: .*critical hours only/)
  })

  it('gives an older result one reason for being out of date', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults(), stale: true }))
    renderPanel()
    await screen.findByTestId('milp-hours')
    expect(screen.queryByTestId('milp-stale')).toBeNull()
  })

  it("says the margin rule is the owner's, never met by inverter Q, and that costs are not quotes", async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults() }))
    renderPanel()
    const block = await screen.findByTestId('campus-milp')
    expect(block.textContent).toMatch(/20 % design margin is the owner's rule/)
    expect(block.textContent).toMatch(/never met\s+by extra inverter reactive power/)
    expect(block.textContent).toMatch(/reference values, not quotes/)
  })

  it.each([
    [4, /^4 items have no cost and are not in these costs\. The table below gives the reasons\.$/],
    [undefined, /did not record which items have no cost\. Run the joint optimisation again to see them\.$/],
  ])('says how many items its cost leaves out (%s)', async (count, words) => {
    api.state.mockResolvedValue(withMilp({ results: milpResults({ not_costed: count }) }))
    renderPanel()
    expect((await screen.findByTestId('milp-not-costed')).textContent).toMatch(words)
  })

  it('labels a fallback to the least-cost choice with its reason', async () => {
    const reason = 'no AC-feasible point is cheaper than the least-cost choice (261,527 against 261,527 per year)'
    api.state.mockResolvedValue(withMilp({ results: milpResults({
      fallback: reason, summary: { ...milpResults().summary, fallback: true, milp_cost: 261_526.96 } }) }))
    renderPanel()
    const fb = await screen.findByTestId('milp-fallback')
    expect(fb.textContent).toContain('least-cost choice kept')
    expect(fb.textContent).toContain(reason)
    expect(screen.getByTestId('milp-summary').textContent).not.toMatch(/less/)
  })

  it('labels a cancelled job, with the best choice found or the least-cost one kept', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults({ stop: 'cancelled',
      summary: { ...milpResults().summary, stop: 'cancelled' } }) }))
    const first = renderPanel()
    expect((await screen.findByTestId('milp-cancelled')).textContent).toMatch(/best choice found so far/)
    expect(screen.getByTestId('milp-summary').textContent).toMatch(/cancelled/)
    first.unmount()
    api.state.mockResolvedValue(withMilp({ results: milpResults({ stop: 'cancelled', fallback: 'cancelled after 0 iteration(s)',
      summary: { ...milpResults().summary, stop: 'cancelled', fallback: true } }) }))
    renderPanel()
    expect((await screen.findByTestId('milp-cancelled')).textContent).toMatch(/least-cost choice is kept/)
  })

  it('keeps the iteration history collapsed, with its count, until opened', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults() }))
    renderPanel()
    const details = (await screen.findByTestId('milp-history')) as HTMLDetailsElement
    expect(details.open).toBe(false)
    expect(details.textContent).toContain('Iteration history (warm start + 1 iteration)')
    await userEvent.click(within(details).getByText('Iteration history (warm start + 1 iteration)'))
    expect(details.open).toBe(true)
    expect(details.textContent).toContain('1. €150,000/a, AC-feasible, accepted — transformer GRID_IMPORT: 1 x TR50')
    expect(details.textContent).toContain('Warm start: €261,527/a, AC-feasible, accepted')
  })

  it('counts a history without a warm start as iterations only', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults({ history: [] }) }))
    renderPanel()
    expect((await screen.findByTestId('milp-history')).textContent).toContain('Iteration history (0 iterations)')
  })

  it('says nothing of an internal plan step in the summary, the fallback or the notes', async () => {
    api.state.mockResolvedValue(withMilp({ results: milpResults() }))
    renderPanel()
    const block = await screen.findByTestId('campus-milp')
    await userEvent.click(within(block).getByText(/Iteration history/))
    expect(block.textContent).not.toMatch(/\bC(8|11|12)\b/)
  })

  it('warns when the least-cost run it was based on has changed', async () => {
    const summary = { ...milpResults().summary, hours_total: 168, hours_in_set: 19 }
    api.state.mockResolvedValue(withMilp({ results: milpResults({ summary }), stale: true }))
    renderPanel()
    expect((await screen.findByTestId('milp-stale')).textContent).toMatch(/has changed since/)
  })

  it('names no change when only the app now solves it more accurately', async () => {
    const summary = { ...milpResults().summary, hours_total: 168, hours_in_set: 19 }
    api.state.mockResolvedValue(withMilp({ results: milpResults({ summary }), stale: true, only_rules_changed: true }))
    renderPanel()
    expect((await screen.findByTestId('milp-stale')).textContent).toBe('Out of date: the app now solves this more '
      + 'accurately. Run the joint optimisation again before using these numbers.')
  })
})

describe('investment: units added next to an existing transformer group (plan C13)', () => {
  const added = () => results({
    investment: [
      row({ need: 'transformer TR1+TR2', library_id: null, kind: 'keep', units: 2, capex_eur: 0,
            annualised_eur_per_a: 0, existing: true, status: 'kept', reason: '', action: 'keep' }),
      row({ need: 'transformer TR1+TR2', library_id: 'TR_110_20_20', units: 1, capex_eur: 550_000,
            annualised_eur_per_a: 37_550, action: 'add',
            reason: 'added in parallel with TR1, TR2 (existing); vector group assumed compatible (not given)' }),
      row({ need: 'transformer TR3', library_id: 'TR_110_20_63', units: 2, action: 'replace' }),
      row({ need: 'reactive', library_id: null, kind: 'none', units: 0, capex_eur: 0, annualised_eur_per_a: 0,
            status: 'not_needed', action: null }),
    ],
    scope: {
      pcc_switchgear: 'campus',
      parallel: {
        ratio_tol: { value: 0.005, source: 'assumed', note: 'n' }, uk_tol: { value: 0.1, source: 'assumed', note: 'n' },
        step_tol_pct: { value: 0.1, source: 'assumed', note: 'n' }, unknown_vector_group: 'assume_compatible',
        rating_ratio: 'not limited',
      },
    },
  })

  it('shows what each row does: the kept units and the added ones, beside a replacement', async () => {
    api.state.mockResolvedValue(stateWith(added()))
    renderPanel()
    const [keep, add] = await screen.findAllByTestId('invest-transformer TR1+TR2')
    expect(within(keep).getByTestId('invest-action').textContent).toBe('keep')
    expect(keep.textContent).toContain('yes')
    expect(within(add).getByTestId('invest-action').textContent).toBe('add')
    expect(add.textContent).toContain('TR 110 20 20')
    expect(add.textContent).toContain('€550,000')
    expect(within(screen.getByTestId('invest-transformer TR3')).getByTestId('invest-action').textContent)
      .toBe('replace')
    expect(within(screen.getByTestId('invest-reactive')).getByTestId('invest-action').textContent).toBe('—')
  })

  it('shows the reason of an added unit, its assumption included', async () => {
    api.state.mockResolvedValue(stateWith(added()))
    renderPanel()
    const [keep, add] = await screen.findAllByTestId('invest-transformer TR1+TR2')
    expect(within(add).getByTestId('invest-reason').textContent)
      .toBe('added in parallel with TR1, TR2 (existing); vector group assumed compatible (not given)')
    expect(within(keep).queryByTestId('invest-reason')).toBeNull()                 // nothing to say
  })

  it('shows why a group was replaced and what it replaced, with its commissioning year', async () => {
    const reason = 'replaces GRID_IMPORT (in service since 2015): 1 x 50 MVA as is, 52.33 MVA a unit needed with '
      + 'the 20 % design margin'
    api.state.mockResolvedValue(stateWith(results({ investment: [row({ action: 'replace', reason })] })))
    renderPanel()
    const r = await screen.findByTestId('invest-transformer GRID_IMPORT')
    expect(within(r).getByTestId('invest-reason').textContent).toBe(reason)
  })

  it('does not repeat an unresolved reason in the table: the alert lists it', async () => {
    api.state.mockResolvedValue(stateWith(results({
      investment: [row({ status: 'unresolved', reason: 'no library transformer', action: 'buy' })],
      unresolved: [{ need: 'transformer GRID_IMPORT', reason: 'no library transformer' }],
    })))
    renderPanel()
    const r = await screen.findByTestId('invest-transformer GRID_IMPORT')
    expect(within(r).queryByTestId('invest-reason')).toBeNull()
    expect(screen.getByTestId('unresolved').textContent).toContain('no library transformer')
  })

  it('states the rules a unit added in parallel had to meet, all assumed', async () => {
    api.state.mockResolvedValue(stateWith(added()))
    renderPanel()
    const line = (await screen.findByTestId('invest-parallel')).textContent ?? ''
    expect(line).toContain('impedance within ±10 %')
    expect(line).toContain('no-load ratio within ±0.5 %')
    expect(line).toContain('tap steps within 0.1 point')
    expect(line).toContain('an unknown vector group is assumed compatible and flagged')
    expect(line).toContain('no limit on the rating ratio')
    expect(line).toMatch(/assumed/)
  })

  it('says a vector group that is not given is refused when the rules say so', async () => {
    const res = added()
    res.scope = { ...res.scope!, parallel: { ...res.scope!.parallel!, unknown_vector_group: 'refuse' } }
    api.state.mockResolvedValue(stateWith(res))
    renderPanel()
    expect((await screen.findByTestId('invest-parallel')).textContent)
      .toContain('an unknown vector group is refused')
  })

  it('reads a run from before these rules: no action, no rules line', async () => {
    renderPanel()
    const t = await screen.findByTestId('invest-transformer GRID_IMPORT')
    expect(within(t).getByTestId('invest-action').textContent).toBe('—')
    expect(screen.queryByTestId('invest-parallel')).toBeNull()
  })
})

describe('investment: on-load taps set per hour and case (plan C15)', () => {
  const tap = (over: Partial<TapRow>): TapRow => ({
    period: 2030, hour: 158, case: 'intact', transformer: 'TR1', group: 'TR1+TR2', tap_pos: 0, ratio_pct: 100,
    moved_by: 0, ...over,
  })
  const tapped = (over: Partial<CampusResults> = {}) => results({
    taps: [
      tap({}), tap({ transformer: 'TR2' }),
      tap({ hour: 19, tap_pos: -3, ratio_pct: 95.5, moved_by: -3 }), tap({ hour: 19, transformer: 'TR2', tap_pos: -3,
                                                                            ratio_pct: 95.5, moved_by: -3 }),
      tap({ hour: 19, case: 'N-1:TR1', transformer: 'TR2', tap_pos: -5, ratio_pct: 92.5, moved_by: -5 }),
    ],
    tap_hours_moved: 1,
    selection: [{ period: 2030, hour: 158, reasons: ['max_consumption_mw'] },
                { period: 2030, hour: 19, reasons: ['max_import_q_mvar'] }],
    scope: { pcc_switchgear: 'campus', pcc_tap_control: 'campus', hours_total: 168 },
    ...over,
  })

  it('says how the taps act, how many hours moved one and who moves the PCC taps', async () => {
    api.state.mockResolvedValue(stateWith(tapped()))
    renderPanel()
    const line = (await screen.findByTestId('invest-taps-summary')).textContent
    expect(line).toContain('set per hour and per case')
    expect(line).toContain('an N-1 case after the tap changers act, the reactive dispatch held')
    expect(line).toContain('1 of the 168 hours moved a tap')
    expect((await screen.findByTestId('invest-tap-scope')).textContent)
      .toBe('PCC transformer taps: moved by the campus')
  })

  it('says when it shows only the positions that moved furthest', async () => {
    api.state.mockResolvedValue(stateWith(tapped({ tap_positions: 52_560 })))
    renderPanel()
    expect((await screen.findByTestId('invest-taps')).querySelector('summary')!.textContent)
      .toMatch(/^Tap positions \(the \d+ that moved furthest, of 52560\)$/)
  })

  it('names the grid operator when it holds the PCC taps', async () => {
    api.state.mockResolvedValue(stateWith(tapped({ scope: { pcc_switchgear: 'campus', pcc_tap_control: 'grid_operator' } })))
    renderPanel()
    expect((await screen.findByTestId('invest-tap-scope')).textContent)
      .toBe("PCC transformer taps: held by the grid operator at the campus file's position")
  })

  it('keeps the tap table collapsed until opened, one row per hour, case and transformer', async () => {
    api.state.mockResolvedValue(stateWith(tapped()))
    renderPanel()
    const box = (await screen.findByTestId('invest-taps')) as HTMLDetailsElement
    expect(box.open).toBe(false)
    expect(within(box).getByText('Tap positions (5)')).toBeTruthy()
    const n1 = within(box).getByTestId('tap-2030-19-N-1:TR1-TR2')
    expect(n1.textContent).toContain('-5')
    expect(n1.textContent).toContain('92.5 %')
    expect(n1.className).toContain('font-medium')                  // a moved tap stands out
    expect(within(box).getByTestId('tap-2030-158-intact-TR1').className).not.toContain('font-medium')
  })

  it('says so when no transformer has tap data', async () => {
    api.state.mockResolvedValue(stateWith(tapped({ taps: [], tap_hours_moved: 0 })))
    renderPanel()
    expect((await screen.findByTestId('invest-taps-summary')).textContent)
      .toContain("No transformer has on-load tap data: every tap stays at the campus file's position")
    expect(screen.queryByTestId('invest-taps')).toBeNull()
  })

  it('shows nothing about taps for a run from before them', async () => {
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-taps-summary')).toBeNull()
    expect(screen.queryByTestId('invest-tap-scope')).toBeNull()
  })
})

describe('investment: replacement at the end of life (plan C14)', () => {
  const horizon = {
    period_years: { '2030': 10, '2040': 10, '2050': 10 },
    source: { '2030': 'project', '2040': 'project', '2050': 'assumed: the gap from the previous period' },
    horizon_end: 2060,
    notes: [
      'Replacements are reported, not ranked: candidates are ranked by annualised cost.',
      'TR1 (transformer K): no commissioning year; assumed: mid-life at the first period (commissioned 2010)',
    ],
  }
  const renewed = () => results({
    investment: [
      row({ need: 'transformer T1', library_id: 'TR_110_20_63', units: 2, capex_eur: 4_300_000, action: 'buy',
            purchase: 1, build_year: 2030, service_to: 2055, lineage: 'transformer T1|TR_110_20_63', replaces: null }),
      row({ need: 'transformer T1', library_id: 'TR_110_20_63', units: 2, capex_eur: 4_300_000, action: 'renew',
            invest_period: 2050, purchase: 2, build_year: 2055, service_to: 2060,
            lineage: 'transformer T1|TR_110_20_63', replaces: 'transformer T1|TR_110_20_63|1' }),
      row({ need: 'transformer K', library_id: 'TR_110_20_40', kind: 'keep', units: 1, capex_eur: 0,
            annualised_eur_per_a: 0, existing: true, status: 'kept', action: 'keep', purchase: 0, build_year: 2010,
            commissioned: 2010, commissioned_source: 'assumed: mid-life at the first period', service_to: 2050 }),
      row({ need: 'transformer K', library_id: 'TR_110_20_40', units: 1, capex_eur: 950_000, action: 'renew',
            invest_period: 2050, purchase: 1, build_year: 2050, service_to: 2060, reason: '',
            commissioned: 2010, commissioned_source: 'assumed: mid-life at the first period' }),
    ],
    cost: [
      { period: 2030, capex_eur: 4_300_000, capex_replacement_eur: 0, annualised_eur_per_a: 300_000 },
      { period: 2040, capex_eur: 0, capex_replacement_eur: 0, annualised_eur_per_a: 300_000 },
      { period: 2050, capex_eur: 5_250_000, capex_replacement_eur: 5_250_000, annualised_eur_per_a: 380_000 },
    ],
    scope: { pcc_switchgear: 'campus', horizon },
  })
  const perPeriodHub = { basis: 'per_period' as const, per_period: { '2030': 1e6, '2040': 1e6, '2050': 1e6 }, total: 3e7 }

  it('lists one row per purchase with the year it is bought, a renewal saying so', async () => {
    api.state.mockResolvedValue(stateWith(renewed(), { hub_cost: perPeriodHub }))
    renderPanel()
    const [first, again] = await screen.findAllByTestId('invest-transformer T1')
    expect(within(first).getByTestId('invest-action').textContent).toBe('buy')
    expect(within(first).getByTestId('invest-bought').textContent).toBe('2030')
    expect(within(again).getByTestId('invest-action').textContent).toBe('renew')
    expect(within(again).getByTestId('invest-bought').textContent).toBe('2055')
    expect(again.textContent).toContain('€4.30 M')
  })

  it('says when a kept existing asset went into service, and that the year is assumed', async () => {
    api.state.mockResolvedValue(stateWith(renewed(), { hub_cost: perPeriodHub }))
    renderPanel()
    const [keep, renew] = await screen.findAllByTestId('invest-transformer K')
    expect(within(keep).getByTestId('invest-bought').textContent).toBe('in service since 2010 (assumed)')
    expect(within(renew).getByTestId('invest-bought').textContent).toBe('2050')
  })

  it('shows the replacement part of each period capex', async () => {
    api.state.mockResolvedValue(stateWith(renewed(), { hub_cost: perPeriodHub }))
    renderPanel()
    const p2050 = await screen.findByTestId('cost-2050')
    expect(within(p2050).getByTestId('cost-replacement').textContent).toBe('€5.25 M')
    expect(within(screen.getByTestId('cost-2030')).getByTestId('cost-replacement').textContent).toBe('€0')
  })

  it('states the horizon, flags an assumed span and lists the notes', async () => {
    api.state.mockResolvedValue(stateWith(renewed(), { hub_cost: perPeriodHub }))
    renderPanel()
    const line = (await screen.findByTestId('invest-horizon')).textContent ?? ''
    expect(line).toContain('to 2060')
    expect(line).toContain('2030: 10 years')
    expect(line).toContain('2050: 10 years (assumed)')
    const notes = within(screen.getByTestId('invest-horizon-notes')).getAllByRole('listitem')
    expect(notes.map(n => n.textContent)).toEqual(horizon.notes)
  })

  it('reads a run from before it: no horizon line, no replacement column, the period as the year', async () => {
    renderPanel()
    const t = await screen.findByTestId('invest-transformer GRID_IMPORT')
    expect(within(t).getByTestId('invest-bought').textContent).toBe('2030')
    expect(screen.queryByTestId('invest-horizon')).toBeNull()
    expect(within(screen.getByTestId('cost-2030')).queryByTestId('cost-replacement')).toBeNull()
  })
})

// Owner decision 2026-10-12: the investment case takes the joint optimisation when it is
// fresh and found its own choice, else the least-cost run. The switch is never silent.
describe('wide tables scroll sideways instead of being clipped', () => {
  // A page section clips its overflow (rounded corners): at 1440 px with the
  // assistant open the investment table (about 880 px) sat in a 714 px section
  // and lost its Existing and Status columns, the tap table its Moved by.
  const scrolls = (el: HTMLElement) => {
    const wrap = el.closest('table')!.parentElement!
    expect(wrap.getAttribute('data-testid')).toBe('campus-table-scroll')
    expect(wrap.className).toContain('overflow-x-auto')
  }

  it('wraps the investment, tap, cost, comparison and joint-choice tables', async () => {
    const res = results({
      taps: [{ period: 2030, hour: 158, case: 'intact', transformer: 'TR1', group: 'TR1', tap_pos: -1,
               ratio_pct: 98.5, moved_by: -1 }],
      tap_hours_moved: 1,
    })
    api.state.mockResolvedValue(stateWith(res, { milp: { status: null, stale: false, results: {
      investment: [row({ library_id: 'TR_110_20_50' })], cost: [], compliance_invested: [], history: [],
      comparison: [{ need: 'transformer GRID_IMPORT', c8_choice: 'a', milp_choice: 'b', c8_annualised_eur_per_a: 1,
                     milp_annualised_eur_per_a: 1 }],
      summary: { method: 'milp', fallback: false, reason: '', stop: 'converged', c8_cost: 2, milp_cost: 1,
                 c8_feasible: true, iterations: 1 },
      fallback: null, stop: 'converged' } } }))
    renderPanel()
    scrolls(await screen.findByTestId('invest-transformer GRID_IMPORT'))
    scrolls(screen.getByTestId('tap-2030-158-intact-TR1'))
    scrolls(screen.getByTestId('cost-2030'))
    scrolls(screen.getByTestId('milp-compare-transformer GRID_IMPORT'))
    scrolls(screen.getByTestId('milp-invest-transformer GRID_IMPORT'))
  })
})

describe('which result feeds the investment case', () => {
  const milpOf = (over: Partial<MilpResults> = {}): MilpResults => ({
    investment: [], cost: [], compliance_invested: [], history: [], comparison: [],
    summary: { method: 'milp', fallback: false, reason: '', stop: 'converged', c8_cost: 2, milp_cost: 1,
               c8_feasible: true, iterations: 1 },
    fallback: null, stop: 'converged', ...over,
  })

  it('says the joint optimisation feeds it', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'milp', milp: { status: null, stale: false, results: milpOf() } }))
    renderPanel()
    const line = await screen.findByTestId('invest-ic-source')
    expect(line.textContent).toMatch(/^Investment case uses: joint optimisation \(MILP\)\.$/)
  })

  it('says why the investment case refuses the run, and stays usable', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: null, owner_assets_method: null, owner_assets_error: 'cable CB1: an unknown status' }))
    renderPanel()
    const line = await screen.findByTestId('invest-ic-error')
    expect(line.textContent).toMatch(/cannot take this study's purchases\. cable CB1: an unknown status\. Run the study again\.$/)
    expect(screen.queryByTestId('invest-ic-source')).toBeNull()
  })

  it('says the least cost feeds it when there is no joint optimisation', async () => {
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_count: 2, owner_assets_method: 'least_cost' }))
    renderPanel()
    const line = await screen.findByTestId('invest-ic-source')
    expect(line.textContent).toMatch(/^Investment case uses: least cost\.$/)
  })

  it.each([
    ['nothing said', undefined, 0, /is preliminary: .*Run the joint optimisation to its end\.$/],
    ['preliminary', true, 0, /is preliminary: .*Run the joint optimisation to its end\.$/],
    ['confirmed, needs unmet', false, 2, /^The cost of the campus equipment is incomplete: /],
    ['both: the unmet need comes before a joint optimisation', true, 1, /^The cost of the campus equipment is incomplete: .* It is also preliminary: no finished joint optimisation confirms it\.$/],
  ])('marks the cost: %s', async (_, preliminary, unmet, text) => {
    const r = results()
    r.unresolved = Array.from({ length: unmet }, () => ({ need: 'reactive', reason: 'none left' }))
    api.state.mockResolvedValue(stateWith(r, { owner_assets_count: 2, owner_assets_method: 'least_cost',
      owner_assets_preliminary: preliminary, owner_assets_unresolved: unmet }))
    renderPanel()
    const marks = await screen.findAllByTestId('invest-cost-marks')
    expect(marks).toHaveLength(2)
    for (const m of marks) expect(m.textContent).toMatch(text)
  })

  it('has no mark on a confirmed cost that meets every need', async () => {
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_count: 2, owner_assets_method: 'least_cost',
      owner_assets_preliminary: false, owner_assets_unresolved: 0 }))
    renderPanel()
    await screen.findByTestId('invest-ic-source')
    expect(screen.queryByTestId('invest-cost-marks')).toBeNull()
  })

  it('marks the least-cost table by its own unmet needs, not by the joint choice that the case uses', async () => {
    const r = results()
    r.unresolved = [{ need: 'reactive', reason: 'the curve' }]
    api.state.mockResolvedValue(stateWith(r, { owner_assets_count: 2, owner_assets_method: 'milp',
      owner_assets_preliminary: false, owner_assets_unresolved: 0 }))
    renderPanel()
    for (const m of await screen.findAllByTestId('invest-cost-marks')) expect(m.textContent).toMatch(/^The cost .* is incomplete/)
  })

  it('does not ask for a joint optimisation that has already ended', async () => {
    const milp = { status: null, stale: false, results: milpOf({ stop: 'converged' }) }
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_count: 2, owner_assets_preliminary: true, milp }))
    renderPanel()
    for (const m of await screen.findAllByTestId('invest-cost-marks')) {
      expect(m.textContent).toMatch(/is preliminary/)
      expect(m.textContent).not.toMatch(/Run the joint/)
    }
  })

  it('shows what the joint choice leaves open, with its own distance to the limit', async () => {
    const base = milpOf()
    const milp = { status: null, stale: false, results: { ...base,
      investment: [{ ...results().investment![0], need: 'reactive', status: 'unresolved' as const, reason: 'the curve allows 8 Mvar' }],
      scope: { pcc_switchgear: 'campus' as const, band_distance: [
        { direction: 'import' as const, mvar: 0.4, period: 2030, hour: 7, band_mvar: 10 }] } } }
    api.state.mockResolvedValue(stateWith(results(), { milp }))
    renderPanel()
    const block = await screen.findByTestId('campus-milp')
    expect(within(block).getByTestId('milp-unresolved').textContent).toBe('1 need the study could not meetreactive: the curve allows 8 Mvar')
    expect(within(block).getByTestId('invest-cost-marks').textContent).toMatch(/is incomplete/)
    expect(within(block).getByTestId('invest-band-distance').textContent).toMatch(/0.40 Mvar when the site draws reactive power \(2030, hour 7\)/)
  })

  it.each([
    [[{ direction: 'import' as const, mvar: -0.001, period: 2030, hour: 7, band_mvar: 10 }], 0, /at the limit when the site draws reactive power \(2030, hour 7\)/],
    [[], 1, /^1 hour lies outside the power range of the operator's curve, so no limit is known there\.$/],
    [[], 3, /^3 hours lie outside/],
  ])('names a distance inside the tolerance and the hours without a limit (%#)', async (rows, outside, text) => {
    const r = results()
    r.scope = { ...r.scope!, band_distance: rows, band_hours_outside: outside }
    api.state.mockResolvedValue(stateWith(r))
    renderPanel()
    expect((await screen.findByTestId('invest-band-distance')).textContent!.trim()).toMatch(text)
  })

  it('keeps "not judged" apart from "not met", and gives no figures for a need nothing was tried for', async () => {
    const r = results()
    const open = { ...r.investment![0], library_id: null, units: 0, capex_eur: 0, annualised_eur_per_a: 0, status: 'unresolved' as const }
    r.investment = [{ ...open, need: 'reactive limit, not judged', reason: 'no limit at this power' }]
    r.unresolved = [{ need: 'reactive limit, not judged', reason: 'no limit at this power' }]
    api.state.mockResolvedValue(stateWith(r, { owner_assets_count: 1, owner_assets_method: 'least_cost', owner_assets_unresolved: 1,
                                              owner_assets_not_judged: 1 }))
    const { unmount } = renderPanel()
    expect((await screen.findByTestId('unresolved')).textContent).toMatch(/^1 need the study could not judge/)
    expect(screen.getByTestId('invest-ic-unresolved').textContent).toMatch(/^1 need that is not judged is .* not shown to be compliant\.$/)
    const row = screen.getByTestId('invest-reactive limit, not judged').textContent!
    expect(row).not.toContain('€')
    for (const m of screen.getAllByTestId('invest-cost-marks')) expect(m.textContent).toMatch(/is incomplete/)
    unmount()
    r.unresolved = [...r.unresolved, { need: 'reactive', reason: 'over' }]
    api.state.mockResolvedValue(stateWith(r, { owner_assets_count: 1, owner_assets_method: 'least_cost', owner_assets_unresolved: 2,
                                              owner_assets_not_judged: 1 }))
    renderPanel()
    expect((await screen.findByTestId('unresolved')).textContent).toMatch(/^2 needs the study could not meet or judge/)
    expect(screen.getByTestId('invest-ic-unresolved').textContent).toMatch(/^1 unresolved need and 1 need that is not judged are /)
  })

  it('says why a joint choice does not confirm the cost when a cheaper one was set aside', async () => {
    const base = milpOf({ stop: 'converged', fallback: null })
    api.state.mockResolvedValue(stateWith(results(), { milp: { status: null, stale: false, results: { ...base,
      summary: { ...base.summary, finished: false, set_aside: 'a cheaper purchase was set aside' } } } }))
    renderPanel()
    expect((await screen.findByTestId('milp-set-aside')).textContent).toBe('Not confirmed: a cheaper purchase was set aside.')
  })

  it('says that a finished joint optimisation confirms the cost, and only then', async () => {
    const base = milpOf({ stop: 'converged' })
    const milp = (finished: boolean, stale = false) => ({ status: null, stale,
      results: { ...base, summary: { ...base.summary, finished } } })
    for (const [m, said] of [[milp(true), true], [milp(false), false], [milp(true, true), false]] as const) {
      api.state.mockResolvedValue(stateWith(results(), { milp: m }))
      const { unmount } = renderPanel()
      await screen.findByTestId('campus-milp')
      expect(screen.queryByTestId('milp-confirms') !== null).toBe(said)
      unmount()
    }
  })

  it('gives the distance to the reactive limit per direction, and says when it is outside', async () => {
    const r = results()
    r.scope = { ...r.scope!, band_distance: [
      { direction: 'import', mvar: -1.5, period: 2030, hour: 7, band_mvar: 10 },
      { direction: 'export', mvar: 6.25, period: 2035, hour: 3, band_mvar: 10 }] }
    api.state.mockResolvedValue(stateWith(r))
    renderPanel()
    const line = await screen.findByTestId('invest-band-distance')
    expect(line.textContent).toBe(
      "Distance to the operator's reactive limit: outside by 1.50 Mvar when the site draws reactive power (2030, hour 7), "
      + '6.25 Mvar when it supplies reactive power (2035, hour 3). Judged with everything in service; not judged in outages. ')
    expect(line.className).toContain('text-warn')
  })

  it('does not call the distance judged while a leading reactive demand is left out, for either choice', async () => {
    const scope = { ...results().scope!, leading_left_out: [{ load: 'cooling', mvar: 2 }, { load: 'IT', mvar: 0.5 }],
      band_distance: [{ direction: 'export' as const, mvar: 6.25, period: 2035, hour: 3, band_mvar: 10 }] }
    const joint = { ...milpOf(), scope }
    api.state.mockResolvedValue(stateWith({ ...results(), scope }, { milp: { status: null, results: joint, stale: false } }))
    renderPanel()
    const lines = await screen.findAllByTestId('invest-band-distance')
    expect(lines.map(l => l.textContent)).toEqual(Array(2).fill(
      "Distance to the operator's reactive limit: 6.25 Mvar when the site supplies reactive power (2035, hour 3). "
      + 'Calculated with everything in service, without outages. Leaves out a leading reactive demand: '
      + 'cooling (2.00 Mvar), IT (0.50 Mvar), so the true distance is smaller when the site supplies reactive power. '))
    for (const l of lines) expect(l.className).toContain('text-warn')
  })

  it('says why the least cost feeds it when a joint optimisation is stale', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'least_cost', milp: { status: null, stale: true, results: milpOf() } }))
    renderPanel()
    expect((await screen.findByTestId('invest-ic-source')).textContent)
      .toBe('Investment case uses: least cost. The joint optimisation is out of date; run it again to use it.')
  })

  it('says why the least cost feeds it when the joint optimisation kept the least-cost choice', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'least_cost',
      milp: { status: null, stale: false, results: milpOf({ fallback: 'no AC-feasible point is cheaper' }) } }))
    renderPanel()
    expect((await screen.findByTestId('invest-ic-source')).textContent)
      .toBe('Investment case uses: least cost. The joint optimisation kept the least-cost choice.')
  })

  it('shows no line when there is nothing for the investment case', async () => {
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_count: 0, owner_assets_method: null }))
    renderPanel()
    await screen.findByTestId('campus-investment')
    expect(screen.queryByTestId('invest-ic-source')).toBeNull()
  })
})

// Owner decision 2026-10-13: the needs the run the case uses could not meet go to the
// investment case, which flags the case. The panel says so, only when there are any.
describe('unresolved needs passed to the investment case', () => {
  it('says the unresolved needs are passed as a flag, beside the source line', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'least_cost', owner_assets_unresolved: 2 }))
    renderPanel()
    expect((await screen.findByTestId('invest-ic-unresolved')).textContent)
      .toBe('2 unresolved needs are passed to the investment case as a flag: the case is not compliant without them.')
    expect(screen.getByTestId('invest-ic-source').textContent).toBe('Investment case uses: least cost.')
  })

  it('says it in the singular for one', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'milp', owner_assets_unresolved: 1 }))
    renderPanel()
    expect((await screen.findByTestId('invest-ic-unresolved')).textContent)
      .toBe('1 unresolved need is passed to the investment case as a flag: the case is not compliant without it.')
  })

  it.each([
    [3, 2, '1 unresolved need and 2 needs that are not judged are passed to the investment case as a flag: without them the case is not shown to be compliant.'],
    [3, 1, '2 unresolved needs and 1 need that is not judged are passed to the investment case as a flag: without them the case is not shown to be compliant.'],
    [1, 1, '1 need that is not judged is passed to the investment case as a flag: without it the case is not shown to be compliant.'],
    [2, 2, '2 needs that are not judged are passed to the investment case as a flag: without them the case is not shown to be compliant.'],
  ])('tells needs that are not judged from the unresolved ones (%i, %i)', async (all, open, says) => {
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_unresolved: all, owner_assets_not_judged: open }))
    renderPanel()
    expect((await screen.findByTestId('invest-ic-unresolved')).textContent).toBe(says)
  })

  it('says it when the run bought nothing for the case', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 0, owner_assets_method: null, owner_assets_unresolved: 1 }))
    renderPanel()
    expect(await screen.findByTestId('invest-ic-unresolved')).toBeTruthy()
    expect(screen.queryByTestId('invest-ic-source')).toBeNull()
  })

  it('says nothing when there are none, or the backend does not say', async () => {
    api.state.mockResolvedValue(stateWith(results(), {
      owner_assets_count: 2, owner_assets_method: 'least_cost', owner_assets_unresolved: 0 }))
    const { unmount } = renderPanel()
    await screen.findByTestId('invest-ic-source')
    expect(screen.queryByTestId('invest-ic-unresolved')).toBeNull()
    unmount()
    api.state.mockResolvedValue(stateWith(results(), { owner_assets_count: 2, owner_assets_method: 'least_cost' }))
    renderPanel()
    await screen.findByTestId('invest-ic-source')
    expect(screen.queryByTestId('invest-ic-unresolved')).toBeNull()
  })
})
