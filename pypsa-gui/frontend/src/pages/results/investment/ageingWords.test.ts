// E5-21: what a page says where the effect of solar and wind ageing is not known.
import { describe, expect, it } from 'vitest'
import { kpiText, servedReasonText } from './businessCaseReport'
import { BOTH_SIDES_AGE, headlines, projectFlagWords, statedFlags } from './financeModel'
import { AGEING_ABOVE, ageingMissedWords, ageingNote, ageingOnce, seeAbove } from './ageingWords'

const LEAD = 'Not established: the effect of solar and wind ageing is not known, because '
const CODE = 'ageing_not_established:aged_solve_failed:infeasible:targets=min_renewable_fraction'
const SAID = `${LEAD}with less output from solar and wind, this design can't serve the load or keep its yearly targets `
  + '(“Minimum renewable fraction”). Add capacity or relax a target, then run again.'
type Report = Parameters<typeof headlines>[0]

const report = (payload: object, status = 'ok', note: string | null = null) =>
  ({ sections: { project: { status, note, payload } } }) as unknown as Report

describe('ageing not known', () => {
  const note = `operating:line_not_established:${CODE}`

  it('says the sentence on the NPV and IRR rows, with the code in the title', () => {
    const rows = headlines(report({ project_post_tax_npv: null, project_post_tax_irr: null,
      project_post_tax_npv_without_ageing: 5, project_pre_tax_npv_without_ageing: 6,
      equity_post_tax_npv_without_ageing: 7, project_post_tax_npv_without_end_value_without_ageing: -8,
      project_pre_tax_npv_without_end_value_without_ageing: -9 }, 'not_established', note))
    for (const id of ['npv_at_wacc', 'project_irr_post_tax']) {
      expect(rows.find(h => h.id === id)).toMatchObject({ note: SAID, noteCode: note })
    }
    const without = rows.filter(h => h.id.endsWith('_without_ageing'))
    expect(without.map(h => h.label)).toEqual(['Project NPV before tax, without ageing',
      'Project NPV before tax, without end value and without ageing', 'Project NPV after tax, without ageing',
      'Project NPV after tax, without end value and without ageing', 'Equity NPV after tax, without ageing'])
    for (const h of without) {
      expect(h.asks).toBe('Leaves out the ageing of solar and wind, because its effect is not known. It is not the NPV.')
    }
  })

  it('names the time limit as its page does, and at most five targets', () => {
    expect(ageingNote('ageing_not_established:aged_solve_stopped:time_limit')).toBe(
      `${LEAD}the optimisation with aged output reached its time limit. `
      + 'Raise the time limit in Solver settings (Expert), on the Solver tab or under “Unit Commitment (MIP)” on the Dispatch tab, '
      + 'then run again.')
    expect(ageingNote('ageing_not_established:plan_solve_stopped:iteration_limit'))
      .toBe(`${LEAD}the optimisation of this design stopped before it found the cheapest run.`)
    expect(ageingNote('ageing_not_established:aged_solve_failed:infeasible:targets=a,b,c,d,e,f,g'))
      .toContain('(“a”, “b”, “c”, “d”, “e” and 2 more)')
  })

  it('says it on the debt ratios too, whose own reason only names the missing cash flow', () => {
    const rows = headlines({ ...report({ flags: [CODE] }, 'not_established'), min_dscr: null, sections: {
      project: { status: 'not_established', note: null, payload: { flags: [CODE] } },
      debt: { status: 'not_established', note: 'cfads_not_established', payload: {} } } } as never)
    expect(rows.find(h => h.id === 'min_dscr')).toMatchObject({ note: SAID, noteCode: 'cfads_not_established' })
  })

  it('says the same in the notes and on the business case', () => {
    expect(projectFlagWords([CODE])).toEqual([SAID])
    expect(ageingNote('operating:line_not_established:ageing_not_established:no_solve_left_in_run_budget'))
      .toBe(`${LEAD}this run had no optimisation left for it. Run the investment case again from Results.`)
    const items = [{ section: 'operating', code: `line_not_established:${CODE}` }]
    expect(servedReasonText(items)).toBe(SAID)
    const kpi = { value: null, status: 'not_established', reason: `operating_not_established: line_not_established:${CODE}` }
    expect(kpiText(kpi as never, 'amount', { row_reason: { project_post_tax: items } } as never, 'project_npv')).toBe(SAID)
    expect(kpiText(kpi as never, 'amount')).toBe(SAID)
  })
})

describe('said once', () => {
  const said = ageingNote('ageing_not_established:no_solve_left_in_run_budget')
  it('points back to the sentence that stands above', () => {
    expect(seeAbove(said, said)).toBe(AGEING_ABOVE)
    expect(seeAbove(`${said}; no P&L`, said)).toBe(`${AGEING_ABOVE}; no P&L`)
    expect(seeAbove('no P&L', said)).toBe('no P&L')
    expect(ageingOnce([said, 'n/a', said, undefined])).toEqual([said, 'n/a', AGEING_ABOVE, undefined])
  })
})

