// One sentence for "Save to Library", shared by the tariff builder and the contract
// editor (SCU 05, UX 53): it names the user's name, never the stored id, and says
// whether the save made a new version.
import { libraryApi, type LibraryItemKind } from '../../../api/commercial'
import type { LibraryItemRef } from '../../../api/types'

/** The latest version stored under `name` before this save, or null when there is none (or it cannot be read). */
export async function priorVersion(kind: LibraryItemKind, name: string): Promise<number | null> {
  try {
    const mine = (await libraryApi.listItems(kind)).filter(r => r.id === name).map(r => r.version)
    return mine.length ? Math.max(...mine) : null
  } catch { return null }
}

export function savedWords(name: string, saved: Pick<LibraryItemRef, 'version'>, prior: number | null): string {
  if (prior != null && saved.version === prior) {
    return `Nothing changed: “${name}” is already in the Library as version ${saved.version}. Everyone in your organisation can use it.`
  }
  return `Saved to the Library as “${name}”, version ${saved.version}`
    + `${prior != null ? ' (a new version of an existing item)' : ''}. Everyone in your organisation can use it.`
    + `${prior != null ? ' Projects that picked an earlier version keep it until you update them.' : ''}`
}

/** The server's rule for a name (`routers/library._item_name`), said before the request: a "/" would never reach it. */
export function nameProblem(name: string): string | null {
  const n = name.trim()
  if (!n) return 'Give the item a name.'
  if (n === '.' || n === '..' || /[/?#]/.test(n) || /[\u0000-\u001f\u007f]/.test(n)) {
    return 'The name must be printable, not “.” or “..”, and contain no “/”, “?” or “#”.'
  }
  return null
}

/** A field as the editor words it, and its bounds when it has some. */
export interface FieldWords { label: string; hint?: string }

/** The server's schema refusal (`invalid <kind>: <field>: <message>`) as plain sentences in the editor's own field
 *  words. A field the editor has no words for is left out, and anything unreadable gets the generic sentence: no
 *  field key and no server text ever reaches the user (UX 54). */
export function refusalWords(raw: string, what: string, words: (key: string) => FieldWords | null): string {
  const generic = 'Not saved to the Library: the Library refused it. Check the fields and save again.'
  const m = /^invalid [a-z_ ]+: ([A-Za-z0-9_.]+): (.+)$/s.exec(raw.trim())
  const f = m ? words(m[1].split('.')[0]) : null
  if (!m || !f) return generic
  const label = f.label.replace(/\s*\(.*\)\s*$/, '')
  if (/field required|missing/i.test(m[2])) return `Not saved to the Library: give ${what} its ${label} first.`
  return `Not saved to the Library: the ${label} of ${what} is not valid.${f.hint ? ` It must be ${f.hint}.` : ''}`
}
