import type { EhAssumedRanges } from '../../api/simulation'

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const field = (v: unknown, k: string): unknown => (v && typeof v === 'object' ? (v as Record<string, unknown>)[k] : undefined)

/** The shortfall of both cases, for a figure to show; null without assumed failure data or without a bad case. */
export interface AssumedCases { good: number; bad: number; verdict: string | null }
export function assumedCases(said: EhAssumedRanges | null | undefined, verdict: string | null | undefined): AssumedCases | null {
  const good = said?.good_h_per_year
  const bad = said?.bad_h_per_year
  return typeof good === 'number' && typeof bad === 'number' ? { good, bad, verdict: verdict ?? null } : null
}
/** The case the verdict goes by: the bad one when the goal is reached, the good one when it is missed, none when undecided. */
export function decidingCase(c: AssumedCases): number | null {
  return c.verdict === 'pass' ? c.bad : c.verdict === 'fail' ? c.good : null
}

/** The sentences of a stored certification on assumed and missing failure data. A study can come from an imported
 *  project, so only what is text is read. */
export function readAssumedData(payload: Record<string, unknown> | null | undefined): {
  said: EhAssumedRanges | null; noData: string | null
} {
  const raw = payload?.assumed_ranges
  const notes = field(raw, 'notes')
  const figure = text(field(raw, 'figure'))
  return {
    said: figure === null ? null : {
      text: text(field(raw, 'text')), figure, notes: Array.isArray(notes) ? notes.filter(x => text(x) !== null) : [],
    },
    noData: text(field(payload?.no_failure_data, 'text')),
  }
}
