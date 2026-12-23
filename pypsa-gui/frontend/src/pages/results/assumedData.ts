import type { EhAssumedRanges } from '../../api/simulation'

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const field = (v: unknown, k: string): unknown => (v && typeof v === 'object' ? (v as Record<string, unknown>)[k] : undefined)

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
