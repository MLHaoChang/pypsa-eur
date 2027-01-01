export type FoundState = 'new' | 'same' | 'replaces' | 'replaces_typed' | 'not_confirmed' | 'quote_not_found' | 'conflict'
export interface OwnNumberRange { min: number | null; max: number | null; unit: string | null }
export interface FoundSuggestion { value: unknown; unit: string | null; reason: string }
/** CX-032 serialized shape plus coordinator-approved local-only entry/display props. */
export interface FoundRow {
  id: string; group: string; target: unknown; label: string; value: unknown
  unit: string | null; currency: string | null; money_year: number | null; now: unknown; now_known: boolean
  place: Record<string, unknown>; quote: string | null; state: FoundState; ticked: boolean; notes: string[]; selectable?: boolean
  project_unit?: string | null; suggestion?: FoundSuggestion | null; allowed?: OwnNumberRange | null
}
export interface FoundList { values: FoundRow[]; left_out: Array<Record<string, unknown>>; counts: Record<string, number>; overflow?: number; inputCount?: number }
export type FoundChoice = { id: string; value: unknown; unit: string | null; currency: string | null; money_year: number | null }
