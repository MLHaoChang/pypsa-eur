// M3 (plan 2026-10-14-m3-results-summary.md): the Summary tab's arithmetic,
// pure so it is tested once. Every figure is a field an existing endpoint
// returns, or one named subtraction of two; nothing here re-derives what the
// engine computes. Each view takes the shared period selector (null = the
// horizon totals the endpoints already sum).
import type { CostBreakdown } from '../../api/simulation'

type Period = number | string | null

const samePeriod = (a: number | string, b: number | string) => a === b || String(a) === String(b)

export interface CostView {
  total: number
  capital: number          // annualised capital cost, fixed O&M included (`capex`)
  operating: number        // `opex`
  co2: number | null       // what the CO₂ price costs, inside `operating`; null: unknown and missing from it
  co2Removal: number | null       // what it pays for removed CO₂ (0 or below), inside `operating`; null: unknown and missing from it
  /** Annualised capital of capacity built by this solve (`capex_expansion`); horizon only. */
  newBuild: number | null
  period: number | string | null
}

/** The cost card: `cost_breakdown`'s horizon fields, or the selected period's `by_period` row. */
export function costView(cost: CostBreakdown | null | undefined, period: Period): CostView | null {
  if (!cost) return null
  const row = period != null ? cost.by_period.find(p => samePeriod(p.period, period)) : undefined
  if (row) return { total: row.total, capital: row.capex, operating: row.opex, co2: row.co2_cost === undefined ? 0 : row.co2_cost, co2Removal: row.co2_removal_credit === undefined ? 0 : row.co2_removal_credit, newBuild: null, period: row.period }
  return { total: cost.total, capital: cost.capex, operating: cost.opex, co2: cost.co2_cost === undefined ? 0 : cost.co2_cost, co2Removal: cost.co2_removal_credit === undefined ? 0 : cost.co2_removal_credit, newBuild: cost.capex_expansion, period: null }
}

export interface EmissionsPayload {
  total_tCO2: number
  caps: Array<{
    name: string; investment_period: number | null; scope: 'period' | 'horizon'
    cap_tCO2: number | null; used_tCO2: number; shadow_price_eur_per_tCO2: number | null; binding: boolean | null
  }>
  by_period: Array<{ period: number | string; total_tCO2: number }>
}

export interface EmissionsView {
  total_tCO2: number
  caps: EmissionsPayload['caps']
  period: number | string | null
}

/** The emissions card: the total for the scope, and the CO₂ caps that apply to it. */
export function emissionsView(e: EmissionsPayload | null | undefined, period: Period): EmissionsView | null {
  if (!e) return null
  const row = period != null ? e.by_period.find(p => samePeriod(p.period, period)) : undefined
  const caps = (e.caps ?? []).filter(c => c.scope === 'horizon'
    || (row ? c.investment_period != null && samePeriod(c.investment_period, row.period) : true))
  return row
    ? { total_tCO2: row.total_tCO2, caps, period: row.period }
    : { total_tCO2: e.total_tCO2, caps, period: null }
}

export interface CapacityRow {
  component: string
  carrier: string
  unit: 'MW' | 'MWh'
  capacity: number         // PyPSA's Optimal Capacity
  /** Built by this solve: max(0, Optimal − Installed Capacity), the rule `capex_expansion` uses. */
  newBuild: number
}

// The classes whose capacity is a size a reader means by "what got built": power for generators and
// storage units, energy for stores. Branches and loads are left to their own tabs.
const CAPACITY_UNIT: Record<string, 'MW' | 'MWh'> = { Generator: 'MW', StorageUnit: 'MW', Store: 'MWh' }

type StatsRow = Record<string, unknown>

/** Template-e2e 18: a `grid` Generator is the wholesale supply beyond the point of connection, not a size
 *  the site has or built. Its p_nom is a placeholder (500 MW behind the data centre's 40 MW connection,
 *  100 MW behind the island microgrid's open tie), so it is not a key capacity: what the site can import
 *  is the connection's rating. */
const isGridSupply = (component: string, carrier: string) => component === 'Generator' && /^grid$/i.test(carrier.trim())

/** Whether the statistics carry a grid supply `capacityRows` leaves out (the card says so). */
export function hasGridSupply(stats: StatsRow[] | null | undefined): boolean {
  return !!stats?.some(r => isGridSupply(String(r.component ?? r.level_0 ?? ''), String(r.carrier ?? r.level_1 ?? '')))
}

