export type FoundState = 'new' | 'same' | 'replaces' | 'replaces_typed' | 'not_confirmed' | 'quote_not_found' | 'conflict'
export interface OwnNumberRange { min: number | null; max: number | null; unit: string | null }
export interface FoundSuggestion { value: unknown; unit: string | null; reason: string }
export interface OwnDraft { text: string; range: OwnNumberRange; suggestion: FoundSuggestion | null }
export interface FoundRow {
  id: string; group: string; target: unknown; label: string; value: unknown
  unit: string | null; currency: string | null; money_year: number | null; now: unknown; now_known: boolean
  place: Record<string, unknown>; quote: string | null; state: FoundState; ticked: boolean; notes: string[]; selectable?: boolean
  project_unit?: string | null; suggestion?: FoundSuggestion | null; allowed?: OwnNumberRange | null
}
export type FoundGroupCount = Record<string, number>
export type FoundCounts = Record<string, FoundGroupCount>
export interface FoundList { values: FoundRow[]; left_out: Array<Record<string, unknown>>; counts: FoundCounts; overflow?: number; inputCount?: number }
/** File and suggestion choices are resolved from authoritative caller/server state. Only Yours carries a user-entered value. */
export type FoundChoice =
  | { id: string; kind: 'file' }
  | { id: string; kind: 'suggestion' }
  | { id: string; kind: 'yours'; value: string; unit: string | null }
export type FoundOverride =
  | { kind: 'suggestion'; value: unknown; unit: string | null; reason: string; range: OwnNumberRange | null }
  | { kind: 'yours'; value: string; unit: string | null; range: OwnNumberRange; suggestion: FoundSuggestion | null }
