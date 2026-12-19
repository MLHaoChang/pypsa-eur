// ENTSO-E day-ahead prices (SCU06 S1): the install-wide access token
// (super-admin) and a project's fetch into the org Library.
import client from './client'
import type { LibraryRef } from './types'

const QUIET = { skipErrorToast: true } as const
const enc = encodeURIComponent

export interface TokenStatus { token_set: boolean; can_set_token: boolean }
export interface BiddingZone { code: string; label: string; first_year: number }
export interface ProjectMarketPrices extends TokenStatus {
  zones: BiddingZone[]
  pin_zone: string | null
  chosen_zone: string | null
  zone: string | null
  last_year: number
  can_fetch: boolean
}
export interface DayAheadResult {
  ref: LibraryRef
  zone: string
  year: number
  fetched: string
  source: string
  // Only for a native landing (LG-11): the stored step and whether coarser prices were held.
  resolution?: string | null
  held?: boolean
  /** The series' readable name, as the Library shows it (absent from an older server). */
  label?: string | null
}

export type CaisoMarket = 'DAM' | 'RTM'
export interface CaisoResult {
  ref: LibraryRef
  market: CaisoMarket
  node: string
  fetched: string
  resolution: string
  first: string
  last: string
  rows: number
  label?: string | null
}

export const marketPricesApi = {
  project: (project: string) =>
    client.get<ProjectMarketPrices>(`/projects/${enc(project)}/market-prices`).then(r => r.data),
  fetchDayAhead: (project: string, zone: string, year: number, native = false) =>
    client.post<DayAheadResult>(`/projects/${enc(project)}/market-prices/day-ahead`,
      native ? { zone, year, native: true } : { zone, year }, QUIET).then(r => r.data),
  // LG-11 slice 2: the user's own OASIS download (raw CSV or one-CSV zip) as the body.
  uploadCaisoOasis: (project: string, market: CaisoMarket, node: string, file: Blob, fetched?: string) =>
    client.post<CaisoResult>(`/projects/${enc(project)}/market-prices/caiso-oasis`, file,
      { ...QUIET, params: { market, node, ...(fetched ? { fetched } : {}) },
        headers: { 'Content-Type': 'application/octet-stream' } }).then(r => r.data),
  saveToken: (value: string) =>
    client.put<TokenStatus>('/market-prices/token', { value }, QUIET).then(r => r.data),
  clearToken: () => client.delete<TokenStatus>('/market-prices/token', QUIET).then(r => r.data),
}
