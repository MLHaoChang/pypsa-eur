// SPDX-License-Identifier: MIT
import { describe, expect, it, vi } from 'vitest'
import type { Entry, ShelfId, Shelves } from './api'
import { readLibraryEntries, shelfForEntryId } from './entryReader'

function entry(id: string, shelf: ShelfId): Entry {
  return {
    id, shelf, kind: 'Example', name: id, figures: [], size: null, voltages_kv: [], source: null,
    source_year: null, mark: 'missing', missing: [], origin_version: null, assumed_because: [],
    country: null, pack_technology: null, unreadable: false,
  }
}

function page(...entries: Entry[]): Shelves {
  const marks = { total: entries.length, sourced: 0, assumed: 0, yours: 0, missing: entries.length }
  return {
    entries, unreadable: 0,
    counts: { equipment: marks, prices: marks, series: marks, rules: marks },
  }
}

describe('shelfForEntryId', () => {
  it.each([
    ['type:line', 'equipment'], ['pack:wind', 'equipment'], ['pack:finance', 'prices'],
    ['pack:tariff:electricity', 'prices'], ['reference:tech:solar:2030', 'prices'],
    ['item:generator:custom', 'prices'], ['pack:series:load', 'series'],
    ['series:custom', 'series'], ['rule:efficiency', 'rules'], ['mystery:id', null],
  ] as const)('maps %s to %s', (id, shelf) => expect(shelfForEntryId(id)).toBe(shelf))
})

it('reads only distinct shelves needed by requested IDs and returns matching entries', async () => {
  const read = vi.fn(async (_signal?: AbortSignal, shelf?: ShelfId) => {
    if (shelf === 'equipment') return page(entry('type:line', 'equipment'))
    if (shelf === 'prices') return page(entry('pack:finance', 'prices'))
    return page()
  })
  const result = await readLibraryEntries(['type:line', 'pack:finance', 'type:line', 'unknown'], undefined, read)

  expect(read).toHaveBeenCalledTimes(2)
  expect(read.mock.calls.map(([, shelf]) => shelf).sort()).toEqual(['equipment', 'prices'])
  expect([...result.keys()]).toEqual(['type:line', 'pack:finance'])
})
