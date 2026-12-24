import type { LcohPeriodEntry } from '../api/simulation'

/** Names the electrolysers whose fixed cost is in the cost of hydrogen though they made none. The words
 *  are those of `eh_report.py::_fill_lcoh` (`test_lcoh_idle_plant.py` holds the two together). */
export const IDLE_ELECTROLYSERS = 'The cost of hydrogen includes the fixed cost of electrolysers that are built but never run: '

/** Before the names of links whose buses don't say what they are: `lcoh.py::UNSURE_ELECTROLYSERS`. */
export const UNSURE_ELECTROLYSERS = "Left out of the cost of hydrogen, because the carriers of the buses don't say whether it makes hydrogen from electricity (set them, for example AC and H2): "

export const idleElectrolysersNote = (names: string[], period: number | null = null): string =>
  `${period == null ? IDLE_ELECTROLYSERS
    : `The cost of hydrogen in ${period} includes the fixed cost of electrolysers that don't run in that period: `}${names.join(', ')}.`

type Cost = Pick<LcohPeriodEntry, 'capex_eur' | 'lcoh_eur_per_mwh_h2'>

/** Paid, but no hydrogen in the period (or the horizon), so no cost of their own: `lcoh.py::idle_electrolysers`. */
export const idleElectrolysers = (
  rows: (Cost & { name: string; by_period?: (Cost & { period: number })[] })[], period: number | null = null,
): string[] => rows.filter(r => {
  const own = period == null ? r : r.by_period?.find(p => p.period === period)
  return own != null && own.lcoh_eur_per_mwh_h2 == null && own.capex_eur >= 1
}).map(r => r.name)
