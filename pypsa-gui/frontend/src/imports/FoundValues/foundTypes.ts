export type FoundState = 'new' | 'same' | 'replaces' | 'replaces_typed' | 'not_confirmed' | 'quote_not_found' | 'conflict'
/** Serialized shape of backend.services.found_values.FoundValue at CX-032 0158c2d4. */
export interface FoundRow {
  id: string; group: string; target: unknown; label: string; value: unknown
  unit: string | null; currency: string | null; money_year: number | null; now: unknown; now_known: boolean
  place: Record<string, unknown>; quote: string | null; state: FoundState; ticked: boolean; notes: string[]
}
export interface FoundList { values: FoundRow[]; left_out: Array<Record<string, unknown>>; counts: Record<string, number> }
export type FoundChoice = { id: string; value: unknown }
