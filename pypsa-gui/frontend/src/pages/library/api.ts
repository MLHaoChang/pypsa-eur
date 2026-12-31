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

export const libraryKeys = {
  shelves: (scope: string) => ['library', scope, 'shelves'] as const,
  search: (scope: string, text: string, project: string | null, fits: boolean) =>
    ['library', scope, 'shelves', 'search', text, project, fits] as const,
}

export const shelvesApi = {
  read: (signal?: AbortSignal) =>
    client.get<Shelves>('/library/shelves', { signal, skipErrorToast: true }).then(resp => resp.data),
  search: (text: string, signal?: AbortSignal) =>
    client.get<{ hits: Hit[] }>('/library/shelves/search', {
      signal, params: { q: text }, skipErrorToast: true,
    }).then(resp => resp.data),
}
