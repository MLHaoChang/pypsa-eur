import client from './client'
import type { RangeEnd } from './assumedRanges'

export type GasCut = 'yes' | 'no' | ''

/** The site's one gas supply (services/adequacy/gas_line.py). A value is null where the site's buses differ (`mixed`). */
export interface GasSupply {
  machines: string[]
  mixed: string[]
  country: string | null
  can_be_cut: GasCut | null
  outages_per_year: number | null
  outage_hours: number | null
  /** Why a stored record does not count: it leaves no hour of the year with gas. */
  problem?: string | null
  good: RangeEnd | null
  bad: RangeEnd | null
  country_has_figure: boolean
  countries_with_figures: string[]
}
export type GasSupplyEdit = Partial<Pick<GasSupply, 'country' | 'can_be_cut' | 'outages_per_year' | 'outage_hours'>>

export const gasSupplyApi = {
  get: () => client.get<GasSupply>('/network/gas_supply').then(r => r.data),
  save: (edit: GasSupplyEdit) => client.put<GasSupply>('/network/gas_supply', edit).then(r => r.data),
}
