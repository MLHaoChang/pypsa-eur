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

type SearchRow = { solve_status: string | null; condition?: string | null; presolve_off?: boolean }

/** A search row's solve cell. `next` is the row below it. */
export function rowSolveWords(row: SearchRow, next?: SearchRow): string {
  const { solve_status: status, condition } = row
  if (condition === 'infeasible_or_unbounded') {
    // The solver did not say which: never "no plan meets this".
    return `no result: infeasible or unbounded${next?.presolve_off && !row.presolve_off ? ', solved again below' : ''}`
  }
  const stop = stopWords(condition)
  if (stop) return `no result: ${stop}`
  return `${status ?? ''}${condition && condition !== status ? ` (${condition})` : ''}`
}

/** A search row's note: a value solved twice, or a plan that did not change. */
export function rowNote(row: { presolve_off?: boolean; plateau: boolean }): string {
  return [
    row.presolve_off ? 'Solved again, because the first answer did not say whether a plan exists' : '',
    row.plateau ? 'plateau (metrics reused)' : '',
  ].filter(Boolean).join('; ')
}

/** The tooltip of a value solved twice: what the second solve did differently. */
export const SOLVED_AGAIN_HINT = 'The second solve ran without the solver\'s presolve step.'
