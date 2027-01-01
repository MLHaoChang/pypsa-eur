// SPDX-License-Identifier: MIT
import client from '../../../api/client'

export interface RegionalValue {
  region: string
  basis: 'own' | 'european' | 'none'
  value: number | null
  unit: string | null
  money_year: number | null
  projection_year: number | null
  source: string | null
  source_year: number | null
  low: number | null
  high: number | null
  why: string | null
  assumed: boolean
  range_kind: 'assumed' | 'published' | null
  source_technology: string | null
  includes_grid_connection: boolean | 'unknown' | null
}

export interface RegionAnswer {
  technology: string
  regions: readonly { id: string; name: string; currency: string | null; pack_version: string | null }[]
  rows: readonly { key: string; label: string; values: readonly RegionalValue[] }[]
}

export type RegionRead = (technology: string, signal?: AbortSignal) => Promise<RegionAnswer>

export const regionApi = {
  read: (technology, signal) =>
    client.get<RegionAnswer>(`/library/regions/${encodeURIComponent(technology)}`, {
      signal, skipErrorToast: true,
    }).then(response => response.data),
} satisfies { read: RegionRead }
