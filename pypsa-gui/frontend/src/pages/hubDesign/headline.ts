// The Results card's one-sentence verdict (guided-mode spec §5.5). The
// numbers are the review's — `summary` / `findings[*].evidence`, read by
// `review_report` from the report — and the report's own `mc_lole_h`; nothing
// is re-computed here, only rounded for reading.
import type { EhFeederBound, EhReferenceDesignReport, EhReview } from '../../api/simulation'
import { averageLole, besideLole, inPeriod, judgedLole } from '../../utils/stageGoal'
import { certificationHeadline, certificationPayload, fmeaTopRows } from '../results/EhReferenceDesignPanel'
import { countsPartSteps } from '../results/StepClockNote'
import { displayName } from '../../utils/displayName'
import { plainIds } from './plainWords'
import { verdictWord } from './verdictWords'
import { sectionMeta } from '../../layout/flowSections'
import { MAX_STUDY_DRAWS } from '../../hooks/useReliabilityGoal'

type OkReview = Extract<EhReview, { status: 'ok' }>

const num = (v: unknown): number | null =>
  typeof v === 'number' && Number.isFinite(v) ? v : null

/** Python's `{:g}`: up to six significant digits, no trailing zeros. */
const g = (v: number): string => String(Number(v.toPrecision(6)))

/** The per-year interval: the report's certification block converts the
 *  horizon interval exactly as the Expert panel does; without a report the
 *  finding's evidence is converted by its own horizon. */
export function interval(review: OkReview, report: EhReferenceDesignReport | null): [number, number] | null {
  const ci = report ? certificationHeadline(report)?.ci ?? null : null
  if (ci && ci[1] !== null) return [ci[0], ci[1]]
  for (const f of review.findings ?? []) {
    const raw = f.evidence?.lole_ci_per_horizon
    const years = num(f.evidence?.horizon_years) ?? 1
    if (years > 0 && Array.isArray(raw) && num(raw[0]) != null && num(raw[1]) != null) {
      return [(raw[0] as number) / years, (raw[1] as number) / years]
    }
  }
  return null
}

/** A ranked risk's name in plain words (UX S6, G1): a component id through
 *  displayName; a common-mode row (`common_mode:a,b`) as its links failing
 *  together. */
export function riskName(name: string): string {
  const cm = /^common_mode:(.+)$/.exec(name)
  if (cm) return `${cm[1].split(',').map(displayName).join(' and ')} failing together`
  return displayName(name)
}

function topRisk(report: EhReferenceDesignReport | null): string {
  const row = report ? fmeaTopRows(report)[0] : undefined
  return row ? riskName(String(row.name || row.mode_id)) : "the plan's energy limit"
}

/** Three significant digits, as the study start's refusal words the step. */
const g3 = (v: number): string => String(Number(v.toPrecision(3)))

const draws = (k: number): string => `${k} draw${k === 1 ? '' : 's'}`

/** The below-floor sentence (template-e2e 21), or null when the report does
 *  not say the goal is under the resolution floor. */
function belowFloor(report: EhReferenceDesignReport | null, target: number): string | null {
  const p = report ? certificationPayload(report) : null
  if (p?.below_floor !== true) return null
  const worst = p.worst_stage
  const floor = num(worst ? worst.resolution_floor_h_per_year : p.resolution_floor_h)
  const n = num(p.n_samples)
  const years = worst ? 1 : num(p.horizon_years) ?? 1
  if (floor == null || n == null || !(years > 0)) return null
  const goal = sectionMeta('scenarios')
  const where = `section ${goal.number}, ${goal.label}`
  const need = num(p.min_draws)
  const seen = `with ${draws(n)}, ${!countsPartSteps(p.clock) ? 'the smallest shortfall it can show is'
    : `one full time step without supply ${need == null ? 'counts' : 'already counts'} as`} ${g3(floor / years)} h/yr`
  if (need != null && need > MAX_STUDY_DRAWS)
    return `${verdictWord('inconclusive')}: ${seen}, more than your ${g(target)} h/yr goal, and even ${MAX_STUDY_DRAWS.toLocaleString('en-GB')} draws (the most there are) could not decide it. Allow more shortfall (${where}) to decide it.`
  return need != null
    ? `${verdictWord('inconclusive')}: ${seen}, more than your ${g(target)} h/yr goal. Run the study again: it now draws outages until the goal is decided.`
    : `${verdictWord('inconclusive')}: ${seen}, and a ${g(target)} h/yr goal allows none. Allow some shortfall (${where}) to decide it.`
}

