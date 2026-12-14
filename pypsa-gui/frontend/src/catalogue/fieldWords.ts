import MODEL_NAMES from './modelNames.generated.json'

/**
 * A field's words on screen, from the Parameter catalogue (expert-catalogue spec
 * §4.1: no view defines its own label for a catalogued entry). `modelNames.generated.json`
 * is the catalogue's plain name per owner (a component class or a settings scope)
 * and model name, so non-React callers (run words, flow items) read it synchronously.
 */
const NAMES = MODEL_NAMES as Record<string, Record<string, string>>

/** Flow targets that are not parameters (a panel or a section), so the catalogue holds no entry. */
export const FLOW_TARGET_WORDS: Record<string, string> = {
  connection_limit: 'Connection limit',
  business_case: 'Business case',
  variants: 'Project variants',
  site_anchor: 'Site location',
}

/** Plain name for `field`, the most common across owners when `owner` is unknown or does not hold it. */
function anyOwnerWord(field: string): string | undefined {
  const count = new Map<string, number>()
  for (const names of Object.values(NAMES)) {
    const w = names[field]
    if (w) count.set(w, (count.get(w) ?? 0) + 1)
  }
  let best: string | undefined
  let n = 0
  // Owners are listed classes first, then scopes, each alphabetical: a tie keeps the first.
  for (const [w, c] of count) if (c > n) { best = w; n = c }
  return best
}

/** The catalogue's plain name for `field` on `owner` (a component class such as `Link`, or a
 *  settings scope such as `site`), or a flow target's words; undefined for anything else. */
export function fieldWord(field: string, owner?: string | null): string | undefined {
  return (owner ? NAMES[owner]?.[field] : undefined) ?? anyOwnerWord(field) ?? FLOW_TARGET_WORDS[field]
}

/** The plain name of `field` on exactly `owner`, with no fallback to another owner's word. */
export const ownerWord = (field: string, owner: string): string | undefined => NAMES[owner]?.[field]

/** A plain name inside a sentence: "priced with overnight cost", keeping an acronym ("DC/AC ratio"). */
export const midSentence = (word: string): string =>
  /^[A-Z][A-Z/]/.test(word) ? word : word.charAt(0).toLowerCase() + word.slice(1)

/** Whether the catalogue holds `field` for any owner. */
export const isCatalogued = (field: string): boolean => Object.values(NAMES).some(n => field in n)

export type FieldWord = (field: string, owner?: string | null) => string | undefined

/** A template ledger row that names a field (DC-02 grid-readiness rows). */
export interface LedgerLabel { field?: string | null; label?: string; component?: string | null }

/** `fieldWord`, plus the ledger's own label for a field the catalogue does not hold (a grid
 *  limit such as the connection ramp). A ledger never renames a catalogued field (§4.1). */
export function withLedgerWords(ledger: readonly LedgerLabel[] | null | undefined): FieldWord {
  const own = new Map<string, string>()
  for (const r of ledger ?? []) if (r.field && r.label && !isCatalogued(r.field)) own.set(r.field, r.label)
  return (field, owner) => fieldWord(field, owner) ?? own.get(field)
}
