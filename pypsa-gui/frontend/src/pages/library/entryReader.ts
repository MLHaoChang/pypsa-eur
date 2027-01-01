// SPDX-License-Identifier: MIT
import { shelvesApi, type Entry, type ShelfId, type Shelves } from './api'

type ReadShelf = (signal?: AbortSignal, shelf?: ShelfId) => Promise<Shelves>

/** Return the single shelf that can contain an entry with this producer ID. */
export function shelfForEntryId(id: string): ShelfId | null {
  if (id.startsWith('type:')) return id.length > 'type:'.length ? 'equipment' : null
  if (id.startsWith('item:') || id.startsWith('reference:')) return 'prices'
  if (id.startsWith('series:') || id.startsWith('pack:series:')) return 'series'
  if (id.startsWith('pack:tariff:')) return 'prices'
  if (id === 'pack:finance') return 'prices'
  if (id.startsWith('pack:') && id.length > 'pack:'.length) return 'equipment'
  if (id.startsWith('rule:')) return 'rules'
  return null
}

/** Read only shelves represented by these producer IDs, once per distinct shelf. */
export async function readLibraryEntries(
  ids: readonly string[],
  signal?: AbortSignal,
  read: ReadShelf = shelvesApi.read,
): Promise<ReadonlyMap<string, Entry>> {
  const needed = new Set<ShelfId>()
  for (const id of ids) {
    const shelf = shelfForEntryId(id)
    if (shelf) needed.add(shelf)
  }

  const pages = await Promise.all([...needed].map(shelf => read(signal, shelf)))
  const byId = new Map<string, Entry>()
  for (const page of pages) {
    for (const entry of page.entries) {
      if (ids.includes(entry.id)) byId.set(entry.id, entry)
    }
  }
  return byId
}
