// SPDX-License-Identifier: MIT
import client from '../../../api/client'
import type { YearPoint } from '../../../ui/contracts'
import { libraryKeys } from '../api'

export type Quantity = 'investment' | 'efficiency' | 'upkeep' | 'life' | 'price'
export type SourceGroup = 'measured' | 'studies' | 'country' | 'operators' | 'estimates'
export type LibraryYearPoint = YearPoint & {
  kind: 'measured' | 'published' | 'assumed' | 'between'
  range_kind?: 'assumed' | 'published' | null
}

export interface YearSeries {
  id: string
  quantity: Quantity
  label: string
  unit: string
  capacity_basis?: string | null
  money_year: number | null
  source: string | null
  source_year: number | null
  country: string | null
  group: SourceGroup
  licence: string | null
  points: readonly LibraryYearPoint[]
  notes: readonly string[]
}

export interface YearsAnswer {
  entry_id: string
  series: readonly YearSeries[]
  left_out: readonly { what: string; why: string }[]
}

export const yearsKey = (scope: string, id: string) => [...libraryKeys.shelves(scope), id, 'years'] as const

export const yearsApi = {
  read: (id: string, signal?: AbortSignal) =>
    client.get<YearsAnswer>(`/library/shelves/${encodeURIComponent(id)}/years`, { signal, skipErrorToast: true }).then(r => r.data),
}
