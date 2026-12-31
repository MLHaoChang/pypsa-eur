// The Guided report entry (UX S6, G4/G6): one tile per category, each a figure
// or a state in words, never 0 or "—" for what did not run.
import { OUT_OF_DATE_FIGURES_REASON } from '../../components/ResultsOutOfDate'
import { describe, expect, it } from 'vitest'
import { chapterTiles, equityNpvLine, NO_TAX_PACK_BASIS, TAX_NOT_ESTABLISHED_BASIS, type ChapterInputs } from './chapters'
import type { InvestmentCaseReportPayload } from '../../api/types'
import type { GridReadinessCount } from '../../api/campusElectrical'
import { countFixture } from '../../components/gridReadiness/countFixture'
import { figureBasis, figureName } from '../../utils/figureWords'
import { signedMoney } from '../../utils/money'

const NONE: ChapterInputs = {
  investment: { study: null, report: null },
  grid: { campus: null, notHub: false },
  reliability: { hasResults: false, running: false, lole: null, target: null, verdict: null },
  operation: { status: null, gfm: null },
}

const byId = (inputs: ChapterInputs) => Object.fromEntries(chapterTiles(inputs).map(t => [t.id, t]))

describe('chapterTiles', () => {
  it('four tiles, in the category order, named by the result groups', () => {
    expect(chapterTiles(NONE).map(t => [t.id, t.group])).toEqual([
      ['investment', 'Investment'], ['grid_plan', 'Grid plan'],
      ['reliability', 'Reliability'], ['operation', 'Operation']])
  })

  it('nothing run: each says not run and where to start, never a figure', () => {
    const t = byId(NONE)
    for (const tile of Object.values(t)) {
      expect(tile.state).toBe('not_run')
      expect(tile.value).toBe('')
      expect(tile.reason).toBeTruthy()
    }
    expect(t.reliability.open).toEqual({ step: 'goal' })
    expect(t.investment.open).toEqual({ panel: 'results', tab: 'investment', section: 'case' })
    expect(t.grid_plan.open).toEqual({ panel: 'campusStudy' })
    expect(t.operation.open).toEqual({ panel: 'results', tab: 'dispatch' })
  })

  it('reliability: the shortfall against the goal', () => {
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: 12.38,
                                             target: 3, verdict: 'fail', horizonYears: 1 } })
    expect(t.reliability).toMatchObject({ state: 'ready', value: '12.38', unit: 'h/yr',
      basis: 'Reliability goal not reached: the goal is 3 h/yr · Monte Carlo, 8 760 h', open: { panel: 'results', tab: 'adequacy' } })
  })

  it.each([
    ['pass', '41', 'In the bad case. Reliability goal reached: the goal is 25 h/yr · Monte Carlo'],
    ['fail', '3.2', 'Even in the good case. Reliability goal not reached: the goal is 25 h/yr · Monte Carlo'],
    ['inconclusive', '3.2–41.0', 'Good to bad case. Reliability goal not decided: the goal is 25 h/yr · Monte Carlo'],
  ] as const)('reliability on assumed failure data, %s: the figure of the case that decides', (verdict, value, basis) => {
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: 41, target: 25, verdict,
      assumed: { good: 3.2, bad: 41, verdict } } })
    expect(t.reliability).toMatchObject({ value, basis, unit: 'h/yr' })
  })

  it('reliability on assumed failure data without a bad case: the good case, named as the only one', () => {
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: 3.2, target: 25, verdict: 'inconclusive',
      assumed: { good: 3.2, bad: null, verdict: 'inconclusive' } } })
    expect(t.reliability).toMatchObject({ value: '3.2', basis: 'Good case only. Reliability goal not decided: the goal is 25 h/yr · Monte Carlo' })
  })

  it('reliability: the basis names the hours the study modelled (N10)', () => {
    const basis = (horizonYears?: number | null) => byId({ ...NONE, reliability: {
      hasResults: true, running: false, lole: 1, target: 3, verdict: 'pass', horizonYears } }).reliability.basis
    expect(basis(2)).toBe('Reliability goal reached: the goal is 3 h/yr · Monte Carlo, 17 520 h')
    expect(basis(0.5)).toBe('Reliability goal reached: the goal is 3 h/yr · Monte Carlo, 4 380 h')
    expect(basis(undefined)).toBe('Reliability goal reached: the goal is 3 h/yr · Monte Carlo')
    expect(basis(null)).toBe('Reliability goal reached: the goal is 3 h/yr · Monte Carlo')
  })

  it('reliability: a stale study dims the figure and says why (UX review N4)', () => {
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: 0.6, target: 3,
      verdict: 'pass', stale: true } }).reliability
    expect(t).toMatchObject({ state: 'stale', value: '0.6', reason: expect.stringMatching(/changed since the study/) })
  })

  it('reliability: running, and a run with no shortfall figure', () => {
    expect(byId({ ...NONE, reliability: { ...NONE.reliability, running: true } }).reliability.state)
      .toBe('running')
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: null,
                                             target: 3, verdict: null } })
    expect(t.reliability.state).toBe('unavailable')
  })

  it('reliability: no goal set is Not modelled, with the step that sets it (UX review N13)', () => {
    const t = byId({ ...NONE, reliability: { hasResults: true, running: false, lole: null,
                                             target: null, verdict: null } })
    expect(t.reliability).toMatchObject({ state: 'not_modelled', open: { step: 'goal' },
      reason: expect.stringMatching(/No reliability goal is set/) })
  })

  it('investment: the post-tax NPV when established, else the pre-tax one, said so', () => {
    const report = (npv: number | null, pre: number | null) => ({
      npv_at_wacc: npv,
      sections: { project: { status: 'ok', payload: { currency: 'EUR', project_pre_tax_npv: pre } } },
    }) as unknown as InvestmentCaseReportPayload
    const done = { status: 'done' } as never
    // With a tax pack: the after-tax name and value (GK B (73), cond. 2).
    let t = byId({ ...NONE, investment: { study: done, report: report(-1.2e6, -1e6) } })
    expect(t.investment).toMatchObject({ state: 'ready', label: figureName('project_npv'),
      value: signedMoney(-1.2e6, 'EUR'), basis: figureBasis('project_npv') })
    // No tax pack: the pre-tax figure under its own name; the after-tax name never carries it.
    t = byId({ ...NONE, investment: { study: done, report: report(null, -11.01e6) } })
    expect(t.investment).toMatchObject({ state: 'ready', label: figureName('project_npv_pre_tax'),
      value: signedMoney(-11.01e6, 'EUR'), basis: NO_TAX_PACK_BASIS })
    expect(t.investment.label).not.toBe(figureName('project_npv'))
    expect(t.investment.label).toMatch(/before tax/)
    t = byId({ ...NONE, investment: { study: done, report: report(null, null) } })
    expect(t.investment.state).toBe('unavailable')
  })

  // FIN-10 (owner): the equity NPV beside the project NPV when the cost of equity differs from the WACC.
  it('investment: the equity NPV beside the project NPV when the cost of equity differs from the WACC', () => {
    const report = (coe: number | null, wacc: number | null) => ({
      // Where the report carries them: the project section's payload (report.py `_project_payload`).
      npv_at_wacc: 13e6,
      sections: { project: { status: 'ok', payload: { currency: 'EUR', equity_post_tax_npv: -11.19e6, cost_of_equity: coe, wacc_nominal: wacc } } },
    }) as unknown as InvestmentCaseReportPayload
    const done = { status: 'done' } as never
    let t = byId({ ...NONE, investment: { study: done, report: report(0.12, 0.08) } })
    expect(t.investment.value).toBe(signedMoney(13e6, 'EUR'))
    expect(t.investment.basis).toBe(`${figureBasis('project_npv')} · ${equityNpvLine(-11.19e6, 'EUR')}`)
    expect(equityNpvLine(-11.19e6, 'EUR')).toBe(`${figureName('equity_npv')}: ${signedMoney(-11.19e6, 'EUR')}`)
    // Equal rates, or a rate the report does not state: the one NPV says it all.
    for (const [coe, wacc] of [[0.08, 0.08], [null, 0.08], [0.12, null]] as const) {
      t = byId({ ...NONE, investment: { study: done, report: report(coe, wacc) } })
      expect(t.investment.basis).toBe(figureBasis('project_npv'))
    }
    // Rates at the top level only are not where the report puts them: never read there.
    t = byId({ ...NONE, investment: { study: done, report: { ...report(null, null), cost_of_equity: 0.12, wacc_nominal: 0.08 } as never } })
    expect(t.investment.basis).toBe(figureBasis('project_npv'))
    // Beside the after-tax project NPV only: a pre-tax one (no tax pack) gets no equity line.
    t = byId({ ...NONE, investment: { study: done, report: { ...report(0.12, 0.08), npv_at_wacc: null,
      sections: { project: { status: 'ok', payload: { project_pre_tax_npv: 5e6, equity_post_tax_npv: -11.19e6,
        cost_of_equity: 0.12, wacc_nominal: 0.08 } } } } as never } })
    expect(t.investment.basis).toBe(NO_TAX_PACK_BASIS)
  })

  // END-VALUE-1 (owner): the NPV without any end value always stands beside the NPV.
  it('investment: the NPV without end value beside the NPV, before or after tax as it is', () => {
    const at = (npv: number | null, payload: object) => byId({ ...NONE, investment: { study: { status: 'done' } as never, report: {
      npv_at_wacc: npv, sections: { project: { status: 'ok', payload } } } as never } }).investment.basis
    const both = { currency: 'EUR', project_pre_tax_npv: 5e6, project_pre_tax_npv_without_end_value: 2e6, project_post_tax_npv_without_end_value: -1e6 }
    expect(at(3e6, both)).toBe(`${figureBasis('project_npv')} · Project NPV after tax, without end value: ${signedMoney(-1e6, 'EUR')}`)
    expect(at(null, both)).toBe(`${NO_TAX_PACK_BASIS} · Project NPV before tax, without end value: ${signedMoney(2e6, 'EUR')}`)
    expect(at(3e6, { project_pre_tax_npv: 5e6 })).toBe(figureBasis('project_npv'))
  })

  it('investment: says when only the end value makes the NPV positive', () => {
    const at = (bare: number) => byId({ ...NONE, investment: { study: { status: 'done' } as never, report: {
      npv_at_wacc: 3e6, sections: { project: { status: 'ok', payload: { currency: 'EUR', project_post_tax_npv_without_end_value: bare } } } } as never } }).investment.caveat
    expect(at(-17e6)).toBe('Above 0 only because equipment still has value after the last study year.')
    expect(at(1e6)).toBeUndefined()
  })

  it('investment: the case\'s own currency; one it does not record is said, never EUR (GK I5)', () => {
    const value = (currency?: string) => byId({ ...NONE, investment: { study: { status: 'done' } as never, report: {
      npv_at_wacc: 13e6, sections: { project: { status: 'ok', payload: { currency, equity_post_tax_npv: -11.19e6,
        cost_of_equity: 0.12, wacc_nominal: 0.08 } } } } as never } }).investment
    expect(value('USD').value).toBe(signedMoney(13e6, 'USD'))
    expect(value('USD').basis).toContain(equityNpvLine(-11.19e6, 'USD'))
    expect(value().value).toBe(signedMoney(13e6, 'report currency'))
    expect(value().basis).toContain(equityNpvLine(-11.19e6, 'report currency'))
  })

  it('investment: running, stale, refused', () => {
    expect(byId({ ...NONE, investment: { study: { status: 'running' } as never, report: null } })
      .investment.state).toBe('running')
    const stale = byId({ ...NONE, investment: { study: { status: 'done', report: { present: true, stale: true,
      verdict: { state: 'stale', broken: [] } } } as never,
      report: { npv_at_wacc: 5e6 } as never } })
    expect(stale.investment.state).toBe('stale')
    expect(stale.investment.reason).toBe('The inputs or the app’s calculation changed since the case ran.')
    // PG-05: the verdict alone decides; the old top-level flag is not OR'd in
    const fresh = byId({ ...NONE, investment: { study: { status: 'done', stale: true, report: { present: true,
      stale: false, verdict: { state: 'fresh', broken: [] } } } as never, report: { npv_at_wacc: 5e6 } as never } })
    expect(fresh.investment.state).toBe('ready')
    const refused = byId({ ...NONE, investment: { study: { status: 'refused',
      message: 'no owner assets' } as never, report: null } })
    expect(refused.investment).toMatchObject({ state: 'unavailable' })
    expect(refused.investment.reason).toMatch(/no owner assets/)
    // a money refusal (smoke 2026-10-16, issue 03) reaches the tile whole: the reason and the way out
    const money = byId({ ...NONE, investment: { study: { status: 'refused', error_code: 'campus_assets_money_year_mismatch',
      error: 'campus_assets_money_year_mismatch: the campus assets are not priced in the case currency GBP; '
        + 'no exchange rate converts between them, so a case with the campus assets needs the asset library and the '
        + 'finance inputs in one currency: reprice the campus asset library in GBP, or state the finance inputs in '
        + "the library's currency" } as never,
      report: null } })
    expect(money.investment.reason).toMatch(/not priced in the case currency GBP; .* reprice the campus asset library in GBP/)
    // a money-year refusal names its field and what to enter, in place of the general need (MONEY-YEAR-2)
    const rate = byId({ ...NONE, investment: { study: { status: 'refused', error_code: 'escalation_missing:capex',
      error: 'escalation_missing:capex: Escalation capex: enter a rate, or 0 for none.' } as never, report: null } })
    expect(rate.investment.reason).toBe('Escalation capex: enter a rate, or 0 for none.')
  })

  it('investment: a cost in another currency is warned about beside the NPV (MONEY-YEAR-2)', () => {
    const tile = (money_conversion?: object) => byId({ ...NONE, investment: { study: { status: 'done' } as never, report: {
      npv_at_wacc: 13e6, sections: { project: { status: 'ok', payload: { currency: 'EUR', money_conversion } } } } as never } }).investment
    const kept = [{ asset: 'g', item: 'investment', text: 'G, investment: priced in GBP, so it is not converted to 2030 money' }]
    expect(tile({ warning: '“g” has its cost in GBP.', converted: [], kept }).warning).toBe('“g” has its cost in GBP.')
    expect(tile({ warning: null, converted: [], kept }).warning).toBeUndefined()
    expect(tile().warning).toBeUndefined()
  })

  // E2E microgrid 2026-12-22: both read as facts the app did not know.
  it('investment: tax not established with a pack set (unset tax losses) is not called "No tax pack"', () => {
    const report = { npv_at_wacc: null, sections: { project: { status: 'ok', payload: { project_pre_tax_npv: 3e6 } },
      tax: { status: 'not_established', note: 'tax losses are not set', payload: { tax_pack_id: 'eu_de' } } } } as unknown as InvestmentCaseReportPayload
    // A reopened project has the stored report and no run record.
    const t = byId({ ...NONE, investment: { study: { status: 'idle' }, report } })
    expect(t.investment.basis).toBe(TAX_NOT_ESTABLISHED_BASIS)
  })

  it('grid plan: a count still being read, or one that could not be, is not "have not run"', () => {
    const campus = { results: { compliance: [{}] }, stale: false } as never
    let t = byId({ ...NONE, grid: { campus, notHub: false, count: null, countRead: 'reading' } })
    expect(t.grid_plan).toMatchObject({ state: 'running', reason: 'Reading the grid-check results…' })
    t = byId({ ...NONE, grid: { campus, notHub: false, count: null, countRead: 'read_failed' } })
    expect(t.grid_plan).toMatchObject({ state: 'read_failed' })
    expect(t.grid_plan.reason).toBe('The grid-check results could not be read. Try again in a moment.')
  })

  it('grid plan reads the one count: its after-run rows, counted once by the backend', () => {
    const count = (after: Partial<GridReadinessCount['after_run']>) =>
      countFixture({ after_run: { state: 'ready', pass: 2, judged: 3, without_limit: 0, not_checked: 0, ...after } })
    const campus = (stale = false, rows: unknown[] = [{}]) => ({ results: { compliance: rows }, stale }) as never
    let t = byId({ ...NONE, grid: { campus: campus(), notHub: false, count: count({}) } })
    expect(t.grid_plan).toMatchObject({ state: 'ready', value: '2 of 3', unit: 'checks pass',
      basis: 'Grid checks, with the proposed measures', open: { panel: 'campusResults' } })
    const closed = { results: { compliance: [{}], not_calculated: 'This campus has switches.' }, stale: false } as never
    t = byId({ ...NONE, grid: { campus: closed, notHub: false, count: count({}) } })
    expect(t.grid_plan.basis).toBe('Grid checks only. Some studies do not support switches yet.')
    // an unknown check is neither passed nor counted; the tile says how many were left out and why
    t = byId({ ...NONE, grid: { campus: campus(), notHub: false, count: count({ pass: 1, judged: 1, without_limit: 1, not_checked: 1 }) } })
    expect(t.grid_plan).toMatchObject({ value: '1 of 1', unit: 'checks pass', caveat: '1 without a limit · 1 not checked' })
    t = byId({ ...NONE, grid: { campus: campus(true), notHub: false, count: count({ state: 'stale' }) } })
    expect(t.grid_plan.state).toBe('stale')
    t = byId({ ...NONE, grid: { campus: null, notHub: false, count: count({ state: 'not_run', judged: null, pass: null }) } })
    expect(t.grid_plan).toMatchObject({ state: 'not_run', open: { panel: 'campusStudy' } })
    t = byId({ ...NONE, grid: { campus: null, notHub: false, count: count({ state: 'unreadable', judged: null, pass: null }) } })
    expect(t.grid_plan).toMatchObject({ state: 'read_failed', value: '' })
    t = byId({ ...NONE, grid: { campus: null, notHub: true } })
    expect(t.grid_plan.state).toBe('not_applicable')
  })

  it('operation: the dispatch solve, separate from the reliability study (G5)', () => {
    let t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'none' } as never } })
    expect(t.operation.state).toBe('not_run')
    expect(t.operation.reason).toMatch(/reliability study does not solve it/)
    t = byId({ ...NONE, operation: { status: { running: true } as never } })
    expect(t.operation.state).toBe('running')
    t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'fresh', objective: 3.2e6,
      condition: 'optimal', solve_time: 1 } as never } })
    // Not the cost again (UX audit M9): the Results cost tile already shows it.
    expect(t.operation).toMatchObject({ state: 'ready', value: 'Solved',
      basis: 'Every modelled hour dispatched; its cost is in the yearly cost above' })
    t = byId({ ...NONE, operation: { noCost: true, status: { running: false, dispatch: 'fresh', objective: 3.2e6 } as never } })
    expect(t.operation.basis).toBe('Every modelled hour dispatched')
    t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'stale', objective: 3.2e6 } as never } })
    expect(t.operation.state).toBe('stale')
  })

  it('operation: running while the optimisation solves, out of date after an edit, load template and IPP (te 63)', () => {
    const solved = { running: false, dispatch: 'fresh', objective: 3.2e6 } as never
    for (const noLoad of [false, true]) {
      // The project run is solving, the status not yet showing it: the true state, never "Not run yet".
      let t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'none' } as never, noLoad, solving: true } })
      expect(t.operation.state).toBe('running')
      // An edit after the solve: the net revenue's rule (current false) marks the tile out of date, though the status says fresh.
      t = byId({ ...NONE, operation: { status: solved, noLoad, current: false } })
      expect(t.operation).toMatchObject({ state: 'stale',
        reason: OUT_OF_DATE_FIGURES_REASON })
      t = byId({ ...NONE, operation: { status: solved, noLoad, current: true } })
      expect(t.operation.state).toBe('ready')
    }
  })

  it('operation on a plant with no load points at its net revenue and names no study (template-e2e 27)', () => {
    let t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'none' } as never, noLoad: true } })
    expect(t.operation.reason).toBe('The hour-by-hour dispatch has not been solved.')
    t = byId({ ...NONE, operation: { status: { running: false, dispatch: 'fresh', objective: -4.5e6,
      condition: 'optimal', solve_time: 1 } as never, noLoad: true } })
    expect(t.operation.basis).toBe('Every modelled hour dispatched; its net revenue is in the figure above')
  })

  // GFM-b (owner decision 2026-10-15): the operation tile carries the control
  // line: the grid-forming settings' state, and the re-solve an apply needs.
  describe('the control line', () => {
    const rec = (over: Record<string, unknown> = {}) => ({
      label: 'heuristic screening', ledger: [], status: 'recommended', achievable: true, changed: true,
      settings: { BESS1: { model: 'gfm_droop', current: { droop_pct: 4, i_max_pu: 1.2, H_equivalent_s: 0.4 } },
                  BESS2: { model: 'gfm_vsm', current: { droop_pct: 4, i_max_pu: 1.2, H_equivalent_s: 0.4 } } },
      cases: [], capacity: [], comparison: [], simulations: 10, max_simulations: 400, margin: 0.1,
      allow_i_max: false, notes: [], excluded: [], ...over }) as never
    const ctl = (gfm: unknown) => byId({ ...NONE, operation: { status: null, gfm: gfm as never } }).operation.control

    it('none without a GFM read (no campus, no island)', () => {
      expect(ctl(null)).toBeUndefined()
    })
    it('not achievable names the off island rows only when the server says they are off (UX review N7)', () => {
      const na = rec({ status: 'not_achievable', changed: false, settings: {} })
      expect(ctl({ state: 'ready', reason: '', recommendation: na, island_rows_now: false })).toMatchObject(
        { text: expect.stringMatching(/capacity is needed, and the hub solve is not sized to island/) })
      expect(ctl({ state: 'ready', reason: '', recommendation: na, island_rows_now: true })!.text)
        .not.toMatch(/island rows/)
      expect(ctl({ state: 'ready', reason: '', recommendation: na })!.text).not.toMatch(/island rows/)
    })
    it('nothing checked is not applicable, with the reason and the events that fail', () => {
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ status: 'nothing_checked', changed: false, settings: {},
        cases: [], simulations: 0, left_out: 'E4 fails.' }) })).toMatchObject({ state: 'not_applicable',
        text: 'Grid-forming settings: nothing was checked: this run has no event these settings can change. E4 fails.' })
      // an unchanged result that evaluated cases is still a pass with margin
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ status: 'unchanged', changed: false, settings: {},
        simulations: 12 }) })).toMatchObject({ state: 'ready', text: expect.stringMatching(/pass with margin/) })
      const part = 'at the 96 of 168 hours that could be checked'
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ hours_limit: part, hours_why: '72 hours were not checked.',
        left_out: 'E6 fails.' }) })!.text).toMatch(/could be checked\. 72 hours were not checked\. E6 fails\.$/)
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ status: 'unchanged', changed: false, settings: {},
        simulations: 12, hours_limit: part }) })!.text).toContain(`pass with margin ${part}`)
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ hours_limit: part }) })!.text).toContain(`they pass ${part}`)
    })
    it('not run, recommended, not achievable, stale', () => {
      expect(ctl({ state: 'not_run', reason: '', recommendation: null })).toMatchObject(
        { state: 'not_run', text: expect.stringMatching(/no recommendation yet/) })
      expect(ctl({ state: 'ready', reason: '', recommendation: rec() })).toMatchObject(
        { state: 'ready', text: expect.stringMatching(/recommended for 2 units, not applied yet/) })
      expect(ctl({ state: 'ready', reason: '', recommendation: rec({ status: 'not_achievable' }) })).toMatchObject(
        { state: 'ready', text: expect.stringMatching(/no setting passes: capacity is needed/) })
      expect(ctl({ state: 'stale', reason: 'x', recommendation: rec() })).toMatchObject(
        { state: 'stale', text: expect.stringMatching(/recommend them again/) })
    })
    it('applied: re-solve the hub, with the Solve action', () => {
      const applied = { at: 1, changes: [], hub_resolve_needed: true }
      const c = ctl({ state: 'stale', reason: 'x', recommendation: rec(), applied })
      expect(c).toMatchObject({ state: 'stale', resolve: true,
                                text: expect.stringMatching(/Re-solve the hub: these settings change its island rows/) })
      // a campus run removed the recommendation; the record still asks (#310 review)
      expect(ctl({ state: 'not_run', reason: '', recommendation: null, applied })).toMatchObject({ resolve: true })
      // island constraints off: the hub solve does not read them, no Solve
      expect(ctl({ state: 'stale', reason: '', recommendation: null,
                   applied: { ...applied, hub_resolve_needed: false } }))
        .toMatchObject({ state: 'ready', text: expect.stringMatching(/does not read them/) })
    })
  })
})


