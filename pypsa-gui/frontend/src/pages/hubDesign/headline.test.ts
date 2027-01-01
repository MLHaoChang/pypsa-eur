// Guided-mode spec §5.5: the Results card's plain-language headline, one
// sentence per outcome. Numbers are the review's (summary / evidence) and the
// report's, never computed anew.
import { describe, expect, it } from 'vitest'
import type { EhReferenceDesignReport, EhReview } from '../../api/simulation'
import { headline, riskName } from './headline'
import verdictLines from '../../../../backend/tests/data/verdict_line_cases.json'

type OkReview = Extract<EhReview, { status: 'ok' }>

function review(summary: OkReview['summary'], findings: OkReview['findings'] = []): OkReview {
  return { status: 'ok', source: 'stored report', stale: false, summary, findings, next_steps: [] }
}

function report(extra: Partial<EhReferenceDesignReport> = {}): EhReferenceDesignReport {
  return { archetype: 'weak_flexible', pack_hash: 'h', assumptions_hash: 'a', ...extra }
}

const cert = (payload: Record<string, unknown>, note?: string) => ({
  sections: { certification: { status: 'ok' as const, payload, note: note ?? null } },
})

describe('headline (§5.5)', () => {
  it('a pass withheld for a critical load below the IT load gives that reason, not more runs (E6-04)', () => {
    expect(headline(review({ verdict: 'inconclusive', mc_lole_h_per_year: 0.4, target_lole_h: 3,
      critical_load_note: 'The critical bus carries less than the IT load.' }), report()))
      .toBe('Reliability goal not decided. The critical bus carries less than the IT load. '
        + 'Correct it in the Data centre card, then run the study again.')
  })

  it('fail: rounded shortfall vs the goal, driven by the top FMEA mode', () => {
    const r = report({
      mc_lole_h: 12.38,
      sections: {
        certification: { status: 'ok', payload: { verdict: 'fail', lole_h_per_year: 12.38, target_lole_h: 3 } },
        fmea_top: { status: 'ok', payload: { rows: [
          { mode_id: 'B:grid_import', name: 'grid_import' },
          { mode_id: 'B:x', name: 'second' }] } },
      },
    })
    expect(headline(review({ verdict: 'fail', mc_lole_h_per_year: 12.38, target_lole_h: 3 }), r))
      .toBe('Reliability goal not reached: about 12.4 h/yr of shortfall vs a 3 h/yr goal, driven by Grid import')
  })

  it('fail with unlike batteries: says in which order they were used', () => {
    const r = report({ sections: { certification: { status: 'ok', payload: {
      verdict: 'fail', store_order: 'with the fullest battery used first; another order can give fewer hours short' } } } } as never)
    expect(headline(review({ verdict: 'fail', mc_lole_h_per_year: 7.6, target_lole_h: 2.5 }), r)).toBe(
      'Reliability goal not reached: about 7.6 h/yr of shortfall vs a 2.5 h/yr goal, driven by the plan\'s energy limit. '
      + 'This is with the fullest battery used first; another order can give fewer hours short.')
  })

  it('fail without ranked risks: driven by the plan\'s energy limit', () => {
    expect(headline(review({ verdict: 'fail', mc_lole_h_per_year: 7.6, target_lole_h: 2.5 }), report()))
      .toBe('Reliability goal not reached: about 7.6 h/yr of shortfall vs a 2.5 h/yr goal, driven by the plan\'s energy limit')
  })

  it('fail: a row with no name falls back to its mode id', () => {
    const r = report({ sections: { fmea_top: { status: 'ok', payload: { rows: [{ mode_id: 'B:tie' }] } } } })
    expect(headline(review({ verdict: 'fail', mc_lole_h_per_year: 4, target_lole_h: 3 }), r))
      .toMatch(/, driven by B:tie$/)
  })

  it('inconclusive: the per-year interval straddles the goal', () => {
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 3.1,
      lole_ci: [4.4, 7.8], horizon_years: 2, target_lole_h: 3 }) })
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 3.1, target_lole_h: 3 }, [{
      id: 'certification_inconclusive', severity: 'medium', title: 't', recommendation: 'r', actions: [],
      evidence: { verdict: 'inconclusive', lole_ci_per_horizon: [4.4, 7.8] } }])
    expect(headline(rv, r)).toBe(
      'Reliability goal not decided: the shortfall estimate (2.2–3.9 h/yr) straddles the 3 h/yr goal. Run the study again: it now draws outages until the goal is decided.')
  })

  it('inconclusive without a horizon: the evidence interval is read as is', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 3, target_lole_h: 3 }, [{
      id: 'certification_inconclusive', severity: 'medium', title: 't', recommendation: 'r', actions: [],
      evidence: { lole_ci_per_horizon: [1.6, 4.2] } }])
    expect(headline(rv, report())).toBe(
      'Reliability goal not decided: the shortfall estimate (1.6–4.2 h/yr) straddles the 3 h/yr goal. Run the study again: it now draws outages until the goal is decided.')
  })

  it('converts the finding\'s horizon interval by its own years when no report is loaded', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 3.1, target_lole_h: 3 }, [{
      id: 'certification_inconclusive', severity: 'medium', title: 't', recommendation: 'r', actions: [],
      evidence: { lole_ci_per_horizon: [62.25, 108.2], horizon_years: 18 } }])
    expect(headline(rv, report())).toContain('(3.5–6.0 h/yr)')
  })

  // template-e2e 21: a goal under the resolution floor is not a straddle; the
  // sentence names the floor and the fewest runs that resolve the goal.
  it('inconclusive below the resolution floor: names the floor and the minimum runs', () => {
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 0, lole_ci: [0, 0],
      horizon_years: 2, target_lole_h: 3, resolution_floor_h: 104.2, n_samples: 1,
      below_floor: true, min_draws: 18 }) })
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: 3 })
    expect(headline(rv, r)).toBe(
      'Reliability goal not decided: with 1 draw, the smallest shortfall it can show is 52.1 h/yr, more than your 3 h/yr goal. Run the study again: it now draws outages until the goal is decided.')
  })

  // E4-03: part of a longer step can count, so a whole step is named instead.
  it('below the floor on 3 h steps: names one full time step', () => {
    const at = (over: Record<string, unknown>) => headline(
      review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: over.target_lole_h as number }),
      report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 0, lole_ci: [0, 0], horizon_years: 1,
        resolution_floor_h: 52.1, n_samples: 1, below_floor: true,
        clock: { step_hours: [3], stores_weight_hours: [3], notes: [] }, ...over }) }))
    expect(at({ target_lole_h: 3, min_draws: 18 })).toBe(
      'Reliability goal not decided: with 1 draw, one full time step without supply already counts as 52.1 h/yr, more than your 3 h/yr goal. Run the study again: it now draws outages until the goal is decided.')
    expect(at({ target_lole_h: 3, min_draws: 18, n_samples: 2 }))
      .toMatch(/with 2 draws, one full time step without supply already counts as/)
    expect(at({ target_lole_h: 0, min_draws: null })).toBe(
      'Reliability goal not decided: with 1 draw, one full time step without supply counts as 52.1 h/yr, and a 0 h/yr goal allows none. Allow some shortfall (section 8, Scenarios & optimisation) to decide it.')
    expect(at({ target_lole_h: 3, min_draws: 18, clock: { step_hours: [1], stores_weight_hours: [52], notes: [] } }))
      .toMatch(/the smallest shortfall it can show is 52\.1 h\/yr/)
  })

  // GK A ask 1: past the 256,000-draw limit the sentence names no run count.
  it('below the floor past the 256,000-draw limit: no run count, allow more shortfall', () => {
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 0, lole_ci: [0, 0],
      horizon_years: 1, target_lole_h: 0.01, resolution_floor_h: 168, n_samples: 1,
      below_floor: true, min_draws: 256_001 }) })
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: 0.01 })
    expect(headline(rv, r)).toBe(
      'Reliability goal not decided: with 1 draw, the smallest shortfall it can show is 168 h/yr, more than your 0.01 h/yr goal, and even 256,000 draws (the most there are) could not decide it. Allow more shortfall (section 8, Scenarios & optimisation) to decide it.')
    const at = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 0, lole_ci: [0, 0],
      horizon_years: 1, target_lole_h: 0.01, resolution_floor_h: 20, n_samples: 1,
      below_floor: true, min_draws: 256_000 }) })
    expect(headline(rv, at)).toMatch(/Run the study again: it now draws/)
  })

  it('below the floor with a zero goal: no run count settles it', () => {
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 0, lole_ci: [0, 0],
      horizon_years: 1, target_lole_h: 0, resolution_floor_h: 0.104, n_samples: 500,
      below_floor: true, min_draws: null }) })
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: 0 })
    expect(headline(rv, r)).toBe(
      'Reliability goal not decided: with 500 draws, the smallest shortfall it can show is 0.104 h/yr, and a 0 h/yr goal allows none. Allow some shortfall (section 8, Scenarios & optimisation) to decide it.')
  })

  it('inconclusive with the reason the study wrote: that text, and no run count it cannot set', () => {
    const undecided = 'Not decided: about 3.15 h/yr are expected, and the goal of 3 h/yr lies between the lower and the upper end.'
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 3.15, lole_ci: [1.95, 6.93],
      horizon_years: 1, target_lole_h: 3, undecided }) })
    expect(headline(review({ verdict: 'inconclusive', mc_lole_h_per_year: 3.15, target_lole_h: 3 }), r)).toBe(undecided)
  })

  it('inconclusive held by an outage too rare for the runs says so in the study\'s own sentence', () => {
    const held = { text: 'An outage of “grid_import” is so rare that few runs hold one.',
      names: ['grid_import'], draws_needed: 3585 }
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 18,
      lole_ci: [15, 39], horizon_years: 1, target_lole_h: 25 }) })
    const text = headline(review({ verdict: 'inconclusive', mc_lole_h_per_year: 18,
      target_lole_h: 25, rare_outages_held: held }), r)
    expect(text).toBe(`Reliability goal not decided: ${held.text}`)
  })

  it.each([
    ['inconclusive', 'Reliability goal not decided. It depends on “Mill 1”.'],
    ['pass', 'Reliability goal reached even in the bad case.'],
    ['fail', 'Reliability goal not reached, even in the good case of the assumed failure data.'],
  ])('a %s with assumed failure data is the study\'s own sentence, with the case it names', (verdict, text) => {
    const rv = review({ verdict, mc_lole_h_per_year: 41, target_lole_h: 25,
      assumed_ranges: { text, figure: '3 h a year in the good case, 41 in the bad case', notes: [] } })
    expect(headline(rv, null)).toBe(`${text} Shortfall: 3 h a year in the good case, 41 in the bad case, for a goal of 25 h a year.`)
  })

  it('supply without failure data holds the goal back: that sentence, and no other cause', () => {
    const text = 'Reliability goal not decided. The goal is reached if “Solar 1” never fails, but it has no failure data. Enter its failure rate and repair time.'
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 3, target_lole_h: 25, no_failure_data: text, no_failure_data_holds: true,
      assumed_ranges: { text: null, figure: '3 h a year in the good case, 4 in the bad case', notes: [] } })
    expect(headline(rv, null)).toBe(text)
  })

  it('inconclusive held by a feeder bound names the feeder, not more runs (GK A F6\')', () => {
    // The interval (≈ 10–21 h/yr) sits under the 25 h/yr goal: it does not straddle.
    const r = report({ ...cert({ verdict: 'inconclusive', lole_h_per_year: 15,
      lole_ci: [10, 21], horizon_years: 1, target_lole_h: 25 }) })
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 15, target_lole_h: 25,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['site_transformer'],
        bound_h_per_year: 43.8 }], chained: [] } })
    const text = headline(rv, r)
    // DC COH 03: the sentence leads with the tile's measure (expected over the
    // year); the feeder bound follows as hours the study did not resolve (GK A 51).
    expect(text).toBe('Reliability goal not decided: about 15.0 h/yr of shortfall expected, under the 25 h/yr goal. '
      + 'The IT bus, behind the Site transformer, could add up to 43.8 h/yr that the study did not resolve, '
      + 'not counting its own backup. A second feeder, or a more reliable one, would settle it.')
    expect(text).not.toMatch(/straddles|simulation runs|it_bus/)
  })

  it('a feeder-held verdict with no expected shortfall says so before the bound (DC COH 03)', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0.01, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['a', 'b'], bound_h_per_year: 2 }], chained: [] } })
    expect(headline(rv, report())).toMatch(
      /^Reliability goal not decided: no shortfall expected, under the 3 h\/yr goal\. The IT bus, behind the A and the B, could add up to 2\.0 h\/yr that the study did not resolve/)
  })

  it('a feeder-held verdict without an expected figure opens with the bound alone', () => {
    const rv = review({ verdict: 'inconclusive', target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['f'], bound_h_per_year: 5 }], chained: [] } })
    expect(headline(rv, report())).toMatch(/^Reliability goal not decided\. The IT bus, behind the F, could add up to 5\.0 h\/yr that the study did not resolve/)
  })

  it('two feeders without data: one plural sentence, never a split possessive', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['crit'], feeders: ['fa', 'fb'], no_data: ['fa', 'fb'],
        bound_h_per_year: 8760 }], chained: [] } })
    expect(headline(rv, report())).toMatch(/\. The outage rates of the Fa and the Fb are not known, so they are taken as always out\. Outage data for them, /)
  })

  it('a pocket without a recorded bound gives no number, never "up to 0.0 h/yr" (GK A 52 N1)', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0.6, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['f'], bound_h_per_year: 5 },
        { buses: ['b2'], feeders: ['g'] }], chained: [] } } as never)
    const text = headline(rv, report())
    expect(text).toMatch(/The IT bus and the B2, behind the F and the G, could add hours that the study did not resolve/)
    expect(text).not.toMatch(/0\.0 h\/yr|up to/)
  })

  it('two pockets with their bounds: "their own backup" (GK B 94)', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0.6, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['f'], bound_h_per_year: 2 },
        { buses: ['b2'], feeders: ['g'], bound_h_per_year: 3 }], chained: [] } })
    expect(headline(rv, report())).toMatch(/could add up to 5\.0 h\/yr that the study did not resolve, not counting their own backup\. A second feeder/)
  })

  it('under or over is read on the figure as shown', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 3.04, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['f'], bound_h_per_year: 5 }], chained: [] } })
    expect(headline(rv, report())).toMatch(/^Reliability goal not decided: about 3\.0 h\/yr of shortfall expected, under the 3 h\/yr goal\. /)
  })

  it('an expected figure over the goal says over, not under', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 4, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['f'], bound_h_per_year: 5 }], chained: [] } })
    expect(headline(rv, report())).toMatch(/^Reliability goal not decided: about 4\.0 h\/yr of shortfall expected, over the 3 h\/yr goal\. /)
  })

  it('a bound held by a feeder without outage data asks for its data (GK R2)', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 0, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['crit'], feeders: ['crit_feeder'], no_data: ['crit_feeder'],
        bound_h_per_year: 8760 }], chained: [] } })
    const text = headline(rv, report())
    // UX 2 (4): cause first, no bracket, three sentences.
    expect(text).toBe('Reliability goal not decided: no shortfall expected, under the 3 h/yr goal. '
      + 'The Crit, behind the Crit feeder, could add up to 8760.0 h/yr that the study did not resolve. '
      + 'The Crit feeder\'s outage rate is not known, so it is taken as always out. '
      + 'Outage data for the Crit feeder, a second feeder, or a more reliable one would settle it.')
  })

  it('inconclusive held by a chained feeder says it cannot be bounded', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 1, target_lole_h: 3,
      feeder_bound: { pockets: [], chained: ['crit_feeder'] } })
    expect(headline(rv, report())).toMatch(/^Reliability goal not decided: about 1\.0 h\/yr of shortfall expected, under the 3 h\/yr goal\. The Crit feeder reaches .* cannot bound\. A feeder straight from a supplied bus would settle it\.$/)
  })

  it('inconclusive held by feeders that can fail together says so, not a chain', () => {
    const rv = review({ verdict: 'inconclusive', mc_lole_h_per_year: 1, target_lole_h: 3,
      feeder_bound: { pockets: [], chained: ['fa', 'fb'], unbounded: ['fa and fb can fail together'] } })
    expect(headline(rv, report())).toBe(
      'Reliability goal not decided: about 1.0 h/yr of shortfall expected, under the 3 h/yr goal. fa and fb can fail together.')
    const both = review({ verdict: 'inconclusive', mc_lole_h_per_year: 1, target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['crit'], feeders: ['f'], bound_h_per_year: 9, no_data: [] }], chained: [], unbounded: ['fa and fb can fail together'] } })
    expect(headline(both, report())).toMatch(/would settle it\. fa and fb can fail together\.$/)
  })

  it('names a plant that counts as one unit because no unit size was entered', () => {
    const one_unit = ', if the 40 MW of “gas” are one unit (assumed)'
    expect(headline(review({ verdict: 'pass', mc_lole_h_per_year: 0.44, target_lole_h: 3, one_unit }), report()))
      .toBe(`Reliability goal reached${one_unit}: about 0.4 h/yr of shortfall, under the 3 h/yr goal.`)
    expect(headline(review({ verdict: 'fail', mc_lole_h_per_year: 5, target_lole_h: 3, one_unit }), report()))
      .toContain(`Reliability goal not reached${one_unit}: about 5.0 h/yr`)
    const assumed_ranges = { text: 'Reliability goal reached even in the bad case.', figure: '1 h a year in the bad case', notes: [] }
    expect(headline(review({ verdict: 'pass', target_lole_h: 3, one_unit, assumed_ranges }), report()))
      .toBe(`Reliability goal reached even in the bad case. Shortfall: 1 h a year in the bad case, for a goal of 3 h a year${one_unit}.`)
  })

  it('puts the assumed unit size after "Reliability goal not decided" in the study\'s own sentence of a staged plan', () => {
    const one_unit = ', if the 40 MW of “gas” are one unit (assumed)'
    const undecided = 'Reliability goal not decided: in the 2035 period, after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.'
    expect(headline(review({ verdict: 'inconclusive', mc_lole_h_per_year: 1, target_lole_h: 3, one_unit }), report(cert({ undecided }))))
      .toBe(`Reliability goal not decided${one_unit}: in the 2035 period, after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.`)
  })
  it('names the assumed unit size in an undecided verdict too, whatever leaves it open', () => {
    const one_unit = ', if the 40 MW of “gas” are one unit (assumed)'
    const undecided = { verdict: 'inconclusive', mc_lole_h_per_year: 1, target_lole_h: 3, one_unit }
    const start = `Reliability goal not decided${one_unit}`
    expect(headline(review({ ...undecided, rare_outages_held: { text: 'one outage is too rare.', names: [], draws_needed: null } }), report()))
      .toBe(`${start}: one outage is too rare.`)
    expect(headline(review({ ...undecided, feeder_bound: { pockets: [], chained: ['fa'], unbounded: ['fa can fail'] } }), report()))
      .toContain(`${start}: about 1.0 h/yr`)
    const no_failure_data = 'Reliability goal not decided. The goal is reached if “grid” never fails.'
    expect(headline(review({ ...undecided, no_failure_data, no_failure_data_holds: true }), report()))
      .toBe(`${start}. The goal is reached if “grid” never fails.`)
    const saved = 'Reliability goal not decided. The goal is reached if “grid” never fails.'
    expect(headline(review({ ...undecided, no_failure_data: saved, no_failure_data_holds: true }), report()))
      .toBe(`Reliability goal not decided${one_unit}. The goal is reached if “grid” never fails.`)
  })

  it('pass: one decimal, under the goal', () => {
    expect(headline(review({ verdict: 'pass', mc_lole_h_per_year: 0.44, target_lole_h: 3 }), report()))
      .toBe('Reliability goal reached: about 0.4 h/yr of shortfall, under the 3 h/yr goal.')
  })

  it('a computed zero says no shortfall, never "about 0.0 h/yr" (UX audit M7)', () => {
    expect(headline(review({ verdict: 'pass', mc_lole_h_per_year: 0, target_lole_h: 3 }), report()))
      .toBe('Reliability goal reached: no shortfall expected, under the 3 h/yr goal.')
    expect(headline(review({ verdict: 'pass', mc_lole_h_per_year: 0.04, target_lole_h: 3 }), report()))
      .toBe('Reliability goal reached: no shortfall expected, under the 3 h/yr goal.')
    expect(headline(review({ verdict: null, mc_lole_h_per_year: 0, target_lole_h: null }), report()))
      .toBe('No reliability goal set: the study expects no shortfall. Set a goal to get a verdict.')
  })

  it('no target: the study reports the shortfall and asks for a goal', () => {
    expect(headline(review({ verdict: null, mc_lole_h_per_year: 1.25, target_lole_h: null }), report()))
      .toBe('No reliability goal set: the study reports 1.3 h/yr of shortfall. Set a goal to get a verdict.')
  })

  it('not established: the reliability check note, verbatim', () => {
    const r = report({ completeness: { certification: 'not_established' },
      sections: { certification: { status: 'not_established', note: 'no hub-side buses behind the boundary' } } })
    expect(headline(review({ verdict: null, mc_lole_h_per_year: null, target_lole_h: 3 }), r))
      .toBe('Reliability goal not decided: no hub-side buses behind the boundary')
  })

  it('MC not run with a goal: a plain reason instead of an empty note', () => {
    expect(headline(review({ verdict: null, mc_lole_h_per_year: null, target_lole_h: 3 }), report()))
      .toBe('Reliability goal not decided: the reliability check was not part of this run.')
  })

  it('no goal and no shortfall number (decided at P24-FE): ask for a goal, not the engine note', () => {
    const r = report({ completeness: { certification: 'skipped' },
      sections: { certification: { status: 'skipped', note: 'no LOLE target — reliability check not requested' } } })
    expect(headline(review({ verdict: null, mc_lole_h_per_year: null, target_lole_h: null }), r))
      .toBe('No reliability goal set for this site, so the study gave no verdict: set an allowed shortfall in section 8, Scenarios & optimisation, to get one.')
  })

  it('reads the report when the review summary lacks the shortfall (mc_lole_h)', () => {
    expect(headline(review({ verdict: 'pass', target_lole_h: 3 }), report({ mc_lole_h: 1.04 })))
      .toBe('Reliability goal reached: about 1.0 h/yr of shortfall, under the 3 h/yr goal.')
  })
})

