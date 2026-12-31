// The finance form and report mappings (IC P4 WP4.7a/b), without a DOM.
import { describe, expect, it } from 'vitest'
import {
  ABOVE_ZERO_BY_END_VALUE, assetLabel, CAMPUS_COST_INCOMPLETE, CAMPUS_COST_PRELIMINARY, projectFlagLines, projectFlagWords, withoutOwnerWords, PROJECT_FLAG_KEYS, LCOS_REASON_KEYS, statedFlags, UNDESCRIBED_FLAG, UNDESCRIBED_REASON,
  baselineCaveats, basisStatement, cashflowPivot, cashTotals, counterfactualStatement, errorKey, errorsFor, established, financeErrors, fmtCell,
  fmtHeadline, headlines, numOrNull, parseRateOrList, perYearLists, progressFraction, progressText,
  rateOrListText, studyProgress, studyStale, toTable, waccGate, withKey,
} from './financeModel'
import type { CashflowLine, InvestmentCaseReportPayload } from '../../../api/types'
import projectFlagKeys from './projectFlagKeys.json'
import builtWithoutOwner from '../../../test/fixtures/builtWithoutOwner.json'
import ASSET_LABEL_CASES from '../../../../../backend/tests/fixtures/asset_label_cases.json'

describe('the form mappings', () => {
  it('an empty number is null, never 0', () => {
    expect(numOrNull('')).toBeNull()
    expect(numOrNull('  ')).toBeNull()
    expect(numOrNull('0')).toBe(0)
    expect(numOrNull('2.5')).toBe(2.5)
  })

  it('withKey sets or removes a key without touching the rest', () => {
    const o = { a: 1, b: null }
    expect(withKey(o, 'a', undefined)).toEqual({ b: null })
    expect(withKey(o, 'c', 0)).toEqual({ a: 1, b: null, c: 0 })
    expect(o).toEqual({ a: 1, b: null })
  })

  it('a rate is one number or a list; a one-element list stays a list', () => {
    expect(parseRateOrList('0.05')).toBe(0.05)
    expect(parseRateOrList('0.05, 0.055')).toEqual([0.05, 0.055])
    expect(parseRateOrList('0.05,')).toEqual([0.05])
    expect(parseRateOrList('')).toBeUndefined()
    expect(parseRateOrList('five')).toBeNull()
    expect(rateOrListText([0.05])).toBe('0.05,')
    expect(parseRateOrList(rateOrListText([0.05]))).toEqual([0.05])
    expect(rateOrListText([0.05, 0.06])).toBe('0.05, 0.06')
    expect(rateOrListText(null)).toBe('')
  })
})

describe('the 422 mapping', () => {
  it('strips the body / finance prefix', () => {
    expect(errorKey(['body', 'finance', 'debt', 0, 'rate'])).toBe('debt.0.rate')
    expect(errorKey(['debt', 0, 'rate'])).toBe('debt.0.rate')
    expect(errorKey(['body', 'finance'])).toBe('')
  })

  it('reads a FastAPI list, the route’s errors list and a plain refusal', () => {
    expect(financeErrors([{ loc: ['body', 'finance', 'wacc_nominal'], msg: 'bad' }]))
      .toEqual({ wacc_nominal: ['bad'] })
    expect(financeErrors({ code: 'finance_inputs_invalid', message: 'x',
                           errors: [{ loc: ['debt', 1, 'tenor_years'], msg: '≥ 1' }] }))
      .toEqual({ 'debt.1.tenor_years': ['≥ 1'] })
    expect(financeErrors({ code: 'participants_mismatch', message: 'differs' })).toEqual({ '': ['differs'] })
    expect(financeErrors('nope')).toEqual({ '': ['nope'] })
  })

  it('places an error at its field, and leftovers at the section or the top', () => {
    const errs = { 'debt.0.rate.float': ['not a number'], 'debt.0': ['sizing'], '': ['sum to 1'],
                   'wacc_nominal': ['≥ 0'] }
    expect(errorsFor(errs, 'debt.0.rate')).toEqual(['float: not a number'])
    expect(errorsFor(errs, 'debt.0', ['debt.0.rate'])).toEqual(['sizing'])
    expect(errorsFor(errs, '', ['debt', 'wacc_nominal'])).toEqual(['sum to 1'])
    expect(errorsFor(errs, 'wacc_nominal')).toEqual(['≥ 0'])
  })
})

