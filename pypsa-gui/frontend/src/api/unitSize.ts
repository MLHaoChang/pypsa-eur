import client from './client'

/** The unit size of one plant as its form shows it (services/adequacy/unit_size_entry.py). */
export interface UnitSizeEntry {
  /** Whether the reliability studies count this asset's own units. */
  counted: boolean
  /** The size entered here, null without one. */
  unit_mw: number | null
  capacity_mw: number
  /** The units it gives; null when the sizes cannot be used together. */
  units: number | null
  source: string | null
  assumed: boolean | null
  /** Every other place that names a size. */
  elsewhere: { place: string; mw: number; assumed: boolean }[]
  /** Other classes with an asset of this name, whose units the size counts for too. */
  also: UnitSizeClass[]
  problem: string | null
}

export type UnitSizeClass = 'Generator' | 'Link'

export const unitSizeApi = {
  read: (component: UnitSizeClass, name: string) =>
    client.get<UnitSizeEntry>(`/simulation/unit_size/${component}/${encodeURIComponent(name)}`).then(r => r.data),
  /** `was` is the size the form showed: one changed elsewhere since is refused, not written over. */
  save: (component: UnitSizeClass, name: string, unitMw: number | null, was: number | null) =>
    client.put<UnitSizeEntry>(`/simulation/unit_size/${component}/${encodeURIComponent(name)}`, { unit_mw: unitMw, was })
      .then(r => r.data),
}
