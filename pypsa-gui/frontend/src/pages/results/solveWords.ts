// The solve's outcome in the words of a chart's source line (chart theme,
// ui-modern 02): plain words, no solver terms (#1194).
import { REFERENCE_CONDITION_WORDS } from './OperationalGap'

/** The solve conditions that mean success (backend `failure_taxonomy._SUCCESS_CONDITIONS`, plus the AC power flow's own). */
// A run whose AC power flow also converged reports its own success condition.
const SOLVED_CONDITIONS = new Set(['optimal', 'ok', 'lopf+ac_pf_ok', 'ac_pf_ok'])

/**
 * The optimisation's own condition is the part before ";": a later stage's
 * failure ("optimal; ac_pf_failed: …") does not unsolve the dispatch drawn.
 * What follows ":" or "(" says how many windows stopped, or the gap.
 */
export function solveWords(condition: string | null | undefined): string {
  const own = condition?.split(/[;:(]/)[0].trim()
  if (own && SOLVED_CONDITIONS.has(own)) return 'solved'
  return (own && REFERENCE_CONDITION_WORDS[own]) || 'did not solve'
}

const LIMITS = ['time_limit', 'iteration_limit', 'terminated_by_limit']

/**
 * A solve that a limit stopped, in plain words with the gap where the solver
 * gave one. HiGHS measures the gap on this plan's own cost, so the optimum costs
 * at most that share less. Null for any other ending.
 */
export function stopWords(condition: string | null | undefined): string | null {
  const limit = LIMITS.find(l => condition?.includes(l))
  if (!limit) return null
  const gap = Number(/\(gap ([^)]+)\)/.exec(condition ?? '')?.[1] ?? NaN)
  // A gap of 100 % or more says nothing about the cost.
  const at = gap > 0 && gap < 1
    ? `, and the cheapest plan may cost up to ${Number((100 * gap).toPrecision(2))} % less than the one it had found` : ''
  return `${REFERENCE_CONDITION_WORDS[limit]}${at}`
}

/** A search row's solve cell. */
export function rowSolveWords(status: string | null, condition: string | null | undefined): string {
  const stop = stopWords(condition)
  if (stop) return `no result: ${stop}`
  return `${status ?? ''}${condition && condition !== status ? ` (${condition})` : ''}`
}