describe('the report', () => {
  it('reads a not-established value as null, never 0', () => {
    expect(established(null)).toBeNull()
    expect(established(undefined)).toBeNull()
    expect(established('not_established')).toBeNull()
    expect(established({ value: null, reason: 'x' })).toBeNull()
    expect(established(Number.NaN)).toBeNull()
    expect(established(0)).toBe(0)
    expect(fmtHeadline('pct', null)).toBe('not established')
    expect(fmtHeadline('pct', 0)).toBe('0.00 %')
    // te-e2e 52: money in the one money notation, in the case's currency (EUR when unstated).
    expect(fmtHeadline('money', -2_400_000)).toBe('-€\u00a02.4\u00a0m')
    expect(fmtHeadline('money', 350_000, 'USD')).toBe('$\u00a0350\u00a0k')
    expect(fmtHeadline('money', null)).toBe('not established')
    expect(fmtCell('dscr', null)).toBe('not established')
    expect(fmtCell('year', 2031)).toBe('2031')
    expect(fmtCell('dscr', 1.4567)).toBe('1.46')
  })

  it('the report headline wins over the section; a null headline stays null', () => {
    const rows = headlines({ project_irr_pre_tax: null, sections: { project: { status: 'ok',
      payload: { project_pre_tax_irr: 0.2, equity_post_tax_irr: 0.1 } } } })
    expect(rows.find(h => h.id === 'project_irr_pre_tax')!.value).toBeNull()
    expect(rows.find(h => h.id === 'equity_irr_post_tax')!.value).toBe(0.1)
    // lcoe_real is shown only when the report carries it.
    expect(rows.some(h => h.id === 'lcoe_real')).toBe(false)
  })

  it('the debt ratios of an all-equity case read as not applicable, not as not established (finance walk 05)', () => {
    const debt = (tranches: unknown[]) => headlines({ sections: { debt: { status: 'ok', payload: {
      tranches, min_dscr: null, avg_dscr: null, llcr: null, plcr: null } } } })
    const ratios = (rows: ReturnType<typeof headlines>) => rows.filter(h => ['min_dscr', 'avg_dscr', 'llcr', 'plcr'].includes(h.id))
    expect(ratios(debt([])).map(h => h.notApplicable)).toEqual(Array(4).fill('there is no debt'))
    // With a tranche a missing ratio is still a missing figure.
    expect(ratios(debt([{ name: 'senior' }])).map(h => h.notApplicable)).toEqual(Array(4).fill(undefined))
    // No debt section at all says nothing either way.
    expect(ratios(headlines({ sections: {} })).map(h => h.notApplicable)).toEqual(Array(4).fill(undefined))
  })

  it('an LCOE that is not established says why, in the report’s own words (E5-02)', () => {
    const why = 'the investment adds almost no electricity'
    const rows = headlines({ lcoe_finance_consistent_eur_per_mwh: null, sections: { project: { status: 'ok', payload: {
      lcoe_nominal_per_mwh: null, lcoe_real_per_mwh: null, lcoe_not_established: why } } } })
    expect(rows.filter(h => h.id.startsWith('lcoe')).map(h => h.note)).toEqual([why, 'for the same reason as above'])
    const shown = headlines({ lcoe_finance_consistent_eur_per_mwh: 87.8, sections: { project: { status: 'ok', payload: {
      lcoe_not_established: null } } } })
    expect(shown.find(h => h.id === 'lcoe')!.note).toBeNull()
    const flags = ['lcoe_not_established:investment_adds_almost_no_energy']
    const report = (p: object) => ({ sections: { project: { status: 'ok' as const, payload: { flags, ...p } } } })
    expect(projectFlagWords(flags, statedFlags(report({ lcoe_not_established: why })))).toEqual([])
    expect(projectFlagWords(flags, statedFlags(report({})))).toEqual(['The LCOE is not established.'])
  })

  it('says in words why the grid supply has no one price', () => {
    expect(projectFlagWords([
      'counterfactual_commodity_omitted:supply_changes_between_periods',
      'lcos_charge_price_not_established:supply_price:several_priced_generators',
      'lcos_charge_price_not_established:import:bess',
      'lcos_not_applicable:bess',
    ])).toEqual([
      'The comparison omits the commodity line: the priced supply on the grid side changes between the periods.',
      'The storage charging price is not established: several priced plants on the grid side have different prices.',
      'The storage charging price is not established: import:bess.',
      'Levelised storage cost does not apply to bess: it is not on a site electricity bus in every period.',
    ])
  })

  it('an IRR that hangs on its early income stands last, with its note (IRR-NOTE-1)', () => {
    const flags = ['project_pre_tax:irr_hangs_on_early_income:0.03:0.09:1']
    const report = { project_irr_pre_tax: 0.24, project_irr_post_tax: 0.2, npv_at_wacc: 5, sections: { project: { status: 'ok' as const, payload: {
      flags, irr_notes: { project_pre_tax: 'The first payment is 3.0 % of all investment. Without the income before the next large investment the IRR would be 9.0 % instead of 24.0 %. The net present value is the better guide.' } } } } }
    const rows = headlines(report)
    expect(rows[0].id).toBe('project_irr_post_tax')
    expect(rows.find(h => h.id === 'project_irr_post_tax')!.aside).toBeUndefined()
    expect(rows.at(-1)).toMatchObject({ id: 'project_irr_pre_tax', value: 0.24, aside: 'The first payment is 3.0 % of all investment. Without the income before the next large investment the IRR would be 9.0 % instead of 24.0 %. The net present value is the better guide.' })
    expect(projectFlagWords(flags, statedFlags(report))).toEqual([])
  })

  it('the question under the LCOE names the added output only with a comparison site (E5-02)', () => {
    const asks = (p: Record<string, unknown>) => headlines({ sections: { project: { status: 'ok', payload: p } } }).find(h => h.id === 'lcoe')!.asks
    expect(asks({ lcoe_not_established: null, has_counterfactual: true })).toMatch(/^Break-even for the added output: .*adds over the comparison site/)
    expect(asks({ lcoe_not_established: null, has_counterfactual: false })).toMatch(/^Break-even for all output/)
    expect(asks({ has_counterfactual: true })).toMatch(/^Break-even for all output/)   // a report from before
  })

  it('the storage LCOS shows only with storage, a null one with its reason', () => {
    const none = headlines({ sections: { project: { status: 'ok', payload: {
      lcos_nominal_per_mwh: null, lcos: { assets: {}, reasons: ['no_storage'] } } } } })
    expect(none.some(h => h.id.startsWith('lcos'))).toBe(false)
    const rows = headlines({ sections: { project: { status: 'ok', payload: {
      lcos_nominal_per_mwh: 136.39, lcos_real_per_mwh: null,
      lcos: { assets: { bess: {} }, reasons: ['wacc_nominal_missing'] } } } } })
    expect(rows.find(h => h.id === 'lcos')!.value).toBe(136.39)
    const real = rows.find(h => h.id === 'lcos_real')!
    expect(real.value).toBeNull()
    expect(real.note).toBe('no nominal discount rate (WACC) is stated')
    expect(real.noteCode).toBe('wacc_nominal_missing')
    const noInfl = headlines({ sections: { project: { status: 'ok', payload: {
      lcos_nominal_per_mwh: null, lcos_real_per_mwh: null,
      lcos: { assets: { bess: {} }, reasons: ['no_discharge:bess', 'real_not_established:inflation_missing'] } } } } })
    expect(noInfl.find(h => h.id === 'lcos')!.note).toBe('bess does not discharge in the solved dispatch')
    expect(noInfl.find(h => h.id === 'lcos_real')!.note)
      .toBe('bess does not discharge in the solved dispatch; the real figure needs an inflation rate')
  })

  it('states the price basis in words, or null', () => {
    expect(basisStatement({ sections: { project: { status: 'ok', payload: {
      basis_statement: 'real basis, 2020 EUR' } } } })).toBe('real basis, 2020 EUR')
    expect(basisStatement({})).toBeNull()
  })

  it('a headline of a not-established section carries its reason', () => {
    const rows = headlines({ sections: { project: { status: 'not_established', note: 'refused:no_owner' } } })
    expect(rows.find(h => h.id === 'equity_irr_post_tax')!.note).toBe('refused:no_owner')
  })

  it('the WACC gate: true, false, and null / absent are not established', () => {
    expect(waccGate({ gates: { wacc_vs_discount_rate_consistent: true } })).toBe('consistent')
    expect(waccGate({ wacc_vs_discount_rate_consistent: false })).toBe('differs')
    expect(waccGate({ wacc_vs_discount_rate_consistent: null })).toBe('not_established')
    expect(waccGate({})).toBe('not_established')
  })

  it('states the counterfactual from the report', () => {
    expect(counterfactualStatement({ sections: { project: { status: 'ok',
      payload: { counterfactual_statement: 'against the site without PV' } } } }))
      .toBe('against the site without PV')
    expect(counterfactualStatement({ sections: { project: { status: 'ok',
      payload: { has_counterfactual: false } } } })).toMatch(/no counterfactual/)
    expect(counterfactualStatement({})).toBeNull()
  })

  it('pivots the cashflow lines by year and stream', () => {
    const line = (year: number, stream: string, amount: number, participant = 'owner') => ({
      year, participant, counterparty: 'x', value_stream: stream, amount,
      provenance: { source: 's', mode: 'pf' } }) as CashflowLine
    const p = cashflowPivot([line(2031, 'energy', 10), line(2030, 'capex', -5), line(2031, 'energy', 2)])
    expect(p.years).toEqual([2030, 2031])
    expect(p.columns).toEqual(['energy', 'capex'])
    expect(p.cells[2031]).toEqual({ energy: 12 })
    expect(p.totals).toEqual({ 2030: -5, 2031: 12 })
    const two = cashflowPivot([line(2030, 'energy', 1), line(2030, 'energy', 1, 'host')])
    expect(two.columns).toEqual(['owner · energy', 'host · energy'])
    expect(cashflowPivot(undefined).years).toEqual([])
    const cfLine = { ...line(2030, 'energy_import', 100),
                     provenance: { source: 'counterfactual:bill', mode: 'pf' } } as CashflowLine
    expect(cashflowPivot([line(2030, 'energy_import', -60), cfLine]).columns)
      .toEqual(['energy_import', 'avoided vs counterfactual · energy_import'])
  })

  it('marks the cells of a not-established line, never "no line" or a partial sum (P4 gate B2)', () => {
    const line = (year: number, stream: string, amount: number) => ({ year, participant: 'owner',
      counterparty: 'x', value_stream: stream, amount, provenance: { source: 'ledger', mode: 'pf' } }) as CashflowLine
    const p = cashflowPivot([line(2031, 'energy_import', -60), line(2031, 'ppa_settlement', 200)],
      [{ value_stream: 'energy_import', source: 'bill', years: [2031, 2032] },
       { value_stream: 'energy_import', source: 'counterfactual:bill', years: [2031] }])
    expect(p.unknown[2031]).toEqual(['energy_import', 'avoided vs counterfactual · energy_import'])
    expect(p.unknown[2032]).toEqual(['energy_import'])
    expect(p.years).toEqual([2031, 2032])           // a year with only an unknown line has a row
    expect(p.totals[2031]).toBe(140)                 // the pivot's sum is NOT the total (cashTotals)
    expect(cashflowPivot([line(2031, 'fom', -1)]).unknown).toEqual({})
  })

  it('takes the totals from the equity cash, never from a partial sum of lines', () => {
    const line = (year: number, amount: number) => ({ year, participant: 'owner', counterparty: 'x',
      value_stream: 'ppa_settlement', amount, provenance: { source: 's', mode: 'pf' } }) as CashflowLine
    const pivot = cashflowPivot([line(2030, -10), line(2031, 5)])
    const report = (cash: unknown, tax = 'ok') => ({ completeness: { project: 'ok', tax },
      sections: { project: { status: 'ok', payload: { years: [2030, 2031], cash } },
                  tax: { status: tax, note: tax === 'ok' ? null : 'tax_pack_missing' } } }) as
      unknown as InvestmentCaseReportPayload
    expect(cashTotals(report({ equity_post_tax: [-10, 5] }), pivot))
      .toEqual({ totals: { 2030: -10, 2031: 5 }, reason: null, mismatch: [] })
    const none = cashTotals(report({ equity_post_tax: null }, 'not_established'), pivot)
    expect(none.totals).toEqual({ 2030: null, 2031: null })
    expect(none.reason).toBe('the tax section: tax_pack_missing')
    expect(cashTotals(report({ equity_post_tax: [-10, 6] }), pivot).mismatch).toEqual([2031])
    expect(cashTotals(report({ equity_post_tax: [-10] }), pivot).totals[2031]).toBeNull()
  })

  it('tables a list of records, and per-year lists by the report’s years', () => {
    expect(toTable([{ dscr: 1.2, year: 2031 }])).toEqual({ columns: ['year', 'dscr'],
                                                          rows: [{ dscr: 1.2, year: 2031 }] })
    expect(toTable({ dscr: [null, 1.5], service: [null, 2] }, [2030, 2031])).toEqual({
      columns: ['year', 'dscr', 'service'],
      rows: [{ year: 2030, dscr: null, service: null }, { year: 2031, dscr: 1.5, service: 2 }] })
    expect(toTable({ years: [2030], x: [1] })!.columns).toEqual(['year', 'x'])
    expect(toTable({ dscr: [1, 2] })!.columns).toEqual(['#', 'dscr'])
    expect(toTable({ a: 1 })).toBeNull()
    // Only the lists of the axis length are per-year (a rate list is not).
    expect(Object.keys(perYearLists({ dscr: [1, 2, 3], rate: [0.05], flags: ['a', 'b', 'c'] }, [1, 2, 3])))
      .toEqual(['dscr'])
  })
})