describe('chapterTiles: the campus run in progress', () => {
  const job = (over: Record<string, unknown>) => ({
    id: 'j1', kind: 'campus', status: 'running', position: null, error: null,
    enqueued_at: 100, started_at: 100, finished_at: null, stage: 'island_checks', stage_done: 2, stage_total: 5, ...over,
  })
  const grid = (run_job: unknown) => byId({ ...NONE, grid: { campus: { run_job } as never, notHub: false } }).grid_plan

  it('running: the stage, the step and the elapsed time', () => {
    const t = grid(job({ started_at: Date.now() / 1000 - 125 }))
    expect(t.state).toBe('running')
    expect(t.reason).toMatch(/island checks.*frequency check at every hour/)
    expect(t.reason).toMatch(/step 3 of 5/)
    expect(t.reason).toMatch(/2:0\d\./)
  })

  it('queued: waiting in the queue', () => {
    expect(grid(job({ status: 'queued', position: 2, stage: null })).reason).toMatch(/solve queue \(#2\)/)
  })

  it('failed: the failed stage, the time it ran and the error, not "not run"', () => {
    const t = grid(job({ status: 'failed', finished_at: 400, error: 'ValueError: no PCC' }))
    expect(t.state).toBe('unavailable')
    expect(t.reason).toMatch(/failed in the island checks.* after 5:00: ValueError: no PCC/)
  })

  it('a grid-forming settings job is not a study run', () => {
    expect(grid(job({ stage: 'gfm_settings' })).state).toBe('not_run')
  })
})