function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/**
 * The capacity card from `/results/statistics` (PyPSA `n.statistics()`): one row per (component, carrier), largest
 * first. The index columns arrive unnamed (`level_0`, `level_1`) from PyPSA 1.1. A multi-period table has
 * "<metric> | <period>" columns: the selected period's, or the last period's (the fleet at the end of the
 * horizon) when none is selected. The grid supply is left out (`isGridSupply`).
 */
export function capacityRows(stats: StatsRow[] | null | undefined, period: Period): CapacityRow[] {
  if (!stats?.length) return []
  const keys = Object.keys(stats[0])
  const periods = [...new Set(keys.filter(k => k.startsWith('Optimal Capacity | '))
    .map(k => k.slice('Optimal Capacity | '.length)))]
  const pick = periods.length
    ? (period != null && periods.some(p => samePeriod(p, period)) ? String(period) : periods[periods.length - 1])
    : null
  const col = (metric: string) => (pick ? `${metric} | ${pick}` : metric)
  const out: CapacityRow[] = []
  for (const r of stats) {
    const component = String(r.component ?? r.level_0 ?? '')
    const carrier = String(r.carrier ?? r.level_1 ?? '')
    const unit = CAPACITY_UNIT[component]
    if (isGridSupply(component, carrier)) continue
    const capacity = num(r[col('Optimal Capacity')])
    if (!unit || capacity == null || capacity <= 0) continue
    const installed = num(r[col('Installed Capacity')]) ?? 0
    out.push({ component, carrier, unit, capacity, newBuild: Math.max(0, capacity - installed) })
  }
  return out.sort((a, b) => (a.unit === b.unit ? b.capacity - a.capacity : a.unit === 'MW' ? -1 : 1))
}

export interface LostLoadPayload {
  total_mwh: number | null
  total_cost_eur: number | null
  voll_eur_per_mwh: number | null
  shed_hours?: { total: number; by_period: Record<string, number> }
}

/** The lost-load totals a reader may hold (any of them null or absent). */
export type LostLoadMeta = Partial<Pick<LostLoadPayload, 'total_mwh' | 'total_cost_eur' | 'voll_eur_per_mwh'>>

/** The lost-load payload's VOLL (€/MWh), else cost / MWh from two known
 *  totals with MWh > 0 (pre-fix payloads, stale caches); null when neither is
 *  known — an unknown VOLL prices nothing, never at €0. */
export function vollOf(ll: LostLoadMeta | null | undefined): number | null {
  if (ll?.voll_eur_per_mwh != null) return ll.voll_eur_per_mwh
  return ll?.total_mwh != null && ll.total_mwh > 0 && ll.total_cost_eur != null
    ? ll.total_cost_eur / ll.total_mwh : null
}

export interface ReserveMarginSummary {
  margin: number
  by_period: Array<{ period: number | string; met: boolean; binding: boolean; peak_mw?: number | null; required_mw?: number | null }>
}

/** A plan built in stages: a period without critical load asks for no margin. */
export function noMarginAsked(row: { peak_mw?: number | null; required_mw?: number | null }): boolean {
  return row.required_mw === 0 && (row.peak_mw ?? 0) > 0
}

/** "met in every period" / "not met in 1 of 3 periods" for the reserve margin the solve enforced. */
export function reserveMarginVerdict(rm: ReserveMarginSummary | null | undefined): { met: boolean; text: string } | null {
  if (!rm || !rm.by_period?.length) return null
  const asked = rm.by_period.filter(p => p.met || !noMarginAsked(p))
  const none = rm.by_period.filter(p => !asked.includes(p)).map(p => p.period)
  const missed = asked.filter(p => !p.met)
  const n = asked.length
  if (!n) return { met: true, text: 'none asked for' }
  const beside = none.length ? `, none asked for in ${none.join(', ')}` : ''
  const where = none.length ? ` in ${asked[0].period}` : ''
  if (!missed.length) return { met: true, text: (n === 1 ? `met${where}` : `met in all ${n} periods`) + beside }
  return { met: false, text: (n === 1 ? `not met${where}` : `not met in ${missed.length} of ${n} periods`) + beside }
}