describe('the study record', () => {
  it('reads the progress from a fraction, a record or the runner’s stages', () => {
    expect(progressFraction(0.4)).toBe(0.4)
    expect(progressFraction(40)).toBe(0.4)
    expect(progressFraction({ done: 1, total: 4 })).toBe(0.25)
    expect(progressFraction(null)).toBeNull()
    expect(progressText(studyProgress({ status: 'running', stage: 'load_pack', stages: ['a', 'b', 'c', 'd'],
                                        stages_done: ['a'] }))).toBe('load pack · 1 of 4 · 25 %')
    expect(progressText(studyProgress({ status: 'running' }))).toBeNull()
  })

  it('stale from the report block’s verdict alone (PG-05)', () => {
    expect(studyStale({ status: 'done', report: { stale: true, changed: ['finance'],
      verdict: { state: 'stale', broken: [] } } }))
      .toEqual({ stale: true, changed: ['finance'], reason: null })
    // an uncompared verdict never reads fresh
    expect(studyStale({ status: 'done', report: { verdict: { state: 'uncompared', broken: [] } } }).stale).toBe(true)
    expect(studyStale({ status: 'done', report: { stale: false, verdict: { state: 'fresh', broken: [] } } }).stale)
      .toBe(false)
    // the old flags are not OR'd in: the verdict is the one source
    expect(studyStale({ status: 'done', stale: true, report: { stale: true, verdict: { state: 'fresh', broken: [] } } })
      .stale).toBe(false)
    expect(studyStale({ status: 'done', report: { present: false, stale: null } }).stale).toBe(false)
    // a stored report whose block carries no verdict never reads fresh
    expect(studyStale({ status: 'done', report: { present: true, stale: false } }).stale).toBe(true)
    expect(studyStale({ status: 'done', report: { stale: true } }).stale).toBe(true)
    expect(studyStale(null).stale).toBe(false)
  })
})

describe('WP4.7 review B3/B4', () => {
  it('names why there is no counterfactual and why staleness is unconfirmed', async () => {
    const m = await import('./financeModel')
    const s = m.counterfactualStatement({ sections: { project: { status: 'ok',
      payload: { has_counterfactual: false } } } } as never)
    expect(s).toContain('not the site party that pays the bill')
    const st = m.studyStale({ status: 'done', report: { present: true, stale: true, changed: [],
      reason: 'solve_in_flight', verdict: { state: 'stale', broken: [] } } } as never)
    expect(st.reason).toBe('solve_in_flight')
    expect(m.uncheckableReason(st.reason)).toContain('a solve is running')
    expect(m.uncheckableReason(null)).toBeNull()
  })
})

