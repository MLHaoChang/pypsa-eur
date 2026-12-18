// SCU 05 L3 — "Update available": a project's pinned Library item has a later version.
// The server lists what differs between the pinned and the latest payload
// (`GET /simulation/commercial/library_updates`); this is the rest: which of those
// fields the user changed (kept), the list shown before the click, and the one
// save that moves the pin. Pure: no React, no requests.
import { StaleEditError } from '../../../api/commercial'
import { formatApiDetail } from '../../../api/client'
import type { CommercialConfig, LibraryItemRef, UpdateEntry } from '../../../api/types'
import { CONNECTION_LABELS, CONTRACT_FIELDS, contractType } from './contractModel'
import { FIELD_WORDS } from './tariffModel'

export interface UpdateRow { key: string; label: string; old: string; new: string; kept: boolean; stays: string }

/** Equal as stored: a missing key and a null are the same, key order does not matter. */
export function sameValue(a: unknown, b: unknown): boolean {
  if (a == null || b == null) return a == null && b == null
  if (typeof a !== 'object' || typeof b !== 'object') return a === b
  if (Array.isArray(a) !== Array.isArray(b)) return false
  if (Array.isArray(a)) {
    const bb = b as unknown[]
    return a.length === bb.length && a.every((x, i) => sameValue(x, bb[i]))
  }
  const ka = Object.keys(a as object), kb = Object.keys(b as object)
  const rb = b as Record<string, unknown>, ra = a as Record<string, unknown>
  return [...new Set([...ka, ...kb])].every(k => sameValue(ra[k], rb[k]))
}

/** A value in one line: a list of plain values joined, a list of objects by its length. */
export function showValue(v: unknown): string {
  if (v == null || v === '') return '(not set)'
  if (Array.isArray(v)) {
    return v.every(x => x === null || typeof x !== 'object')
      ? (v.length ? v.join(', ') : '(none)')
      : `${v.length} ${v.length === 1 ? 'entry' : 'entries'}`
  }
  if (typeof v === 'object') return '(changed)'
  return String(v)
}

/** A field the editor has no word for is named generically, never by its stored key. */
export const OTHER_FIELD = 'another setting'

/** The editor's own word for a field (one word map: the 7b field list, 7a's connection labels, the tariff builder's). */
export function labelFor(entry: UpdateEntry, current: Record<string, unknown>, key: string): string {
  const word = entry.slot === 'connection' ? (CONNECTION_LABELS as Record<string, string>)[key]
    : entry.slot === 'tariff' ? (FIELD_WORDS as Record<string, { text: string }>)[key]?.text
      : (() => { const t = contractType(current as never); return t ? CONTRACT_FIELDS[t].find(f => f.key === key)?.label : undefined })()
  return word ?? OTHER_FIELD
}

/** The list shown before the click. A field the user changed (its value is not the pinned
 *  version's) is kept: it stays the user's and is left out of the update. */
export function updateRows(entry: UpdateEntry, current: Record<string, unknown>): UpdateRow[] {
  return entry.changes.map(c => ({
    key: c.key, label: labelFor(entry, current, c.key),
    old: showValue(c.old), new: showValue(c.new),
    kept: !sameValue(current[c.key], c.old), stays: showValue(current[c.key]),
  }))
}

/** True when the click would change something: at least one field is not kept. */
export function wouldChange(rows: UpdateRow[]): boolean {
  return rows.some(r => !r.kept)
}

/** `current` with every field that is not kept at the latest version's value, and the pin
 *  at the latest version (by hash and version). */
export function mergedItem(entry: UpdateEntry, current: Record<string, unknown>): Record<string, unknown> {
  const next: Record<string, unknown> = { ...current }
  for (const c of entry.changes) {
    if (!sameValue(current[c.key], c.old)) continue
    if (c.present_new) next[c.key] = structuredClone(c.new)
    else delete next[c.key]
  }
  next.library_ref = { ...entry.latest }
  return next
}

export type UpdateBuild =
  | { stale: true }
  | { stale: false; patch: Partial<CommercialConfig> }

/** The one save for `entry`, built from the STORED config. Compare-and-swap on the pin: a
 *  stored pin that is not the version (and hash) the list was read for is stale, and nothing
 *  is built, so a click never writes a partial or an out-of-date update. */
export function buildUpdate(stored: CommercialConfig | null, entry: UpdateEntry): UpdateBuild {
  const same = (r: LibraryItemRef | null | undefined) =>
    !!r && r.kind === entry.pinned.kind && r.id === entry.pinned.id
    && r.version === entry.pinned.version && r.hash === entry.pinned.hash
  if (!stored) return { stale: true }
  if (entry.slot === 'tariff') {
    if (!same(stored.import_tariff_ref)) return { stale: true }
    // The stored inline copy IS the pinned item (an edit detaches it), so there is nothing to keep.
    return { stale: false, patch: { import_tariff_ref: entry.latest, import_tariff: null, import_tariff_id: null } as never }
  }
  if (entry.slot === 'connection') {
    const c = stored.connection
    if (!c || !same(c.library_ref)) return { stale: true }
    return { stale: false, patch: { connection: mergedItem(entry, c as never) as never } }
  }
  const list = stored.contracts ?? []
  const at = list.findIndex(c => c.id === entry.contract_id)
  if (at < 0 || !same(list[at].library_ref)) return { stale: true }
  const next = list.map((c, i) => (i === at ? mergedItem(entry, c as never) : c))
  return { stale: false, patch: { contracts: next as never } }
}

/** The words after a click that wrote nothing: the item moved (stale), or the config changed under the click. */
export const STALE_WORDS = {
  item: 'This item changed since the list was read. The list is refreshed. Nothing was updated.',
  tariff: 'This tariff changed since the list was read. The list is refreshed. Nothing was updated.',
  project: 'The project changed since the list was read. The list is refreshed. Nothing was updated.',
} as const

/** The words for a click the server did not take: a moved config (stale), else the server's own
 *  field errors when it sent them (a 422/409 detail), else a plain refusal. */
export function refusalWords(e: unknown): string {
  if (e instanceof StaleEditError) return STALE_WORDS.project
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return detail == null ? 'Not updated: the server refused it.' : `Not updated: ${formatApiDetail(detail)}`
}