describe('headline: the goal depends on how full the storage starts', () => {
  it('gives the reason and never offers more runs', () => {
    const undecided_by_start = 'with empty storage at the start the goal is missed, with full storage it is met, and the repair time of “big” is too long to tell which is right'
    const s = { verdict: 'inconclusive', mc_lole_h_per_year: 4, target_lole_h: 3, undecided_by_start }
    expect(headline(review(s), report())).toBe(`Reliability goal not decided: ${undecided_by_start}.`)
    const worst_stage = { period: '2035', years: 10, lole_h_per_year: 4, lole_ci_h_per_year: [1, 5] as [number, number], verdict: 'inconclusive' }
    expect(headline(review({ ...s, worst_stage }), report())).toBe(`Reliability goal not decided in the 2035 period: ${undecided_by_start}.`)
  })
})

describe('headline: only one of the two battery results meets the goal', () => {
  const over = { verdict: 'inconclusive', mc_lole_h_per_year: 475.7, target_lole_h: 350, undecided_by_battery: true }
  it('names both results and never offers more runs', () => {
    const said = headline(review({ ...over, batteries: { uses: [], notes: [], beside: { id: 'battery_help', lole_hours: 9, lole_h_per_year: 249 } } }), report())
    expect(said).toBe("Reliability goal not decided: only one of the two results, with and without the batteries' help, meets your 350 h/yr goal (about 249.0 and 475.7 h/yr of shortfall). More draws would not settle it.")
    expect(headline(review(over), report())).toMatch(/meets your 350 h\/yr goal\. More draws would not settle it\.$/)
  })
  it('gives both figures of the period a staged plan is judged on', () => {
    const worst_stage = { period: '2035', years: 10, lole_h_per_year: 400, lole_ci_h_per_year: [380, 420] as [number, number], verdict: 'inconclusive' }
    const beside = { id: 'battery_help' as const, lole_hours: 3000, lole_h_per_year: 200, by_period: { 2035: { lole_hours: 3000 } } }
    expect(headline(review({ ...over, worst_stage, batteries: { uses: [], notes: [], beside } }), report()))
      .toContain('meets your 350 h/yr goal in the 2035 period (about 300.0 and 400.0 h/yr of shortfall)')
  })
})