describe('baselineCaveats (#283 review)', () => {
  const rep = (flags: string[]) => ({ sections: { project: { status: 'ok', payload: {
    flags: ['load_shed_excluded:1.5'], counterfactual: { present: true, flags } } } } }) as never
  it('names a comparison that could not run, once per flag, in a fixed order', () => {
    const out = baselineCaveats(rep(['counterfactual_exceeds_supply',
                                     'counterfactual_exceeds_connection']))
    expect(out).toHaveLength(2)
    expect(out[0]).toMatch(/connection/)
    expect(out[1]).toMatch(/supply/)
  })
  it('no such flag, or no report section: nothing', () => {
    expect(baselineCaveats(rep(['counterfactual_bill:x']))).toEqual([])
    expect(baselineCaveats({} as never)).toEqual([])
  })
})

describe('a built asset without an owner (DC study chain 61)', () => {
  const turbine = 'built_without_owner:scgt_new:EUR:11627898'

  it.each(builtWithoutOwner)('says $flags in the sentence the workbooks and the report use', ({ flags, text }) => {
    expect(withoutOwnerWords(flags)).toBe(text)
  })

  it('has its own line, so neither list of flags repeats it', () => {
    const report = { sections: { project: { status: 'ok', payload: { flags: ['counterfactual_exceeds_connection', turbine] } } } } as never
    expect(baselineCaveats(report)).toHaveLength(1)
    expect(projectFlagWords([turbine])).toEqual([])
  })

  it.each([undefined, 5, turbine, { a: 1 }])('says nothing when the flags are no list: %s', flags => {
    expect(withoutOwnerWords(flags)).toBeNull()
  })
})

describe('baselineCaveats: the shed priced at VoLL (owner decision 2026-10-15)', () => {
  const rep = (flags: string[]) => ({ sections: { project: { status: 'ok', payload: {
    counterfactual: { present: true, flags } } } } }) as never
  it('a flag with its MWh suffix is matched, and says the shed is valued, not impossible', () => {
    const out = baselineCaveats(rep(['counterfactual_shed_at_voll:1234.5']))
    expect(out).toHaveLength(1)
    expect(out[0]).toMatch(/valued at the value of lost load/)
    expect(out[0]).not.toMatch(/impossible/)
  })
  it('a different flag sharing the prefix is not matched', () => {
    expect(baselineCaveats(rep(['counterfactual_shed_at_voll_extra']))).toEqual([])
  })
})

describe('baselineCaveats: a bought load and a CO2 price (H2e)', () => {
  const rep = (projectFlags: string[], cfFlags: string[]) => ({ sections: { project: {
    status: 'ok', payload: { flags: projectFlags, counterfactual: { present: true, flags: cfFlags } },
  } } }) as never
  it('says the comparison buys the load, and that the CO2 cost is cash it would pay', () => {
    const out = baselineCaveats(rep(['co2_price_period:2030:2030:80'],
                                    ['counterfactual_buys:h2_offtake']))
    expect(out).toHaveLength(2)
    expect(out[0]).toMatch(/reference price/)
    expect(out[1]).toMatch(/additional to any carbon cost already in the tariff/)
  })
})


describe('headlines: of which avoided CO2 cost (H2e)', () => {
  const rep = (cf: Record<string, unknown>) => ({ sections: { project: { status: 'ok', payload: {
    project_post_tax_npv: 1e6, counterfactual: { present: true, ...cf } } } } }) as never
  it('sits beside the NPV as its own figure when the case prices CO2', () => {
    const rows = headlines(rep({ co2_priced: true, avoided_co2_cost: [100, 250.5] }))
    const i = rows.findIndex(h => h.id === 'npv_at_wacc')
    expect(rows[i + 1].id).toBe('avoided_co2')
    expect(rows[i + 1].value).toBe(350.5)
  })
  it('a priced but unknown figure is not established; no CO2 price, no row', () => {
    const unknown = headlines(rep({ co2_priced: true, avoided_co2_cost: null }))
      .find(h => h.id === 'avoided_co2')!
    expect(unknown.value).toBeNull()
    expect(headlines(rep({ co2_priced: false })).some(h => h.id === 'avoided_co2')).toBe(false)
  })
})

describe('headlines: the NPV without end value (END-VALUE-1)', () => {
  it('stands before the avoided CO2 cost, and is left out when it is missing as well', () => {
    const ids = (bare: number | null, npv: number | null) => headlines({ sections: { project: { status: 'ok', payload: {
      project_post_tax_npv: npv, project_post_tax_npv_without_end_value: bare,
      counterfactual: { co2_priced: true, avoided_co2_cost: [1] } } } } } as never).map(h => h.id)
      .filter(i => ['npv_at_wacc', 'project_npv_no_end_value', 'avoided_co2'].includes(i))
    expect(ids(1, 2)).toEqual(['npv_at_wacc', 'project_npv_no_end_value', 'avoided_co2'])
    expect(ids(1, null)).toEqual(['npv_at_wacc', 'project_npv_no_end_value', 'avoided_co2'])
    expect(ids(null, null)).toEqual(['npv_at_wacc', 'avoided_co2'])
  })

  it('says when only the end value makes an NPV positive, before and after tax', () => {
    const aside = (npv: number, bare: number) => headlines({ sections: { project: { status: 'ok', payload: {
      project_pre_tax_npv: npv, project_pre_tax_npv_without_end_value: bare,
      project_post_tax_npv: npv, project_post_tax_npv_without_end_value: bare } } } } as never)
      .filter(h => ['project_npv_pre_tax', 'npv_at_wacc'].includes(h.id)).map(h => h.aside)
    expect(aside(2, -17)).toEqual([ABOVE_ZERO_BY_END_VALUE, ABOVE_ZERO_BY_END_VALUE])
    for (const [npv, bare] of [[2, 1], [-1, -17], [2, 0], [0, -1]]) expect(aside(npv, bare)).toEqual([undefined, undefined])
  })

  it('stands right after each NPV, and only where the case counts an end value', () => {
    const rows = (p: object) => headlines({ sections: { project: { status: 'ok', payload: p } } } as never)
    const all = rows({ project_pre_tax_npv: 4, project_pre_tax_npv_without_end_value: 3,
      project_post_tax_npv: 2, project_post_tax_npv_without_end_value: 1 })
    for (const [npv, bare, value] of [['project_npv_pre_tax', 'project_npv_pre_tax_no_end_value', 3],
      ['npv_at_wacc', 'project_npv_no_end_value', 1]] as const) {
      const i = all.findIndex(h => h.id === npv)
      expect([all[i + 1].id, all[i + 1].value]).toEqual([bare, value])
    }
    expect(rows({ project_pre_tax_npv: 4, project_post_tax_npv: 2 }).some(h => h.id.endsWith('no_end_value'))).toBe(false)
  })
})

