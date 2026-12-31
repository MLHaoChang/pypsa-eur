// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// E4-11: a goal in h/yr holds in every period of a staged plan. The verdict comes from the worst period, so the
// figures beside a verdict are that period's, never the average over all years.
import type { BatteryResult, EhReferenceDesignReport, EhStage } from '../api/simulation'

/** The words the server stores for a period (`lole_verdict._RANK`). */
const VERDICTS = ['pass', 'not_confident', 'inconclusive', 'miss', 'fail']
/** Python's `str.isprintable`, without the empty text. */
const PRINTABLE = /^(?:[^\p{C}\p{Z}]| )+$/u
const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

function readable(s: unknown): s is EhStage {
  if (!s || typeof s !== 'object') return false
  const {
    period, years, lole_h_per_year: hours, lole_ci_h_per_year: ci, verdict, critical_pocket_bound_h_per_year: bound,
    resolution_floor_h_per_year: floor,
  } = s as Partial<Record<keyof EhStage | 'critical_pocket_bound_h_per_year' | 'resolution_floor_h_per_year', unknown>>
  return typeof period === 'string' && PRINTABLE.test(period) && period.length <= 40 && isNumber(years) && years > 0
    && isNumber(hours) && hours >= 0 && Array.isArray(ci) && ci.length === 2 && isNumber(ci[0])
    // Only a period that does not reach the goal has a range without an upper end (E4-32).
    && (isNumber(ci[1]) ? ci[0] <= ci[1] : ci[1] === null && verdict != null && verdict !== 'pass')
    && (verdict == null || VERDICTS.includes(verdict as string))
    && [bound, floor].every(v => v == null || (isNumber(v) && v >= 0))
}

/** The periods of a stored study: [] with one period, null when any of them cannot be read. A study travels with an
 *  exported project, so its fields can hold anything; nothing is judged on the periods that are left. */
export function readStages(stages: unknown, worst: unknown): { stages: EhStage[]; worst: EhStage | null } | null {
  if (stages == null && worst == null) return { stages: [], worst: null }
  if (!Array.isArray(stages) || !stages.every(readable) || !worst || typeof worst !== 'object') return null
  if (new Set(stages.map(s => s.period)).size < stages.length) return null
  const named = stages.find(s => s.period === (worst as Partial<EhStage>).period)
  return named ? { stages, worst: named } : null
}

/** What the pages say when a period of a stored study cannot be read (the server's `STAGES_UNREADABLE`). */
export const STAGES_UNREADABLE = "The study's periods cannot be read. Run the reliability study again."

/** The study's average over the plan, or null when its periods cannot be read: the average alone could look like a goal
 *  that is met. */
export function averageLole(report: EhReferenceDesignReport | null | undefined): number | null {
  const p = report?.sections?.certification?.payload
  return p && !readStages(p.stages, p.worst_stage) ? null : report?.mc_lole_h ?? null
}

/** The hours per year a verdict is about: the worst period's, or the plan's when it has one period. */
export function judgedLole(
  worst: EhStage | null | undefined, average: number | null | undefined,
): number | null {
  return worst?.lole_h_per_year ?? average ?? null
}

/** " in the 2035 period", or nothing for a plan with one period. */
export const inPeriod = (worst: EhStage | null | undefined): string =>
  worst ? ` in the ${worst.period} period` : ''

/** The yearly shortfall of a study's result the other way (BATTERY-RELIEF-2), of the period its verdict is about where
 *  the plan has several; null without one. */
export function besideLole(batteries: BatteryResult | null | undefined, worst: EhStage | null | undefined): number | null {
  const beside = batteries?.beside
  const hours = worst ? beside?.by_period?.[worst.period]?.lole_hours : undefined
  const perYear = worst ? (typeof hours === 'number' ? hours / worst.years : null) : beside?.lole_h_per_year
  return typeof perYear === 'number' && Number.isFinite(perYear) ? perYear : null
}