describe('riskName (UX S6, G1)', () => {
  it('a component id in plain words', () => {
    expect(riskName('grid_import')).toBe('Grid import')
    expect(riskName('genset_1')).toBe('Genset 1')
  })
  it('a common-mode outage names its links', () => {
    expect(riskName('common_mode:grid_import,site_transformer'))
      .toBe('Grid import and Site transformer failing together')
  })
  it('a name a person typed is kept', () => {
    expect(riskName('Main feeder')).toBe('Main feeder')
  })
})

describe('headline and Expert share one set of verdict words (EXPERT-GUIDED-1)', () => {
  it.each([['pass', 'Reliability goal reached:'], ['fail', 'Reliability goal not reached:'], ['inconclusive', 'Reliability goal not decided:']])(
    '%s opens with "%s"', (verdict, words) => {
      const r = report({ ...cert({ verdict, target_lole_h: 3, lole_h_per_year: 4, lole_ci: [2, 6] }),
        mc_lole_h: 4 })
      expect(headline(review({ verdict, mc_lole_h_per_year: 4, target_lole_h: 3 }), r)
        .startsWith(words)).toBe(true)
    })
})

// The workbook's About "Verdict" row is the lead of this sentence (backend verdict_line.py); both
// tests read the same cases, so the two cannot drift (template-e2e 46).
describe('headline opens with the workbook verdict line', () => {
  it.each(verdictLines)('$lead', ({ summary, lead }) => {
    expect(headline(review(summary as OkReview['summary']), report()).startsWith(lead)).toBe(true)
  })
})