describe('campus wording', () => {
  it('names an asset by its display name, else by its id in words', () => {
    expect(assetLabel('campus:TR_132_33_40#1', 'Main transformer')).toBe('Main transformer')
    expect(assetLabel('campus:TR_132_33_40#1')).toBe('TR 132 33 40 #1')
    expect(assetLabel('campus:TR_132_33_40#1', '  ')).toBe('TR 132 33 40 #1')
  })

  it.each(ASSET_LABEL_CASES)('names $input as the backend does', ({ input, expected }) => {
    expect(assetLabel(input)).toBe(expected)
  })

  it('says an unreplaced life once and keeps no raw codes for the campus flags', () => {
    const out = projectFlagWords([
      'campus_life_ends_unreplaced:campus:TR_132_33_40#1:2042:fixed',
      'part_not_replaced:campus:TR_132_33_40#1:investment',
      'part_not_replaced:bess:power',
      'campus_renewal_after_horizon:campus:CB_33_AL95#1:2060',
      'unknown_future_flag:12.5',
    ])
    expect(out).toEqual([
      "bess, power: its life ends inside the case's horizon and no replacement is planned.",
      UNDESCRIBED_FLAG,
    ])
  })
})


describe('project finance flags in plain words', () => {
  it('explains the excluded load, annualisation, degradation and money basis with their values', () => {
    expect(projectFlagWords([
      'load_shed_excluded:12.5', 'template_annualised:52',
      'co2_price_money_year_differs:2025:2020',
      'lcos_charge_from_surplus_at_export_price:bess:4.5',
    ])).toEqual([
      'The comparison excludes 12.5 MWh of shed load.',
      'The sampled operating cash is scaled to a full year by a factor of 52.',
      'The CO2 price is in 2025 money; the real case is in 2020 money.',
      'bess charges from 4.50 MWh of surplus generation, valued at the export price.',
    ])
  })
  it('says what a contract at a market price needs, and what of it grows (E5-08)', () => {
    expect(projectFlagWords(['contract_market_growth_missing:ppa_1', 'ppa_bounds_not_indexed:ppa_1'])).toEqual([
      'Contract “ppa_1” pays a market price, but no growth rate is stated for export prices, so its later years have no amount. Set “Escalation export” in the finance inputs (0 is allowed) and run the case again.',
      "The floor and cap of contract “ppa_1” stay as typed in every year. Its market price grows with the export price, and its premium with the contract's own indexation.",
    ])
  })
  it('words the battery degradation flags, naming the asset and what is not applied or costed', () => {
    expect(projectFlagWords([
      'degradation_dispatch_not_established:bess_new',
      'degradation_not_established:bess_new',
      'degradation_part_ambiguous:bess_new',
      'degradation_sunk_part:ups_battery',
      'degradation_not_scheduled:bess_new',
    ])).toEqual([
      'The cycling of bess new is not established from the solved dispatch in at least one period.',
      'The cycling of bess new is not established for every year in force, so its life from cycling is not applied.',
      'Bess new has several parts and none is its energy part, so its life from cycling is not applied.',
      'Ups battery is an existing battery: its end of life from cycling is reported, but the case does not cost buying it again.',
      'The life of bess new from cycling is reported but not applied: the stated replacement entries govern.',
    ])
  })
  it('shows unknown flags as an undescribed line and only removes caveats already explained beside the figures', () => {
    const caveats = ['counterfactual_exceeds_connection', 'counterfactual_shed_at_voll:5',
      'counterfactual_buys:H2', 'co2_price_period:2030:2025:50', 'counterfactual_exceeds_supply']
    expect(projectFlagWords([...caveats, 'new_flag:keep:this', 'part_not_replaced:bess:power']))
      .toEqual([UNDESCRIBED_FLAG, "bess, power: its life ends inside the case's horizon and no replacement is planned."])
    expect(baselineCaveats({ sections: { project: { payload: { flags: caveats } } } } as never)).toHaveLength(5)
  })
})

describe('the two break-even prices say which question they answer (WALK-IMPROVE-1 a)', () => {
  it('labels LCOE and the solved PPA price apart', () => {
    const rows = headlines({ lcoe_finance_consistent_eur_per_mwh: 84.48,
      ppa_price_for_target_irr_eur_per_mwh: 36.35, sections: {} } as never)
    const lcoe = rows.find(h => h.id === 'lcoe')!
    const ppa = rows.find(h => h.id === 'ppa_price')!
    expect([lcoe.value, ppa.value]).toEqual([84.48, 36.35])
    expect(lcoe.asks).toMatch(/^Break-even for all output: .*every MWh generated.*no other revenue\.$/)
    expect(ppa.asks).toMatch(/^Break-even for the PPA alone: .*target equity IRR.*other revenue kept as they are\.$/)
    expect(rows.filter(h => h.asks).map(h => h.id)).toEqual(['lcoe', 'ppa_price'])
  })
})

// The flags a Data Center Energy Hub case emits with the template's defaults
// (IBA-02 re-walk, master 443ec313). The smoke-template-journey-investment
// smoke reads the live list and checks it against projectFlagKeys.json.
const DC_FLAGS = [
  'asset_lifetime_unknown:genset_1', 'asset_lifetime_unknown:genset_2', 'asset_lifetime_unknown:genset_3',
  'asset_lifetime_unknown:genset_4', 'asset_lifetime_unknown:rooftop_pv', 'asset_lifetime_unknown:site_transformer',
  'asset_lifetime_unknown:ups_battery', 'baseline_island_rows_relaxed', 'baseline_removed:genset_new',
  'counterfactual_basis:site_today', 'degradation_bill_first_order', 'degradation_bill_volume_items_only',
  'island_critical_load_mw:32.161', 'lcoe_on_incremental_value', 'lcos_not_established:no_discharge:bess_new',
  'meter_link_not_investment:grid_import', 'remaining_basis_written_off:gewst', 'remaining_basis_written_off:kst',
]
const SNAKE = /\b[a-z]+(?:_[a-z0-9]+)+\b/
const siteToday = { sections: { project: { status: 'ok', payload: {
  flags: DC_FLAGS, counterfactual: { basis: 'compared with the site as it stands today', counterfactual_basis: 'site_today',
    notes: ['The site as it stands cannot meet the island requirements without the new builds, so it is compared without them.'] } } } } } as never

it('says which write-off a later purchase takes when its own is closed (E5-07)', () => {
  expect(projectFlagWords([
    'depreciation_class_closed:campus:tr#1:2039:afa_20', 'depreciation_class_closed:bess:2039,2051:cca_43.1',
    'depreciation_class_closed:bess:2025-03-01:afa_20',
    'first_year_allowance_closed:bess:2031,2032,2033,2034,2035,2036,2037',
  ])).toEqual([
    expect.stringMatching(/^The tax write-off set for “.+” is not available for purchases in 2039: straight-line over 20 years is used instead\.$/),
    'The tax write-off set for “bess” is not available for purchases in 2039 and 2051: Class 43.1 is used instead.',
    'The tax write-off set for “bess” is not available for a purchase on 1 March 2025: straight-line over 20 years is used instead.',
    'The first-year tax allowance is not available for “bess” in 2031, 2032, 2033, 2034, 2035 and 2 more: the ordinary half-year rule is used instead.',
  ])
})

