/**
 * The catalogue-driven states every canvas draws the same way (expert-catalogue
 * spec §4.4, §5.1): the needs-input triangle and the function lens. Pure, so
 * the SLD, map and 3D read one rule and the tests pin it without rendering.
 *
 * - Needs input: an asset leaves a catalogue entry missing that a run cannot do
 *   without (`required`: it blocks a run, so the triangle is red), or that the
 *   current lens function needs (`functions[lens] === 'needs'`: amber). The words
 *   go in the tooltip and the legend, never colour alone (UX GO 7).
 * - Lens: an asset whose type the lens function ignores dims (still clickable,
 *   text kept at 3:1); a type that lists the function, or is `only_for` it,
 *   stays in full. An asset with a blocking need never dims (a Guided blocker is
 *   never hidden by a lens). The lens is the panel's, session-only (UX GO 6).
 */
import type { Catalogue, CatalogueAssetType, CatalogueEntry, CatalogueFunction } from '../catalogue/api'
import { isMissing, type Lens } from '../catalogue/panelPlan'
import { isRevealed } from '../utils/assetForm'
import type { AssetFieldSpec } from '../api/assetSchema'

/** Opacity of an asset the lens ignores: ink over the canvas stays ≥ 3:1 in both themes (assetStates.test). */
export const LENS_DIM_OPACITY = 0.5

/** What one asset still needs: the entries' plain names, and whether any blocks a run. */
export interface NeedsMark {
  blocking: boolean
  names: string[]
  /** The legend row's words: `NEEDS_WORDS.blocking` or `NEEDS_WORDS.lens`. */
  kind: string
  /** "Needs input (blocks a run): Bus" or "Load flow needs 2 more: Reactance, Resistance". */
  words: string
}

/** The legend and tooltip words for the triangle, by kind. */
export const NEEDS_WORDS = {
  blocking: 'Needs input (blocks a run)',
  lens: 'Needs input',
} as const

type Row = Readonly<Record<string, unknown>>

/** A component row's value as the form's string (`true`/`false`, numbers as written; null → blank). */
function valueString(v: unknown): string | undefined {
  if (v === null || v === undefined) return undefined
  if (typeof v === 'number' && Number.isNaN(v)) return undefined
  return String(v)
}

/**
 * The entries of `component` that `row` leaves missing and that block a run or
 * the lens needs, as one mark (null when nothing is missing). Hidden entries
 * (`reveal_when` not met) never count, as in the panel.
 */
export function assetNeeds(
  catalogue: Pick<Catalogue, 'entries' | 'functions'>, component: string, row: Row, lens: Lens,
): NeedsMark | null {
  const fs: Record<string, string> = {}
  for (const [k, v] of Object.entries(row)) { const s = valueString(v); if (s !== undefined) fs[k] = s }
  const shown = (e: CatalogueEntry) => isRevealed({ reveal_when: e.reveal_when ?? undefined } as AssetFieldSpec, fs)
  const missing = (e: CatalogueEntry) => e.scope === component && shown(e) && isMissing(e, fs[e.model_name])
  const blocking = catalogue.entries.filter(e => e.required === true && missing(e))
  if (blocking.length) {
    const names = blocking.map(e => e.plain_name)
    return { blocking: true, names, kind: NEEDS_WORDS.blocking, words: `${NEEDS_WORDS.blocking}: ${names.join(', ')}` }
  }
  if (lens === 'all') return null
  const needs = catalogue.entries.filter(e => e.functions?.[lens] === 'needs' && missing(e))
  if (!needs.length) return null
  const fn = catalogue.functions.find(f => f.id === lens)
  const names = needs.map(e => e.plain_name)
  return { blocking: false, names, kind: NEEDS_WORDS.lens, words: `${lensName(fn, lens)} needs ${names.length} more: ${names.join(', ')}` }
}

const lensName = (fn: Pick<CatalogueFunction, 'plain_name'> | undefined, lens: string) => fn?.plain_name ?? lens

/** Whether the lens dims an asset of `type` (an unknown type is never dimmed; a blocker never is). */
export function lensDims(type: Pick<CatalogueAssetType, 'functions' | 'only_for'> | undefined, lens: Lens,
  needs: NeedsMark | null = null): boolean {
  if (lens === 'all' || !type || needs?.blocking) return false
  return !(type.functions ?? []).includes(lens) && !(type.only_for ?? []).includes(lens)
}

/** Merge the marks of a group (a map bubble, a grouped SLD node): blocking wins, names once each. */
export function mergeNeeds(marks: readonly (NeedsMark | null)[]): NeedsMark | null {
  const real = marks.filter((m): m is NeedsMark => !!m)
  if (!real.length) return null
  if (real.length === 1) return real[0]
  const blocking = real.some(m => m.blocking)
  const pick = blocking ? real.filter(m => m.blocking) : real
  const names = [...new Set(pick.flatMap(m => m.names))]
  return { blocking, names, kind: pick[0].kind, words: `${pick.length} assets: ${pick[0].kind}: ${names.join(', ')}` }
}

/** The legend chip's words and the tooltip's lead for the Assumed dot (the panel's Assumed chip). */
export const ASSUMED_WORDS = 'Assumed'

/**
 * The plain names of an asset's Assumed fields (`GET /network/assumed_fields` lists model names, only those
 * with a catalogue entry for the class), in the order the route sends them; a name the catalogue no longer
 * knows falls back to the field itself rather than vanishing.
 */
export function assumedNames(catalogue: Pick<Catalogue, 'entries'>, component: string,
  fields: readonly string[] | undefined): string[] {
  if (!fields?.length) return []
  return fields.map(f => catalogue.entries.find(e => e.scope === component && e.model_name === f)?.plain_name ?? f)
}

/** An asset's (or a group's) Assumed dot: its fields' plain names, each once. */
export interface AssumedMark {
  names: string[]
  /** The dot's tooltip and accessible name: "Assumed: Marginal cost, Capital cost". */
  words: string
}

/** The Assumed mark of these names (a group passes its members' names), null when there are none. */
export function assumedMark(names: readonly string[]): AssumedMark | null {
  const once = [...new Set(names)]
  return once.length ? { names: once, words: `${ASSUMED_WORDS}: ${once.join(', ')}` } : null
}