/** Asset names with "the" before each; the names are the user's own, so
 *  their case is kept (UX 46). */
const withThe = (ids: string[]): string => ids.map((x) => `the ${displayName(x)}`).join(' and ')
const capitalised = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)

/** DC COH 03: a verdict held by a feeder bound leads with the measure the
 *  tile shows (expected over the year), rounded as it is read; the bound
 *  follows as what it is, hours of that expectation the study did not
 *  resolve (GK A 51), in short sentences (UX 46). */
function feederHeld(fb: EhFeederBound, lole: number | null, target: number, where: string): string {
  const shown = lole == null ? null : Number(lole.toFixed(1))
  const expectedClause = lole == null || shown == null ? `${verdictWord('inconclusive')}.`
    : `${verdictWord('inconclusive')}: ${lole < 0.05 ? 'no shortfall expected'
      : `about ${lole.toFixed(1)} h/yr of shortfall expected`}, ${shown <= target ? 'under' : 'over'} the ${g(target)} h/yr goal${where}.`
  const pk = fb.pockets ?? []
  const unbounded = (fb.unbounded ?? []).map((x) => ` ${plainIds(x)}.`).join('')
  if (!pk.length && unbounded) return `${expectedClause}${unbounded}`
  if (!pk.length) {
    return `${expectedClause} ${capitalised(withThe(fb.chained ?? []))} reaches a must-stay-on bus only through a bus with no supply of its own, which this check cannot bound. A feeder straight from a supplied bus would settle it.`
  }
  const buses = withThe(pk.flatMap((p) => p.buses))
  const feeders = withThe(pk.flatMap((p) => p.feeders))
  // A pocket with no recorded bound has no number: never "up to 0.0 h/yr" (GK A 52 N1).
  const bounds = pk.map((p) => num(p.bound_h_per_year))
  const amount = bounds.every((b) => b != null)
    ? `up to ${bounds.reduce((a: number, b) => a + (b ?? 0), 0).toFixed(1)} h/yr` : 'hours'
  const unresolved = `${expectedClause} ${capitalised(buses)}, behind ${feeders}, could add ${amount} that the study did not resolve`
  // GK R2: a feeder without outage data is taken as always out; its data
  // is the first thing that would settle it.
  const unread = [...new Set(pk.flatMap((p) => p.no_data ?? []))]
  if (unread.length === 1) {
    return `${unresolved}. ${capitalised(withThe(unread))}'s outage rate is not known, so it is taken as always out. Outage data for ${withThe(unread)}, a second feeder, or a more reliable one would settle it.${unbounded}`
  }
  if (unread.length > 1) {
    return `${unresolved}. The outage rates of ${withThe(unread)} are not known, so they are taken as always out. Outage data for them, a second feeder, or a more reliable one would settle it.${unbounded}`
  }
  return `${unresolved}, not counting ${pk.length > 1 ? 'their' : 'its'} own backup. A second feeder, or a more reliable one, would settle it.${unbounded}`
}

/** The Results card's sentence. What it assumes about the size of a plant's units stands right after the verdict. */
export function headline(review: OkReview, report: EhReferenceDesignReport | null): string {
  const text = sentence(review, report)
  const undecided = verdictWord('inconclusive')
  const oneUnit = review.summary?.one_unit ?? ''
  // A study saved before the marks were renamed still opens with "Not decided".
  const opening = [undecided, 'Not decided'].find((w) => text.startsWith(w))
  return oneUnit && !text.includes(oneUnit) && opening
    ? `${opening}${oneUnit}${text.slice(opening.length)}` : text
}

