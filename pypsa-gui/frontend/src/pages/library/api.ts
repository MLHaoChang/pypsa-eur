// SPDX-License-Identifier: MIT
import client from '../../api/client'

export const shelfIds = ['equipment', 'prices', 'series', 'rules'] as const
export type ShelfId = typeof shelfIds[number]
export type Mark = 'sourced' | 'assumed' | 'yours' | 'missing'

export interface Figure {
  label: string
  value: number | string | null
  unit: string
  money_year?: number | null
  projection_year?: number | null
  low?: number | null
  high?: number | null
  range_source?: string | null
  source?: string | null
  source_year?: number | null
  assumed?: boolean
  pack_key?: string | null
  region?: string | null
  region_basis?: string | null
}

export interface Entry {
  id: string
  shelf: ShelfId
  kind: string
  name: string
  figures: readonly Figure[]
  size: readonly [number, string] | null
  voltages_kv: readonly number[]
  source: string | null
  source_year: number | null
  mark: Mark
  missing: readonly string[]
  origin_version: string | number | null
  assumed_because: readonly string[]
  country: string | null
  pack_technology: string | null
  unreadable: boolean
}

export interface Hit { entry: Entry; score: number; why: readonly string[] }
export interface Shelves {
  counts: Record<ShelfId, Record<Mark | 'total', number>>
  entries: readonly Entry[]
  unreadable: number
}

interface ShelfPage extends Shelves { left_out: number }

export const libraryKeys = {
  shelves: (scope: string, shelf?: ShelfId) => shelf
    ? ['library', scope, 'shelves', shelf] as const
    : ['library', scope, 'shelves'] as const,
  search: (scope: string, text: string, project: string | null, fits: boolean) =>
    ['library', scope, 'shelves', 'search', text, project, fits] as const,
}

export const shelvesApi = {
  async read(signal?: AbortSignal, shelf?: ShelfId): Promise<Shelves> {
    const config = { signal, skipErrorToast: true }
    const first = (await client.get<ShelfPage>('/library/shelves', shelf
      ? { ...config, params: { shelf, page: 1 } }
      : config)).data
    if (!shelf || !first.left_out) return first

    const entries = [...first.entries]
    let leftOut = first.left_out
    for (let page = 2; leftOut > 0; page += 1) {
      signal?.throwIfAborted()
      const next = (await client.get<ShelfPage>('/library/shelves', { ...config, params: { shelf, page } })).data
      entries.push(...next.entries)
      leftOut = next.left_out
    }
    return { counts: first.counts, unreadable: first.unreadable, entries }
  },
  search: (text: string, signal?: AbortSignal) =>
    client.get<{ hits: Hit[] }>('/library/shelves/search', {
      signal, params: { q: text }, skipErrorToast: true,
    }).then(resp => resp.data),
}
