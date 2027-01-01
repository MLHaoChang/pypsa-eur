import type { EhAssumedRanges } from '../../api/simulation'

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const field = (v: unknown, k: string): unknown => (v && typeof v === 'object' ? (v as Record<string, unknown>)[k] : undefined)

/** The shortfall of both cases, for a figure to show; `bad` is null where no bad case
 *  is published or entered. Null without assumed failure data. */
export interface AssumedCases {
  good: number; bad: number | null; verdict: string | null
  /** The figure to show when it is neither case's: the average of a plant's joint failures (E4-56). */
  average?: number
  /** Whether the two cases differ in assumed failure data too, not only in how often units fail together. */
  failureData?: boolean
  /** Both cases miss the goal, in these two periods: the good case's first. */
  missedIn?: [string, string]
}
export function assumedCases(said: EhAssumedRanges | null | undefined, verdict: string | null | undefined): AssumedCases | null {
  const good = said?.good_h_per_year
  const bad = said?.bad_h_per_year
  if (typeof good !== 'number') return null
  const average = typeof said?.average_h_per_year === 'number' ? { average: said.average_h_per_year, failureData: said.failure_data === true } : {}
  if (typeof bad === 'number') {
    return { good, bad, verdict: verdict ?? null, ...average,
      ...(said?.good_period && said.period ? { missedIn: [said.good_period, said.period] as [string, string] } : {}) }
  }
  // A reached goal always has a bad case: without one it cannot be read, and the single figure stands.
  return verdict === 'pass' ? null : { good, bad: null, verdict: verdict ?? null, ...average }
}
/** The case the verdict goes by: the bad one when the goal is reached, the good one when it is missed, none when undecided. */
export function decidingCase(c: AssumedCases): number | null {
  return c.verdict === 'pass' ? c.bad : c.verdict === 'fail' ? c.good : null
}

/** The server's line on whose hours the list of periods shows; null without assumed failure data. */
export function stagesNote(payload: unknown): string | null {
  return text(field(field(payload, 'assumed_ranges'), 'stages_note'))
}

/** The sentences of a stored certification on assumed and missing failure data. A study can come from an imported
 *  project, so only what is text is read. */
export function readAssumedData(payload: Record<string, unknown> | null | undefined): {
  said: EhAssumedRanges | null; noData: string | null
  /** Supply without failure data holds back a reached goal: the verdict in words, in place of `noData`. */
  holds: string | null
  /** What the hours leave out whatever the verdict. */
  notCounted: string[]
  /** Branches that loads depend on without a second way (E4-13). */
  feeds: string | null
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
    notCounted: Array.isArray(payload?.not_counted) ? payload.not_counted.filter((x): x is string => text(x) !== null) : [],
    feeds: text(payload?.feeds_note),
  }
}