function sentence(review: OkReview, report: EhReferenceDesignReport | null): string {
  const s = review.summary ?? {}
  const verdict = typeof s.verdict === 'string' ? s.verdict : null
  const lole = num(judgedLole(s.worst_stage, s.mc_lole_h_per_year ?? averageLole(report)))
  const where = inPeriod(s.worst_stage)
  const most = where && `${where}, the highest`
  const target = num(s.target_lole_h)

  // Supply without failure data holds back a reached goal: the study's own sentence, before every other cause.
  if (s.no_failure_data_holds === true && s.no_failure_data) return s.no_failure_data
  // Assumed failure data: the study's own sentence names the case that decides, and what it rests on.
  const assumed = s.assumed_ranges
  const oneUnit = s.one_unit ?? ''
  if (assumed?.text) return `${assumed.text} Shortfall: ${assumed.figure}${target != null ? `, for a goal of ${g(target)} h a year` : ''}${oneUnit}.`

  if (verdict === 'fail' && lole != null && target != null) {
    const order = report ? certificationPayload(report)?.store_order : null
    return `${verdictWord('fail')}${oneUnit}: about ${lole.toFixed(1)} h/yr of shortfall${where} vs a ${g(target)} h/yr goal, driven by ${topRisk(report)}${typeof order === 'string' ? `. This is ${order}.` : ''}`
  }
  // E6-04: a critical load below the IT load can show a miss, not a pass.
  if (verdict === 'inconclusive' && s.critical_load_note) {
    return `${verdictWord('inconclusive')}. ${s.critical_load_note} Correct it in the Data centre card, then run the study again.`
  }
  // GK A F6': a pass held back by a must-stay-on bus behind one feeder is
  // not a sampling question; more runs would not settle it.
  const fb = s.feeder_bound
  if (verdict === 'inconclusive' && fb && target != null) return feederHeld(fb, lole, target, where)
  // An outage too rare for the runs: the study's own sentence says what it may add and whether more runs help.
  if (verdict === 'inconclusive' && s.rare_outages_held) return `${verdictWord('inconclusive')}: ${s.rare_outages_held.text}`
  // The repair time settles it, not more runs.
  if (verdict === 'inconclusive' && s.undecided_by_start) return `${verdictWord('inconclusive')}${where}: ${s.undecided_by_start}.`
  // The connection's data settles it, not more runs (BATTERY-RELIEF-2).
  if (verdict === 'inconclusive' && s.undecided_by_battery && target != null) {
    const other = besideLole(s.batteries, s.worst_stage)
    const both = "of the two results, with and without the batteries' help,"
    return lole != null && other != null
      ? `${verdictWord('inconclusive')}: only one ${both} meets your ${g(target)} h/yr goal${where} (about ${other.toFixed(1)} and ${lole.toFixed(1)} h/yr of shortfall). More draws would not settle it.`
      : `${verdictWord('inconclusive')}: only one ${both} meets your ${g(target)} h/yr goal${where}. More draws would not settle it.`
  }
  // E4-32: the study's own sentence says why it stayed undecided and what to do.
  const undecided = verdict === 'inconclusive' && report ? certificationPayload(report)?.undecided : null
  if (typeof undecided === 'string') return undecided
  // template-e2e 21: a goal under the smallest shortfall the run can show is
  // not a straddle; more runs settle it only up to the stated count.
  const floorLine = verdict === 'inconclusive' && target != null ? belowFloor(report, target) : null
  if (floorLine) return floorLine
  if (verdict === 'inconclusive' && target != null) {
    const ci = interval(review, report)
    if (ci) {
      return `${verdictWord('inconclusive')}: the shortfall estimate${where} (${ci[0].toFixed(1)}–${ci[1].toFixed(1)} h/yr) straddles the ${g(target)} h/yr goal. Run the study again: it now draws outages until the goal is decided.`
    }
  }
  if (verdict === 'pass' && lole != null && target != null) {
    // A computed zero (below the one-decimal rounding) says so (UX audit M7).
    return lole < 0.05 ? `${verdictWord('pass')}${oneUnit}: no shortfall expected${where && ' in any period'}, under the ${g(target)} h/yr goal.`
      : where ? `${verdictWord('pass')}${oneUnit}: the goal of ${g(target)} h/yr is met in every period. The highest shortfall is about ${lole.toFixed(1)} h/yr,${where}.`
      : `${verdictWord('pass')}${oneUnit}: about ${lole.toFixed(1)} h/yr of shortfall, under the ${g(target)} h/yr goal.`
  }
  if (lole != null && target == null) {
    return lole < 0.05 ? 'No reliability goal set: the study expects no shortfall. Set a goal to get a verdict.'
      : `No reliability goal set: the study reports ${lole.toFixed(1)} h/yr of shortfall${most}. Set a goal to get a verdict.`
  }
  // No goal and no shortfall number (decided at P24-FE, spec §5.5): the
  // engine's note ("no LOLE target …") would be jargon; ask for a goal.
  if (lole == null && target == null) {
    // The goal lives in the Scenarios section; name it from the flow's own
    // numbering so the sentence never points at a stale step (walkthrough 05a).
    const goal = sectionMeta('scenarios')
    return `No reliability goal set for this site, so the study gave no verdict: set an allowed shortfall in section ${goal.number}, ${goal.label}, to get one.`
  }
  const note = report?.sections?.certification?.note
  return `${verdictWord('inconclusive')}: ${
    note ? String(note) : 'the reliability check was not part of this run.'}`
}