describe('a yearly target left out', () => {
  const left = 'The effect of ageing is worked out without the yearly targets.'
  it('names the target with the value reached and asked', () => {
    expect(projectFlagWords(['ageing_missed_target:plan:min_renewable_fraction:0.5211:0.6',
      'ageing_missed_target:today:ens_cap_permyriad:1200.25:5'])).toEqual([
      `With aged output, “Minimum renewable fraction” is missed: 52.1% reached, 60% asked. ${left}`,
      `On the site as it stands today, with aged output, “ENS target” is missed: 1,200.3 MWh a year go unserved; the limit allows 5 MWh. ${left}`,
    ])
  })
  it('names a target alone where its value was not read', () => {
    expect(projectFlagWords(['ageing_missed_target:plan:co2_limit_t_per_yr:1200:1000',
      'ageing_missed_target:plan:import_energy_cap_mwh_per_year:50.04:50',
      'ageing_missed_target:plan:gas cap (period 2030):9:8',
      'ageing_missed_target:plan:min_cfe_share:0.4999999:0.5'])).toEqual([
      `With aged output, “CO₂ limit” is missed: 1,200 t CO₂ a year reached, the limit is 1,000 t. ${left}`,
      `With aged output, “Yearly import cap” is missed: 50.04 MWh a year imported, the cap is 50 MWh. ${left}`,
      `With aged output, “gas cap (period 2030)” is missed: 9 t CO₂ reached, the limit is 8 t CO₂. ${left}`,
      `With aged output, “Carbon-free energy target” is missed: 49.99999% reached, 50% asked. ${left}`,
    ])
    expect(projectFlagWords(['ageing_missed_target:plan:my cap'])).toEqual([
      `With aged output, not every yearly target can be met, “my cap” among those left out. ${left}`])
  })
})

describe('ageing on both sides', () => {
  const both = report({ project_post_tax_npv: 1, project_pre_tax_npv: 2, flags: ['ageing_on_both_sides'] })

  it('says it once, under the after-tax NPV', () => {
    expect(BOTH_SIDES_AGE).toBe('Solar and wind that stand today age with and without the project, so ageing can raise this NPV.')
    expect(headlines(both).filter(h => h.aside).map(h => [h.id, h.aside])).toEqual([['npv_at_wacc', BOTH_SIDES_AGE]])
    expect(projectFlagWords(['ageing_on_both_sides'], statedFlags(both))).toEqual([])
  })

  it('says over what time the unserved load is counted', () => {
    expect(projectFlagWords(['ageing_unserved_mwh:12'])).toEqual(
      ['With aged output, 12 MWh more load goes unserved a year. The case counts no cost for it.'])
    expect(projectFlagWords(['ageing_unserved_today_mwh:12:periods'])).toEqual(
      ['On the site as it stands today, aged output leaves 12 MWh more load unserved, added up over one year of each modelled period. The case counts no cost for it.'])
    expect(projectFlagWords(['ageing_unserved_mwh:12:hours'])).toEqual(
      ['With aged output, 12 MWh more load goes unserved, over the modelled hours. The case counts no cost for it.'])
    expect(projectFlagWords(['ageing_battery_life_from_plan'])).toEqual(
      ['Battery life comes from the optimisation without ageing of solar and wind.'])
  })

  it('names the product made less of, and its value', () => {
    expect(projectFlagWords(['ageing_lost_product:1200.5:600250:year:NH3:export'])).toEqual(
      ['With aged output, the site makes 1,200.5 t less “NH3:export” a year. It is worth € 600,250 at the value of lost production, and that is in the figures.'])
    expect(projectFlagWords(['ageing_lost_product_today:3::periods:H2'])).toEqual(
      ['With aged output, the site as it stands today makes 3 t less “H2”, added up over one year of each modelled period. No value is stated for it, so the figures do not count it. State a value of lost production and run the case again to count it.'])
    // No tonnes known, or none that shows: no amount is written, and no € 0.
    expect(projectFlagWords(['ageing_lost_product::0:hours:H2'])).toEqual(
      ['With aged output, the site makes less “H2”, over the modelled hours.'])
  })
})

describe('codes and names from outside', () => {
  it('does not find built-in names in the word lists', () => {
    expect(ageingNote('ageing_not_established:constructor')).toBe(ageingNote('ageing_not_established:other'))
    expect(ageingMissedWords('plan:toString:2:1')).toContain('“toString” is missed')
  })

  it('reads a long note without a code at once', () => {
    const start = performance.now()
    ageingNote(`ageing_not_established:x, ${'a:'.repeat(20000)} ${'b'.repeat(40000)}`)
    expect(performance.now() - start).toBeLessThan(1000)
    expect(ageingNote('1:ageing_not_established:no_solve_left_in_run_budget').slice(0, 2)).toBe('1:')
  })
})