it('says every assumed write-off of campus equipment in one sentence', () => {
  const said = (names: string[]) => projectFlagWords(names.map(n => `depreciation_class_assumed:${n}:20`))
  expect(said(['T1'])).toEqual(['The tax write-off of “T1” (20 years) is assumed from the German table for public energy supply, '
    + 'by analogy: set its depreciation class to replace it. Equipment that serves only one plant follows that plant\'s life instead.'])
  expect(projectFlagWords(['depreciation_class_assumed:T1:macrs_15'])).toEqual(['The tax write-off of “T1” (15 years) is assumed '
    + 'from IRS asset class 00.4, a plant\'s own power distribution above 500 kW, by analogy: set its depreciation class to replace it, '
    + 'for example for a smaller system. In this class the whole cost can be written off in the first year; as part of a building '
    + '(39 years) it cannot. Equipment that serves only one plant follows that plant\'s class instead.'])
  const [many, ...rest] = said(['T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'])
  expect(rest).toEqual([])
  expect(many).toContain('“T5” (20 years) and 2 more is assumed')
  expect(many).toContain('set their depreciation classes')
})

it('says that the German declining balance was taken as a default, and how to change it', () => {
  const said = (names: string[]) => projectFlagWords(names.map(n => `degressive_afa_elected:${n}`))
  expect(said(['rooftop_pv'])).toEqual(['“rooftop pv” has no depreciation class of its own, so it is written off on the German '
    + 'declining balance, because its acquisition date falls in a period that allows it. '
    + 'To use straight-line instead, set its depreciation class in the finance inputs.'])
  const [many, ...rest] = said(['a', 'b', 'c', 'd', 'e', 'f', 'g'])
  expect(rest).toEqual([])
  expect(many).toMatch(/^“a”, “b”, “c”, “d”, “e” and 2 more have no .+ set their depreciation classes in the finance inputs\.$/i)
  expect(projectFlagWords(['degressive_afa_elected'])[0]).toMatch(/^An asset has no depreciation class of its own/)
})

