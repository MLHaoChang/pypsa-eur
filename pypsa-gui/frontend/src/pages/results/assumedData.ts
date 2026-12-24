import type { EhAssumedRanges } from '../../api/simulation'

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const field = (v: unknown, k: string): unknown => (v && typeof v === 'object' ? (v as Record<string, unknown>)[k] : undefined)

/** The shortfall of both cases, for a figure to show; `bad` is null where no bad case
 *  is published or entered. Null without assumed failure data. */
export interface AssumedCases { good: number; bad: number | null; verdict: string | null }
export function assumedCases(said: EhAssumedRanges | null | undefined, verdict: string | null | undefined): AssumedCases | null {
  const good = said?.good_h_per_year
  const bad = said?.bad_h_per_year
  if (typeof good !== 'number') return null
  if (typeof bad === 'number') return { good, bad, verdict: verdict ?? null }
  // A reached goal always has a bad case: without one it cannot be read, and the single figure stands.
  return verdict === 'pass' ? null : { good, bad: null, verdict: verdict ?? null }
}
/** The case the verdict goes by: the bad one when the goal is reached, the good one when it is missed, none when undecided. */
export function decidingCase(c: AssumedCases): number | null {
  return c.verdict === 'pass' ? c.bad : c.verdict === 'fail' ? c.good : null
}

/** The sentences of a stored certification on assumed and missing failure data. A study can come from an imported
 *  project, so only what is text is read. */
export function readAssumedData(payload: Record<string, unknown> | null | undefined): {
  said: EhAssumedRanges | null; noData: string | null
  /** Supply without failure data holds back a reached goal: the verdict in words, in place of `noData`. */
  holds: string | null
  /** That verdict in short, where only an unanswered question holds the goal back. */
  reachedIf: string | null
  /** What the hours leave out whatever the verdict. */
  notCounted: string[]
} {
  const raw = payload?.assumed_ranges
  const notes = field(raw, 'notes')
  const figure = text(field(raw, 'figure'))
  const missing = text(field(payload?.no_failure_data, 'text'))
  const holds = field(payload?.no_failure_data, 'holds') === true
  return {
    said: figure === null ? null : {
      text: text(field(raw, 'text')), figure, notes: Array.isArray(notes) ? notes.filter(x => text(x) !== null) : [],
    },
    noData: holds ? null : missing,
    holds: holds ? missing : null,
    reachedIf: holds ? text(field(payload?.no_failure_data, 'reached_if')) : null,
    notCounted: Array.isArray(payload?.not_counted) ? payload.not_counted.filter((x): x is string => text(x) !== null) : [],
  }
}