describe('the data-centre case flags in plain words (IBA-02)', () => {
  it('words every flag the data-centre case emits, with no raw code left', () => {
    const out = projectFlagWords(DC_FLAGS, statedFlags(siteToday))
    expect(out).toEqual([
      'No lifetime is stated for genset 1, genset 2, genset 3, genset 4, rooftop pv, site transformer and ups battery: '
        + 'the case does not check whether they need replacing inside its horizon.',
      'The site-today baseline removes genset new.',
      'The bill effect of generator degradation is a first-order estimate.',
      'The bill effect of generator degradation covers only the bill items priced by volume.',
      'The island capability carries a mean critical load of 32.161 MW.',
      'The LCOE divides the cost the investment adds by the electricity it adds over the comparison site.',
      'Levelised storage cost is not established: bess new does not discharge in the solved dispatch.',
      'Grid import is a meter link with no cost of its own, so it is not counted as an investment.',
      'Trade tax (GewSt): the tax value not yet depreciated is deducted in the last year of the case.',
      'Corporate income tax (KSt): the tax value not yet depreciated is deducted in the last year of the case.',
    ])
    for (const line of out) expect(line).not.toMatch(SNAKE)
  })
  it('names the loads the two models mark differently, unless the notes already do', () => {
    const flag = 'critical_loads_differ:“cooling”'
    expect(projectFlagWords([flag])).toEqual([expect.stringMatching(/don't mark the same loads as critical: “cooling”\. .*Mark the same loads in both\.$/)])
    const project = { payload: { counterfactual: { basis: 'site_today', notes: ['x'] }, flags: [flag] } }
    expect(projectFlagWords([flag], statedFlags({ sections: { project } } as never))).toEqual([])
  })
  it('says a single asset of unknown lifetime in the singular', () => {
    expect(projectFlagWords(['asset_lifetime_unknown:genset_1'])).toEqual([
      'No lifetime is stated for genset 1: the case does not check whether it needs replacing inside its horizon.'])
  })
  it('names a tax layer it does not know by its own name', () => {
    expect(projectFlagWords(['remaining_basis_written_off:state'])).toEqual([
      'State: the tax value not yet depreciated is deducted in the last year of the case.'])
  })
  it('skips the site-today basis only when the counterfactual sentence states it', () => {
    expect(statedFlags(siteToday)).toEqual(new Set(['counterfactual_basis:site_today', 'baseline_island_rows_relaxed']))
    expect(projectFlagWords(['counterfactual_basis:site_today'], statedFlags(siteToday))).toEqual([])
    // No stated basis: the flag stays, as a line.
    expect(projectFlagWords(['counterfactual_basis:site_today'])).toEqual([UNDESCRIBED_FLAG])
    // A neighbouring value is never skipped.
    expect(projectFlagWords(['counterfactual_basis:analytic'], statedFlags(siteToday)))
      .toEqual([UNDESCRIBED_FLAG])
    const analytic = { sections: { project: { status: 'ok', payload: {
      counterfactual: { basis: 'compared with an analytic baseline', counterfactual_basis: 'analytic' } } } } } as never
    expect(statedFlags(analytic)).toEqual(new Set())
  })
  it('skips a no-load flag only when the counterfactual states it (template-e2e 64)', () => {
    const withBasis = (v: unknown) => ({ sections: { project: { status: 'ok', payload: { counterfactual: {
      basis: 'compared with no plant', counterfactual_basis: 'analytic', no_load_basis: v } } } } }) as never
    expect(statedFlags(withBasis('no_plant'))).toEqual(new Set(['counterfactual_no_plant']))
    expect(statedFlags(withBasis('existing_only'))).toEqual(new Set(['counterfactual_existing_only']))
    expect(projectFlagWords(['counterfactual_no_plant'], statedFlags(withBasis('no_plant')))).toEqual([])
    // Not served, or served as the other one: the flag is still caught as a line.
    expect(projectFlagWords(['counterfactual_no_plant'])).toEqual([UNDESCRIBED_FLAG])
    expect(projectFlagWords(['counterfactual_no_plant'], statedFlags(withBasis(null)))).toEqual([UNDESCRIBED_FLAG])
    expect(projectFlagWords(['counterfactual_no_plant'], statedFlags(withBasis('existing_only'))))
      .toEqual([UNDESCRIBED_FLAG])
    expect(statedFlags(withBasis('constructor'))).toEqual(new Set())
  })
  it('words the IRR sign check on each cash-flow stream (DC chain 04)', () => {
    const streams = ['project_pre_tax', 'project_post_tax', 'equity_pre_tax', 'equity_post_tax']
    expect(projectFlagWords(streams.map(s => `${s}:irr_multiple_sign_changes`))).toEqual([
      'The project cash flow before tax changes sign more than once, so its IRR is not unique. The NPV is unaffected.',
      'The project cash flow after tax changes sign more than once, so its IRR is not unique. The NPV is unaffected.',
      'The equity cash flow before tax changes sign more than once, so its IRR is not unique. The NPV is unaffected.',
      'The equity cash flow after tax changes sign more than once, so its IRR is not unique. The NPV is unaffected.',
    ])
    expect(projectFlagWords(['project_post_tax:something_new'])).toEqual([UNDESCRIBED_FLAG])
  })

  it('words the IPP report caveats the walkthrough found unworded or raw (finance walk 02-04)', () => {
    const words = projectFlagWords([
      'contract_ends:ppa_pv:2039',
      'solve_ppa_irr_multiple_sign_changes',
      'degradation_bill_value_negative:_',
      'degradation_bill_value_negative:2031',
      'export_degrades_by_generation_share:bill:injection',
      'export_degrades_by_generation_share:export_price:export_price',
      'lcos_charge_from_surplus_at_export_price:bess:47832.74',
    ])
    expect(words).toEqual([
      "Contract “ppa_pv” pays until 2039, inside the case's horizon: its revenue stops after that year.",
      'The cash flow behind the solved PPA price changes sign more than once, so the price that reaches the target IRR is not unique.',
      'The bill value attributed to degradation is negative.',
      'The bill value attributed to degradation is negative in period 2031.',
      "Export revenue on the injection bill item degrades in proportion to each owner's generator output.",
      "Export revenue on the export price degrades in proportion to each owner's generator output.",
      'bess charges from 47.83 GWh of surplus generation, valued at the export price.',
    ])
    expect(words.slice(1).join(' ')).not.toMatch(/_|bill:/)
  })

  it('names a contract as its form does in every sentence on its years', () => {
    expect(projectFlagWords(['contract_never_paid:ppa_pv', 'contract_cut_by_horizon:ppa_pv:2049',
      'contract_years_before_plant:ppa_pv:1']).every(t => t.startsWith('Contract “ppa_pv” '))).toBe(true)
  })

  it('names the first and last paid year of a contract', () => {
    expect(projectFlagWords(['contract_paid:ppa_pv:2035:2044', 'contract_paid:lease:2030:2030'])).toEqual([
      'Contract “ppa_pv” is paid from 2035 to 2044.', 'Contract “lease” is paid in 2030 only.',
    ])
    // One line for each contract: how it ends, with no second line. A stored case without the paid years keeps its own.
    expect(projectFlagWords(['contract_paid:a:2033:2042', 'contract_ends:a:2042', 'contract_paid:b:2033:2049', 'contract_cut_by_horizon:b:2049',
      'contract_ends:old:2039'])).toEqual([
      'Contract “a” is paid from 2033 to 2042. The case runs on after that without it.',
      'Contract “b” is paid from 2033 to 2049, the last year of the case. Its later years are not counted.',
      "Contract “old” pays until 2039, inside the case's horizon: its revenue stops after that year.",
    ])
  })

  it('says where the wear of a battery is not counted, and why (E5-23)', () => {
    expect(projectFlagWords([
      'battery_fade_losing_years:2034',
      'battery_fade_losing_years:2034+2035+2036',
      'battery_fade_losing_years:2030+2034',
      'battery_fade_not_established:bess:supply_price:several_priced_generators',
      'battery_fade_other_owner:bess',
      'battery_fade_site_needs_it:bess:1460.2',
      'battery_fade_straight_line:resale',
      'battery_fade_straight_line:energy',
    ])).toEqual([
      'In 2034 the batteries cost this owner more than they bring in, so their wear is not counted in that year: a smaller battery would lose less.',
      'From 2034 to 2036 the batteries cost this owner more than they bring in, so their wear is not counted in those years: a smaller battery would lose less.',
      'In 2030, 2034 the batteries cost this owner more than they bring in, so their wear is not counted in those years: a smaller battery would lose less.',
      'The wear of bess is not counted, because a price or a flow without it is not known, so later years are optimistic.',
      "Bess belongs to another owner. Its wear is not counted in this owner's figures.",
      "The site's connection cannot replace 1.46 GWh a year from bess. That part is not reduced as it loses capacity, so later years are optimistic.",
      'In some hours the battery turns the site from buying to selling at a price above the import price. There the value of a worn battery is an estimate and can be a little high.',
      'The tariff item “energy” gets cheaper with volume, so the value of a worn battery on it is an estimate and can be a little high.',
    ])
  })

  it('tells the seller why its market sales are lower', () => {
    expect(projectFlagWords(['market_sales_less_contract:ppa_pv'])).toEqual([
      "Market sales leave out the energy sold under contract “ppa_pv”: it earns the contract's price only.",
    ])
  })

  it('keeps the handled flag keys and projectFlagKeys.json the same set', () => {
    expect(new Set(projectFlagKeys.worded)).toEqual(PROJECT_FLAG_KEYS)
    expect(projectFlagKeys.worded).toHaveLength(PROJECT_FLAG_KEYS.size)
    expect(projectFlagKeys.stated).toEqual(['baseline_island_rows_relaxed', 'counterfactual_basis:site_today',
                                            'counterfactual_no_plant', 'counterfactual_existing_only'])
  })
})

describe('a study asset drawn from a network element that has a cost too (E6-13)', () => {
  const FLAG = 'extra_asset_same_as_network_asset:'
  const EFFECT = ', which has a cost in the network too. If they are the same equipment, its cost is counted twice and the investment is too high. The case can\'t leave one out yet.'
  const texts = (...vs: string[]) => projectFlagLines(vs.map(v => FLAG + v)).map(l => l.text)

  it('names both, also when a name holds a colon or a hash', () => {
    expect(texts('campus:TR_132_33_63#1:GRID_IMPORT')).toEqual(
      [`“TR 132 33 63 #1” from the grid study was drawn from “GRID_IMPORT”${EFFECT}`])
    expect(texts('campus:TR#12:T: 1#2')).toEqual([`“TR #12” from the grid study was drawn from “T: 1#2”${EFFECT}`])
  })

  it('gives one line per network element, with at most five names', () => {
    expect(texts('campus:TR#1:A', 'campus:CB#1:B', 'campus:TR#2:A')).toEqual([
      `“TR #1” and “TR #2” from the grid study were drawn from “A”${EFFECT}`,
      `“CB #1” from the grid study was drawn from “B”${EFFECT}`])
    const units = (n: number) => texts(...Array.from({ length: n }, (_, i) => `campus:TR#${i + 1}:A`))
    expect(units(5)).toEqual([`“TR #1”, “TR #2”, “TR #3”, “TR #4” and “TR #5” from the grid study were drawn from “A”${EFFECT}`])
    expect(units(7)).toEqual([`“TR #1”, “TR #2”, “TR #3”, “TR #4”, “TR #5” and 2 more from the grid study were drawn from “A”${EFFECT}`])
  })
})

describe('a code with no words stays out of the text, in the title (UX rule c, GK G2)', () => {
  it('says how often each modelled month counts in a full year (E1-07)', () => {
    expect(projectFlagLines(['template_annualised_monthly:peak:a:2030-01=11.92,2030-02=0.08,2030-03=0']).map(l => l.text)).toEqual([
      'Monthly item peak:a is estimated for a full year from the months covered: January counts 11.92 times, February counts 0.08 times, March counts less than 0.01 times.'])
    expect(projectFlagLines(['template_annualised_monthly:peak:12']).map(l => l.text)).toEqual([
      'Monthly item peak is scaled to a full year by a factor of 12.'])
  })

  it('keeps an undescribed flag as a line whose title carries its code', () => {
    expect(projectFlagLines(['new_flag:keep:this', 'template_annualised:52', 'lcos_not_established:brand_new:bess'])).toEqual([
      { text: UNDESCRIBED_FLAG, code: 'new_flag:keep:this' },
      { text: 'The sampled operating cash is scaled to a full year by a factor of 52.', code: null },
      { text: `Levelised storage cost is not established: ${UNDESCRIBED_REASON}.`, code: 'lcos_not_established:brand_new:bess' },
    ])
    for (const l of projectFlagLines(['new_flag:keep:this'])) expect(l.text).not.toMatch(SNAKE)
  })

  it('says both marks on the campus equipment cost in one sentence, the unmet needs first', () => {
    const texts = (flags: string[]) => projectFlagLines(flags).map(l => l.text)
    const both = CAMPUS_COST_INCOMPLETE + ' It is also preliminary: no finished joint optimisation confirms it.'
    expect(texts(['campus_needs_unresolved', 'campus_cost_preliminary'])).toEqual([both])
    expect(texts(['campus_cost_preliminary', 'campus_needs_unresolved'])).toEqual([both])
    expect(texts(['campus_cost_preliminary'])).toEqual([CAMPUS_COST_PRELIMINARY])
    expect(texts(['campus_needs_unresolved'])).toEqual([CAMPUS_COST_INCOMPLETE])
  })
  it('words every reason lcos.py gives, and an unknown one plainly with its code in the title', () => {
    const reasons = ['wacc_nominal_missing', 'degradation_missing:bess_a', 'charging_cost_not_established:bess_a',
      'escalation_missing:fixed_om', 'om_not_established:fom_bess', 'capex_not_established', 'overnight_cost_missing:bess_a',
      'terminal_needs_part_lifetimes:bess_a', 'terminal_part_unknown:bess_a:power_unit', 'terminal_needs_lp_rate',
      'terminal_needs_inflation', 'terminal_rate_unusable',
      'no_discharge:bess_a', 'real_not_established:inflation_missing']
    const row = headlines({ sections: { project: { status: 'ok', payload: {
      lcos_nominal_per_mwh: null, lcos_real_per_mwh: null, lcos: { assets: { bess_a: {} }, reasons } } } } })
      .find(h => h.id === 'lcos_real')!
    expect(row.note!.split('; ')).toEqual([
      'no nominal discount rate (WACC) is stated', 'no degradation rate is stated for bess a',
      'the charging cost of bess a is not established', 'no escalation rate is stated for fixed om costs',
      'the operating cost fom bess is not established', 'the investment cost is not established',
      'no investment cost is stated for bess a', "the value of bess a at the end of the case needs its parts' lifetimes",
      'the lifetime of bess a, power unit, is not known',
      "the value at the end of the case needs the optimisation's discount rate",
      'the value at the end of the case needs an inflation rate',
      'the inflation is above the discount rate, so the value at the end of the case has no usable rate',
      'bess a does not discharge in the solved dispatch', 'the real figure needs an inflation rate',
    ])
    expect(row.note).not.toMatch(SNAKE)
    expect(row.noteCode).toBe(reasons.join('; '))
    const odd = headlines({ sections: { project: { status: 'ok', payload: {
      lcos_nominal_per_mwh: null, lcos_real_per_mwh: null,
      lcos: { assets: { b: {} }, reasons: ['brand_new_reason:b', 'real_not_established:cpi_gone'] } } } } })
      .find(h => h.id === 'lcos_real')!
    expect(odd.note).toBe(`${UNDESCRIBED_REASON}; ${UNDESCRIBED_REASON}`)
    expect(odd.noteCode).toBe('brand_new_reason:b; real_not_established:cpi_gone')
  })
})

describe('the island-relaxed baseline is said once, by the counterfactual notes (GK F1)', () => {
  const withNotes = (notes: string[]) => ({ sections: { project: { status: 'ok', payload: {
    counterfactual: { basis: 'compared with the site as it stands today', counterfactual_basis: 'site_today', notes } } } } }) as never
  it('leaves the flag out when the notes are served', () => {
    expect(projectFlagWords(['baseline_island_rows_relaxed'], statedFlags(withNotes(['The site as it stands cannot …'])))).toEqual([])
  })
  it('keeps it, as an undescribed line with its code, when no notes are served', () => {
    expect(statedFlags(withNotes([]))).toEqual(new Set(['counterfactual_basis:site_today']))
    expect(projectFlagLines(['baseline_island_rows_relaxed'], statedFlags(withNotes([]))))
      .toEqual([{ text: UNDESCRIBED_FLAG, code: 'baseline_island_rows_relaxed' }])
  })
})

describe('the LCOS reason words cover what lcos.py emits (GK, exact set)', () => {
  it('words exactly the reason kinds lcos.py gives, listed by hand from lcos.py', () => {
    // lcos.py: 116 wacc_nominal_missing, 122 degradation_missing, 140 charging_cost_not_established,
    // 149/186 escalation_missing, 156 om_not_established, 162 capex_not_established, 164 overnight_cost_missing,
    // 182 terminal_needs_part_lifetimes, 183 terminal_part_unknown, 186 terminal_needs_lp_rate and the rate reasons beside it,
    // 200 no_discharge, 218 real_not_established.
    expect(LCOS_REASON_KEYS).toEqual(new Set(['wacc_nominal_missing', 'degradation_missing',
      'charging_cost_not_established', 'escalation_missing', 'om_not_established', 'capex_not_established',
      'overnight_cost_missing', 'terminal_needs_part_lifetimes', 'terminal_part_unknown', 'terminal_needs_lp_rate',
      'terminal_needs_inflation', 'terminal_rate_unusable', 'no_discharge', 'real_not_established']))
  })

  it('a solved PPA price that is not established says why in words, never as a code (finance-2 walk)', () => {
    const row = (status: string) => headlines({ ppa_price_for_target_irr_eur_per_mwh: null, sections: { project: {
      status: 'ok', payload: { solved_ppa_price: null, solve_ppa_status: status } } } }).find(h => h.id === 'ppa_price')!
    const ambiguous = row('solve_ppa_ambiguous_contract')
    expect(ambiguous.note).toMatch(/more than one owner-sold PPA/)
    expect(ambiguous.noteCode).toBeUndefined()
    expect(row('solve_ppa_no_root:target_met_at_zero_price').note).toMatch(/even at a zero price/)
    expect(row('solve_ppa_irr_ambiguous:2').note).toMatch(/more than one price/)
    expect(row('solve_ppa_brand_new').note).toBe(UNDESCRIBED_REASON)
    // No solve asked for: nothing to establish, said so (the engine solves a PPA price only when asked).
    expect(row(null as unknown as string).notApplicable).toMatch(/no PPA price was asked for/)
    expect(ambiguous.notApplicable).toBeUndefined()
  })
})
