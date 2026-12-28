import { useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip as RTooltip, Legend, Cell,
} from 'recharts'
import { ChevronRight, ChevronDown } from 'lucide-react'
import {
  type GeneratorEconomicsRow,
  type StorageUnitEconomicsRow,
  type StoreEconomicsRow,
  type LinkEconomicsRow,
} from '../../api/simulation'
import {
  KPI, ChartFrame, CHART_HEIGHT, ChartActions, Seg, fmtCurrency, fmtEnergy, downloadCSV,
  CHART_GRID, CHART_AXIS, CHART_TOOLTIP, CHART_LEGEND, yAxisLabel,
  isRenewableCarrier, colourForCarrier, COST_UNAVAILABLE,
} from './shared'
import { useResultsFilter } from './filterContext'
import { CarrierFilter, useCarrierFilter, bindCarrierFilter } from './CarrierFilter'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { canonicaliseCarrier, type ComponentClass } from './carrierAliases'
import NotSolved from './NotSolved'
import { displayedResultsApi, type EconomicsParts } from '../../api/displayedResults'
import type { PartState } from '../../utils/resultsSource'
import { withheldCell, withheldTotalNote } from './sectionWords'
import { figureBasis, figureName, figureTag } from '../../utils/figureWords'
import { idleElectrolysers, idleElectrolysersNote, UNSURE_ELECTROLYSERS } from '../../utils/idleElectrolysers'

// ── Economics tab ──────────────────────────────────────────────────────────
// Per-asset profitability view. Each row is one Generator / StorageUnit /
// Store / Link with its annualised revenue (production × bus marginal price),
// fixed cost ((capital_cost + fom_cost) × p_nom_opt — the annuitised CAPEX plus
// fixed O&M the LP objective paid), variable cost (marginal_cost × dispatch),
// and the net profit + LCOE/LCOS that fall out.
//
// Two-level drill-down:
//   1. By group (Thermal / Renewables / Storage / Converters) — quick
//      portfolio summary.
//   2. Expand a group → individual assets — for asset-level LCOE/LCOS.
//   3. Expand an asset → per-period breakdown (multi-period only).
//
// All numbers come from /api/results/asset_economics — see the backend
// docstring for the exact formulas. Weighting is the same convention as
// elsewhere in Results (snapshot_weightings × investment_period_weightings.years).

// 'Converters' covers Links — electrolysers, heat pumps, P2X. They were absent
// from this table entirely until 2026-07-31: the endpoint returned no `links`
// collection, so an electrolyser had no row here whatever its costs.
type GroupKey = 'Thermal' | 'Renewables' | 'Storage' | 'Converters'

interface AggregatedAssetRow {
  group: GroupKey
  name: string
  carrier: string
  bus: string
  capacity_label: string         // e.g. "1.20 GW" or "200 MWh"
  capacity_factor: number | null // decimal 0–1, generators only (null for storage / group totals)
  energy_mwh: number             // for generators: energy dispatched; storage: discharged
  charge_mwh: number             // 0 for generators; storage charge MWh — needed for group spread
  // Priced at bus prices: null (never 0) on an integer (MIP) solve, flagged
  // by the payload's price_limit. So are net profit, storage LCOS / converter
  // LCOE and the spread / avg price.
  revenue_eur: number | null     // for storage: discharge_revenue
  charge_cost_eur: number | null // 0 for generators
  vom_cost_eur: number
  // Batteries: the cells' wear the sizing charged by use. A cost of the plan, not a payment.
  wear_cost_eur?: number
  // The four capital-cost-derived figures. `null` means the backend's
  // capital-cost resolver raised, so the value could not be computed — see
  // COST_UNAVAILABLE below. Never coalesce these to 0.
  fixed_cost_eur: number | null
  fom_cost_eur: number | null
  net_profit_eur: number | null
  lcoe_or_lcos: number | null    // €/MWh; LCOE for generators, LCOS for storage,
                                 // all-in cost of output for converters.
                                 // Null for TWO reasons — zero energy (a real
                                 // "not applicable") or unavailable capital
                                 // costs — which is why the renderers need the
                                 // `costsAvailable` flag to tell them apart.
  spread_or_avg_price: number | null  // discharge−charge spread for storage; avg price for generators
  by_period: Array<{
    period: number | string
    energy_mwh: number           // discharge MWh for storage, energy for generators
    charge_mwh: number           // exact per-period charge MWh for storage; 0 for generators
    revenue_eur: number | null   // discharge revenue for storage
    charge_cost_eur: number | null
    vom_cost_eur: number
    wear_cost_eur?: number
    fixed_cost_eur: number | null
    fom_cost_eur: number | null
    net_profit_eur: number | null
    lcoe_or_lcos: number | null
  }>
}

// ── "Unavailable", never a number ─────────────────────────────────────────
// When `/results/asset_economics` reports `capital_costs_available: false`,
// every capital-cost-derived field arrives as `null`, and this tab prints
// `COST_UNAVAILABLE` rather than formatting it. The word — and the two
// renderings it exists to rule out, `€0.00` and `—` — now live in `shared.tsx`
// because the Capacity Expansion tab needs exactly the same thing for
// `cost_breakdown.capex_lifetime`. Re-exported here so this module's surface
// is unchanged.
//
// The tab also says why once at the top rather than leaving the reader to
// infer it from blank cells. That mirrors AggregatedOverview's
// `isPartialPayload` guard: refuse to print a number the tab cannot stand
// behind, and explain the refusal in one place.
export { COST_UNAVAILABLE }

const UNAVAILABLE_TITLE =
  'The capital-cost resolver failed for this run, so this figure could not be '
  + 'computed. It is not zero.'

function Unavailable() {
  return (
    <span className="font-mono text-[11px] text-warn" title={UNAVAILABLE_TITLE}>
      {COST_UNAVAILABLE}
    </span>
  )
}

// A figure priced at bus prices that are not prices (an integer solve):
// "Not available (integer solve)" — one wording, never 0 or "—".
function Withheld({ reason }: { reason: string }) {
  return <span className="font-mono text-[11px] text-muted">{withheldCell(reason)}</span>
}

// Whether a null LCOE / LCOS is a price-limit one: storage LCOS and converter
// LCOE include the charge / input cost at bus prices; a generator LCOE does not.
function priceBasedLcoe(group: GroupKey): boolean {
  return group === 'Storage' || group === 'Converters'
}

// Null propagates through every total. One asset whose capital cost could not
// be resolved makes the group's fixed cost — and therefore its net profit and
// its LCOE — unknowable too. Treating the missing term as 0 would produce a
// confident total wrong by exactly the amount that went missing, which is the
// defect this whole path exists to prevent.
function addOrNull(acc: number | null, v: number | null): number | null {
  return acc == null || v == null ? null : acc + v
}

// Map an asset row from the API into the row shape used by the table — the
// generator/storage/store flavours have slightly different field names, but
// the UI columns are common.
export function makeGenRow(g: GeneratorEconomicsRow): AggregatedAssetRow {
  return {
    group: isRenewableCarrier(g.carrier) ? 'Renewables' : 'Thermal',
    name: g.name,
    carrier: g.carrier,
    bus: g.bus,
    capacity_label: g.p_nom_opt_mw >= 1000
      ? `${(g.p_nom_opt_mw / 1000).toFixed(2)} GW`
      : `${g.p_nom_opt_mw.toFixed(1)} MW`,
    capacity_factor: g.capacity_factor,
    energy_mwh: g.energy_mwh,
    charge_mwh: 0,
    revenue_eur: g.revenue_eur,
    charge_cost_eur: 0,
    vom_cost_eur: g.vom_cost_eur,
    fixed_cost_eur: g.fixed_cost_eur,
    fom_cost_eur: g.fom_cost_eur,
    net_profit_eur: g.net_profit_eur,
    lcoe_or_lcos: g.lcoe_eur_per_mwh,
    spread_or_avg_price: g.avg_price_eur_per_mwh,
    by_period: g.by_period.map(p => ({
      period: p.period,
      energy_mwh: p.energy_mwh,
      charge_mwh: 0,
      revenue_eur: p.revenue_eur,
      charge_cost_eur: 0,
      vom_cost_eur: p.vom_cost_eur,
      fixed_cost_eur: p.fixed_cost_eur,
      fom_cost_eur: p.fom_cost_eur,
      net_profit_eur: p.net_profit_eur,
      lcoe_or_lcos: p.lcoe_eur_per_mwh,
    })),
  }
}
export function makeSURow(s: StorageUnitEconomicsRow): AggregatedAssetRow {
  return {
    group: 'Storage',
    name: s.name,
    carrier: s.carrier,
    bus: s.bus,
    capacity_label: `${s.p_nom_opt_mw.toFixed(1)} MW · ${s.energy_capacity_mwh.toFixed(0)} MWh`,
    capacity_factor: null,
    energy_mwh: s.discharge_mwh,
    charge_mwh: s.charge_mwh,
    revenue_eur: s.discharge_revenue_eur,
    charge_cost_eur: s.charge_cost_eur,
    vom_cost_eur: s.vom_cost_eur,
    wear_cost_eur: s.wear_cost_eur,
    fixed_cost_eur: s.fixed_cost_eur,
    fom_cost_eur: s.fom_cost_eur,
    net_profit_eur: s.net_profit_eur,
    lcoe_or_lcos: s.lcos_eur_per_mwh,
    spread_or_avg_price: s.spread_eur_per_mwh,
    by_period: s.by_period.map(p => ({
      period: p.period,
      energy_mwh: p.discharge_mwh,
      charge_mwh: p.charge_mwh,
      revenue_eur: p.discharge_revenue_eur,
      charge_cost_eur: p.charge_cost_eur,
      vom_cost_eur: p.vom_cost_eur,
      wear_cost_eur: p.wear_cost_eur,
      fixed_cost_eur: p.fixed_cost_eur,
      fom_cost_eur: p.fom_cost_eur,
      net_profit_eur: p.net_profit_eur,
      lcoe_or_lcos: p.lcos_eur_per_mwh,
    })),
  }
}
// A Link is two-sided exactly like storage — it buys at bus0 and sells at
// bus1 — so it reuses the storage columns rather than adding new ones:
// `revenue_eur` carries the GROSS value delivered and `charge_cost_eur` the
// energy bought. `sumGroup` already builds its unit cost as
// (fixed + vom + wear + charge_cost) / energy, which is the all-in basis the backend
// and the LCOH panel use, so group totals come out right without special-casing.
export function makeLinkRow(l: LinkEconomicsRow): AggregatedAssetRow {
  return {
    group: 'Converters',
    name: l.name,
    carrier: l.carrier,
    bus: l.bus,
    capacity_label: `${l.p_nom_opt_mw.toFixed(1)} MW`,
    capacity_factor: l.capacity_factor,
    energy_mwh: l.energy_mwh,        // output at bus1
    charge_mwh: l.input_energy_mwh,  // input drawn at bus0
    revenue_eur: l.gross_revenue_eur,
    charge_cost_eur: l.input_cost_eur,
    vom_cost_eur: l.vom_cost_eur,
    fixed_cost_eur: l.fixed_cost_eur,
    fom_cost_eur: l.fom_cost_eur,
    net_profit_eur: l.net_profit_eur,
    lcoe_or_lcos: l.lcoe_eur_per_mwh,
    spread_or_avg_price: l.avg_price_eur_per_mwh,
    by_period: l.by_period.map(p => ({
      period: p.period,
      energy_mwh: p.energy_mwh,
      charge_mwh: 0,
      revenue_eur: p.gross_revenue_eur,
      charge_cost_eur: p.input_cost_eur,
      vom_cost_eur: p.vom_cost_eur,
      fixed_cost_eur: p.fixed_cost_eur,
      fom_cost_eur: p.fom_cost_eur,
      net_profit_eur: p.net_profit_eur,
      lcoe_or_lcos: p.lcoe_eur_per_mwh,
    })),
  }
}
export function makeStoreRow(s: StoreEconomicsRow): AggregatedAssetRow {
  return {
    group: 'Storage',
    name: s.name,
    carrier: s.carrier,
    bus: s.bus,
    capacity_label: `${s.e_nom_opt_mwh.toFixed(0)} MWh`,
    capacity_factor: null,
    energy_mwh: s.discharge_mwh,
    charge_mwh: s.charge_mwh,
    revenue_eur: s.discharge_revenue_eur,
    charge_cost_eur: s.charge_cost_eur,
    vom_cost_eur: s.vom_cost_eur,
    fixed_cost_eur: s.fixed_cost_eur,
    fom_cost_eur: s.fom_cost_eur,
    net_profit_eur: s.net_profit_eur,
    lcoe_or_lcos: s.lcos_eur_per_mwh,
    spread_or_avg_price: s.spread_eur_per_mwh,
    by_period: s.by_period.map(p => ({
      period: p.period,
      energy_mwh: p.discharge_mwh,
      charge_mwh: p.charge_mwh,
      revenue_eur: p.discharge_revenue_eur,
      charge_cost_eur: p.charge_cost_eur,
      vom_cost_eur: p.vom_cost_eur,
      fixed_cost_eur: p.fixed_cost_eur,
      fom_cost_eur: p.fom_cost_eur,
      net_profit_eur: p.net_profit_eur,
      lcoe_or_lcos: p.lcos_eur_per_mwh,
    })),
  }
}


// Sum rows into a group total — same shape as a single row so the table can
// render group headers and asset rows from the same component.
function sumGroup(rows: AggregatedAssetRow[], group: GroupKey, period?: number | string | null): AggregatedAssetRow {
  // When `period` is non-null we sum the matching by_period entry instead of
  // the row's top-level totals. The capacity label / LCOE come from a
  // weighted aggregation since per-asset capacities differ.
  let energy = 0, charge = 0, vom = 0, wear = 0, lcoe_denom = 0
  // revenue / charge cost go null when any part is withheld (integer solve).
  let revenue: number | null = 0, charge_cost: number | null = 0
  let fixed: number | null = 0, fom: number | null = 0, net: number | null = 0
  let lcoe_num: number | null = 0
  for (const r of rows) {
    if (period != null) {
      const pe = r.by_period.find(p => p.period === period)
      if (!pe) continue
      energy += pe.energy_mwh
      revenue = addOrNull(revenue, pe.revenue_eur)
      charge_cost = addOrNull(charge_cost, pe.charge_cost_eur)
      // Exact per-period charge MWh from the backend payload.
      charge += pe.charge_mwh ?? 0
      vom += pe.vom_cost_eur
      wear += pe.wear_cost_eur ?? 0
      fixed = addOrNull(fixed, pe.fixed_cost_eur)
      fom = addOrNull(fom, pe.fom_cost_eur)
      net = addOrNull(net, pe.net_profit_eur)
      lcoe_num = addOrNull(lcoe_num, addOrNull(pe.fixed_cost_eur, addOrNull(pe.vom_cost_eur + (pe.wear_cost_eur ?? 0), pe.charge_cost_eur)))
      lcoe_denom += pe.energy_mwh
    } else {
      energy += r.energy_mwh
      charge += r.charge_mwh
      revenue = addOrNull(revenue, r.revenue_eur)
      charge_cost = addOrNull(charge_cost, r.charge_cost_eur)
      vom += r.vom_cost_eur
      wear += r.wear_cost_eur ?? 0
      fixed = addOrNull(fixed, r.fixed_cost_eur)
      fom = addOrNull(fom, r.fom_cost_eur)
      net = addOrNull(net, r.net_profit_eur)
      lcoe_num = addOrNull(lcoe_num, addOrNull(r.fixed_cost_eur, addOrNull(r.vom_cost_eur + (r.wear_cost_eur ?? 0), r.charge_cost_eur)))
      lcoe_denom += r.energy_mwh
    }
  }
  // For storage groups: spread = avg_discharge_price − avg_charge_price.
  // For generator groups: avg_price = revenue / energy.
  let spread: number | null = null
  if (revenue == null || charge_cost == null) {
    spread = null
  } else if (group === 'Storage') {
    if (revenue > 0 && energy > 1e-6 && charge_cost !== 0 && charge > 1e-6) {
      spread = (revenue / energy) - (charge_cost / charge)
    } else if (revenue > 0 && energy > 1e-6) {
      // No charging observed — falls back to avg discharge price (still
      // a useful headline number).
      spread = revenue / energy
    }
  } else {
    spread = revenue > 0 && energy > 0 ? revenue / energy : null
  }
  return {
    group,
    name: '__group__',
    carrier: '',
    bus: '',
    capacity_label: `${rows.length} asset${rows.length === 1 ? '' : 's'}`,
    capacity_factor: null,   // CF is per-generator; ambiguous for a mixed group
    energy_mwh: energy,
    charge_mwh: charge,
    revenue_eur: revenue,
    charge_cost_eur: charge_cost,
    vom_cost_eur: vom,
    wear_cost_eur: wear,
    fixed_cost_eur: fixed,
    fom_cost_eur: fom,
    net_profit_eur: net,
    lcoe_or_lcos: lcoe_num != null && lcoe_denom > 1e-6 ? lcoe_num / lcoe_denom : null,
    spread_or_avg_price: spread,
    by_period: [],
  }
}

function ProfitChip({ value, priceLimit }: { value: number | null; priceLimit?: string }) {
  // Coloured chip used in net-profit cells: green for positive, red for
  // negative, neutral for ~zero. The colour makes scanning a table of
  // dozens of generators much faster than reading every number.
  //
  // Net profit subtracts fixed cost, so an unresolvable capital cost makes it
  // unknowable — and the old zero-fallback made it read as a PROFIT equal to
  // the whole revenue, chipped green. Refuse rather than colour a fiction.
  // On an integer solve net profit is withheld (its revenue has no prices).
  if (value == null) return priceLimit ? <Withheld reason={priceLimit} /> : <Unavailable />
  if (Math.abs(value) < 1) {
    return <span className="font-mono text-[11px] text-muted">{fmtCurrency(value)}</span>
  }
  return (
    <span
      className={`font-mono text-[11px] font-medium ${
        value > 0 ? 'text-success' : 'text-danger'
      }`}
    >
      {fmtCurrency(value)}
    </span>
  )
}

// LCOE and capture price are per delivered MWh: with nothing delivered there
// is no ratio, which is not the same as one that is unknown (UX D3 row 33).
const NOTHING_DISPATCHED = { state: 'not_applicable' as const, reason: 'Nothing was dispatched in this window.' }

export default function Economics() {
  const currentProject = useUIStore(s => s.currentProject)
  const filter = useResultsFilter()
  // A5.2 S6b: the asset economics and the LCOH section come from one bound view, read together from
  // one run, and the root carries its binding so a chat ACK proves these figures. Each part's state
  // is bound: a part that could not be read says so, never "not solved" or "no electrolysers".
  const { data: displayed, isLoading, isError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'economics'),
    queryFn: displayedResultsApi.economics,
  })
  const payload = displayed?.data.asset_economics ?? null
  const bindingMark = displayed
    ? { 'data-result-tab': 'economics', 'data-result-binding': JSON.stringify(displayed.binding) }
    : {}
  const lcohSection = displayed
    ? <LcohSection lcoh={displayed.data.lcoh} state={displayed.binding.lcoh_state} />
    : null
  // Refs for SVG / CSV export on the per-asset bar charts.
  const profitChartRef = useRef<HTMLDivElement | null>(null)
  const lcoeChartRef   = useRef<HTMLDivElement | null>(null)
  // Per-asset "Sort by" control on the table.
  const [sortKey, setSortKey] = useState<
    'net_profit' | 'revenue' | 'energy' | 'lcoe' | 'fixed_cost' | 'capacity'
  >('net_profit')
  const [sortDesc, setSortDesc] = useState<boolean>(true)
  // Group expansion state — start with everything collapsed so the page
  // doesn't dump 300 rows at once.
  const [openGroups, setOpenGroups] = useState<Set<GroupKey>>(new Set())
  // Asset expansion state for per-period drill-down (only useful when
  // the active run has multiple periods).
  const [openAssets, setOpenAssets] = useState<Set<string>>(new Set())
  // Layout toggle between "group-level summary" and "every individual asset".
  const [view, setView] = useState<'groups' | 'assets'>('groups')

  // `!== false`, not `=== true`: a response cached from a backend older than
  // this field has no opinion on it, and the rows it carries do hold real
  // numbers. Only an explicit `false` means the resolver failed.
  const costsAvailable = payload?.capital_costs_available !== false
  // "mip_duals_not_marginal" on an integer solve: every price-based figure
  // is null and reads withheldCell(priceLimit). Absent on an LP.
  const priceLimit = payload?.price_limit

  // Unfiltered list of every asset row. Used to derive the carrier filter's
  // option list AND as the source for `allRows` below (which applies the
  // active filter). Keeping the unfiltered list around means a "filter
  // changed to Heat → no heat assets" never shrinks the carrier strip
  // itself, only the downstream data.
  const everyRow = useMemo<AggregatedAssetRow[]>(() => {
    if (!payload) return []
    return [
      ...payload.generators.map(makeGenRow),
      ...payload.storage_units.map(makeSURow),
      ...payload.stores.map(makeStoreRow),
      // `?? []` so a response from an older backend (before the links block
      // existed) renders the other three groups instead of throwing.
      ...(payload.links ?? []).map(makeLinkRow),
    ]
  }, [payload])

  // ── Carrier filter ─────────────────────────────────────────────────────
  // Scopes the entire page (KPIs, top-profit chart, LCOE bars, group table,
  // per-asset table) to one carrier. Filtering at the `allRows` level
  // cascades through every memo that derives from it, so each downstream
  // figure stays internally consistent without per-derivation guards.
  //
  // Each row's raw carrier goes through the cross-tab alias map BEFORE
  // chip generation / filter comparison — so `BESS` / `Li-Ion` / `battery`
  // all collapse into the same "Battery" chip and selecting "Battery" on
  // Economics shows the same physical assets the Dispatch tab groups
  // under "Battery". Component class is derived from the row's group
  // ('Storage' → StorageUnit semantics, everything else → Generator).
  const rowComponentClass = (r: AggregatedAssetRow): ComponentClass =>
    r.group === 'Storage' ? 'StorageUnit'
    : r.group === 'Converters' ? 'Link'
    : 'Generator'
  const availableCarriers = useMemo(() => {
    const seen = new Set<string>()
    for (const r of everyRow) seen.add(canonicaliseCarrier(rowComponentClass(r), r.carrier))
    return [...seen].sort((a, b) => {
      if (a === 'unspecified' && b !== 'unspecified') return 1
      if (b === 'unspecified' && a !== 'unspecified') return -1
      return a.localeCompare(b)
    })
  }, [everyRow])
  const carrierFilter = useCarrierFilter({
    availableCarriers,
    storageKey: 'results:economics:carrier',
  })
  // Over the unfiltered rows: a carrier filter hides storage, it does not
  // remove it from the network.
  const hasStorage = everyRow.some(r => r.group === 'Storage')
  const allRows = useMemo<AggregatedAssetRow[]>(() => {
    if (!carrierFilter.isFiltered) return everyRow
    return everyRow.filter(r => carrierFilter.matchesSelected(canonicaliseCarrier(rowComponentClass(r), r.carrier)))
  }, [everyRow, carrierFilter])

  // Group → list of asset rows. Filtered by the active period (when set),
  // since per-period totals come from `row.by_period[period]` instead of the
  // row's top-level totals.
  const groupedRows = useMemo(() => {
    const out: Record<GroupKey, AggregatedAssetRow[]> = {
      Thermal: [], Renewables: [], Storage: [], Converters: [],
    }
    for (const r of allRows) out[r.group].push(r)
    return out
  }, [allRows])

  // Effective "row" for display. When a period is selected, we project each
  // asset row onto its `by_period[period]` entry so the table reflects the
  // single-period view. When period is null (Aggregated), we use the row's
  // horizon-wide totals.
  const projectedRows = useMemo(() => {
    if (filter.selectedPeriod == null) return allRows
    return allRows.map((r): AggregatedAssetRow => {
      const pe = r.by_period.find(p => p.period === filter.selectedPeriod)
      if (!pe) {
        // Asset has no entry for this period — return a zeroed row so
        // visibility is preserved (don't silently drop assets).
        // The cost fields keep their nullability: an asset whose capital cost
        // is unavailable is still unavailable in a period it did not run in,
        // and zeroing it here would let the "no entry" case launder the
        // unavailable state back into a printable 0.
        return {
          ...r,
          energy_mwh: 0, charge_mwh: 0,
          revenue_eur: r.revenue_eur == null ? null : 0,
          charge_cost_eur: r.charge_cost_eur == null ? null : 0,
          vom_cost_eur: 0,
          wear_cost_eur: 0,
          fixed_cost_eur: r.fixed_cost_eur == null ? null : 0,
          fom_cost_eur: r.fom_cost_eur == null ? null : 0,
          net_profit_eur: r.net_profit_eur == null ? null : 0,
          lcoe_or_lcos: null, spread_or_avg_price: null,
        }
      }
      // Exact per-period charge_mwh from the backend's by_period entry
      // (was previously approximated via discharge_mwh ratio; backend
      // now emits the exact value so we drop the approximation).
      return {
        ...r,
        energy_mwh: pe.energy_mwh,
        charge_mwh: pe.charge_mwh ?? 0,
        revenue_eur: pe.revenue_eur,
        charge_cost_eur: pe.charge_cost_eur,
        vom_cost_eur: pe.vom_cost_eur,
        wear_cost_eur: pe.wear_cost_eur,
        fixed_cost_eur: pe.fixed_cost_eur,
        fom_cost_eur: pe.fom_cost_eur,
        net_profit_eur: pe.net_profit_eur,
        lcoe_or_lcos: pe.lcoe_or_lcos,
        spread_or_avg_price: pe.revenue_eur != null && pe.energy_mwh > 0 ? pe.revenue_eur / pe.energy_mwh : null,
      }
    })
  }, [allRows, filter.selectedPeriod])

  // The column stands only where sizing charged wear for a battery.
  const showWear = projectedRows.some(r => (r.wear_cost_eur ?? 0) > 0)

  const sortedAssets = useMemo(() => {
    const arr = [...projectedRows]
    const getKey = (r: AggregatedAssetRow): number => {
      switch (sortKey) {
        // `?? -Infinity` sinks unknowable values (an unavailable capital cost, or a
        // figure withheld on an integer solve) to one end of the sort rather than
        // mixing them in as zeros — same treatment `lcoe` already had.
        case 'net_profit': return r.net_profit_eur ?? Number.NEGATIVE_INFINITY
        case 'revenue':    return r.revenue_eur ?? Number.NEGATIVE_INFINITY
        case 'energy':     return r.energy_mwh
        case 'lcoe':       return r.lcoe_or_lcos ?? Number.NEGATIVE_INFINITY
        case 'fixed_cost': return r.fixed_cost_eur ?? Number.NEGATIVE_INFINITY
        case 'capacity':   return r.energy_mwh    // proxy — capacity_label is a string
        default:           return 0
      }
    }
    arr.sort((a, b) => {
      const ka = getKey(a), kb = getKey(b)
      return sortDesc ? kb - ka : ka - kb
    })
    return arr
  }, [projectedRows, sortKey, sortDesc])

  // Top KPIs — horizon-wide totals (or selected-period totals when filtered).
  const kpis = useMemo(() => {
    let vom = 0, wear = 0, energy = 0
    // null when any asset's figure is withheld (integer solve) — no partial sum.
    let revenue: number | null = 0, charge_cost: number | null = 0
    // `fixed` is the portfolio CAPEX headline. It goes null the moment ANY
    // asset's capital cost is unknowable — a partial sum under a whole-
    // portfolio label is the same lie as a zero, just harder to spot.
    let fixed: number | null = 0
    let profitable = 0, unprofitable = 0
    for (const r of projectedRows) {
      revenue = addOrNull(revenue, r.revenue_eur)
      charge_cost = addOrNull(charge_cost, r.charge_cost_eur)
      vom += r.vom_cost_eur
      wear += r.wear_cost_eur ?? 0
      fixed = addOrNull(fixed, r.fixed_cost_eur)
      energy += r.energy_mwh
      if (r.net_profit_eur == null) continue
      if (r.net_profit_eur > 1) profitable += 1
      else if (r.net_profit_eur < -1) unprofitable += 1
    }
    const net = fixed == null || revenue == null || charge_cost == null
      ? null : revenue - charge_cost - vom - wear - fixed
    // System-level LCOE = (Σ fixed + Σ vom + Σ cell wear + Σ charge_cost) / Σ energy.
    // For generators charge_cost is 0; for storage it's the discharged-MWh
    // weighted purchase cost. Useful for comparing whole-portfolio €/MWh.
    const sysLcoe = fixed != null && charge_cost != null && energy > 1e-6
      ? (fixed + vom + wear + charge_cost) / energy
      : null
    // Volume-weighted avg capture price — pair with sysLcoe (price vs cost).
    const avgCapture = revenue != null && energy > 1e-6 ? revenue / energy : null
    // Margin on revenue; undefined when no revenue (avoid ÷0).
    const profitMarginPct = net != null && revenue != null && Math.abs(revenue) > 1e-6
      ? (net / revenue) * 100
      : null
    return {
      revenue, charge_cost, vom, wear, fixed, energy, net,
      profitable, unprofitable, sysLcoe, avgCapture, profitMarginPct,
    }
  }, [projectedRows])

  const nothingDispatched = kpis.energy <= 1e-6
  // A KPI withheld for the solve's price limit: the Kpi's own unavailable state,
  // with the one sectionWords wording as its reason (as Dispatch and Capacity).
  const withheld = { state: 'unavailable' as const, reason: withheldCell(priceLimit) }

  const groupTotals = useMemo(() => {
    return {
      Thermal:    sumGroup(groupedRows.Thermal,    'Thermal',    filter.selectedPeriod),
      Renewables: sumGroup(groupedRows.Renewables, 'Renewables', filter.selectedPeriod),
      Storage:    sumGroup(groupedRows.Storage,    'Storage',    filter.selectedPeriod),
      Converters: sumGroup(groupedRows.Converters, 'Converters', filter.selectedPeriod),
    }
  }, [groupedRows, filter.selectedPeriod])

  // ── Chart data ────────────────────────────────────────────────────────
  // Top-10 by net profit (positive bars) + bottom-10 by net loss (negative
  // bars), combined into one chart. Gives the user instant visibility into
  // who's earning and who's bleeding.
  const profitChartData = useMemo(() => {
    // Assets whose net profit is unknowable are excluded rather than plotted
    // at zero — a zero-height bar in a "top profitable / loss-making" chart
    // reads as "breaks even", which is a claim the data does not support.
    // With capital costs unavailable this leaves the chart empty, and the
    // section below hides itself, which is the honest outcome.
    const known = sortedAssets.filter(
      (r): r is AggregatedAssetRow & { net_profit_eur: number } => r.net_profit_eur != null,
    )
    const top = known
      .filter(r => r.net_profit_eur > 0)
      .slice(0, 10)
      .map(r => ({ name: r.name, value: r.net_profit_eur, carrier: r.carrier, group: r.group }))
    const bottom = [...known]
      .filter(r => r.net_profit_eur < 0)
      .sort((a, b) => a.net_profit_eur - b.net_profit_eur)  // most-negative first
      .slice(0, 10)
      .map(r => ({ name: r.name, value: r.net_profit_eur, carrier: r.carrier, group: r.group }))
    return [...top, ...bottom]
  }, [sortedAssets])

  // LCOE / LCOS bars per asset, sorted ascending so cheapest at the top.
  // Hide assets without a defined LCOE (zero-energy → undefined ratio).
  const lcoeChartData = useMemo(() => {
    return sortedAssets
      .filter(r => r.lcoe_or_lcos != null && r.energy_mwh > 1e-6)
      .map(r => ({
        name: r.name,
        value: r.lcoe_or_lcos!,
        carrier: r.carrier,
        group: r.group,
        kind: r.group === 'Storage' ? 'LCOS' : r.group === 'Converters' ? 'LCOX' : 'LCOE',
      }))
      .sort((a, b) => a.value - b.value)
      .slice(0, 25)
  }, [sortedAssets])

  // ── CSV export ────────────────────────────────────────────────────────
  // Single export covering every asset + every period (long-form), plus the
  // current view's columns. Long-form makes the file easy to pivot in Excel.
  const onExportCSV = () => {
    const rows: unknown[][] = []
    for (const r of allRows) {
      // Horizon-wide row first.
      rows.push([
        r.group, r.name, r.carrier, r.bus, 'Total',
        r.energy_mwh.toFixed(2),
        // Withheld on an integer solve: an empty cell, never 0.
        r.revenue_eur != null ? r.revenue_eur.toFixed(2) : '',
        r.charge_cost_eur != null ? r.charge_cost_eur.toFixed(2) : '',
        r.vom_cost_eur.toFixed(2),
        (r.wear_cost_eur ?? 0).toFixed(2),
        // Empty cell, never "0.00": a spreadsheet SUM over this column must
        // not silently absorb an unavailable capital cost as a zero.
        r.fixed_cost_eur != null ? r.fixed_cost_eur.toFixed(2) : '',
        r.net_profit_eur != null ? r.net_profit_eur.toFixed(2) : '',
        r.lcoe_or_lcos != null ? r.lcoe_or_lcos.toFixed(4) : '',
        r.spread_or_avg_price != null ? r.spread_or_avg_price.toFixed(4) : '',
      ])
      // One row per period, when available.
      for (const pe of r.by_period) {
        rows.push([
          r.group, r.name, r.carrier, r.bus, String(pe.period),
          pe.energy_mwh.toFixed(2),
          pe.revenue_eur != null ? pe.revenue_eur.toFixed(2) : '',
          pe.charge_cost_eur != null ? pe.charge_cost_eur.toFixed(2) : '',
          pe.vom_cost_eur.toFixed(2),
          (pe.wear_cost_eur ?? 0).toFixed(2),
          pe.fixed_cost_eur != null ? pe.fixed_cost_eur.toFixed(2) : '',
          pe.net_profit_eur != null ? pe.net_profit_eur.toFixed(2) : '',
          pe.lcoe_or_lcos != null ? pe.lcoe_or_lcos.toFixed(4) : '',
          '',
        ])
      }
    }
    downloadCSV(
      'asset_economics.csv',
      [
        'group', 'asset', 'carrier', 'bus', 'period',
        'energy_mwh', 'revenue_eur', 'charge_cost_eur',
        'vom_cost_eur', 'wear_cost_eur', 'fixed_cost_eur',
        'net_profit_eur', 'lcoe_lcos_eur_per_mwh', 'spread_or_avg_price_eur_per_mwh',
      ],
      rows,
    )
  }

  // ── Render ────────────────────────────────────────────────────────────
  if (isLoading) {
    return <div className="p-6 text-center text-xs text-muted">Loading…</div>
  }
  if (isError) {
    // The whole view failed: never "not solved" (GK B S1).
    return (
      <p data-testid="economics-unreadable" className="p-6 text-center text-xs text-muted">
        The economics could not be read. Try again in a moment.
      </p>
    )
  }
  if (!displayed) {
    return (
      <NotSolved what="Asset economics" why="They need its dispatch and bus prices." />
    )
  }
  if (!payload) {
    // The asset economics could not be read, or were not run beside an LCOH that was (GK B E1).
    return (
      <div data-testid="results-view-economics" {...bindingMark} className="flex flex-col gap-5 p-5 overflow-y-auto h-full text-sm">
        {displayed.binding.asset_economics_state === 'unreadable'
          ? (
            <p data-testid="economics-assets-unreadable" className="text-xs text-muted">
              The asset economics could not be read. Try again in a moment.
            </p>
          )
          : <NotSolved what="Asset economics" why="They need its dispatch and bus prices." bare />}
        {lcohSection}
      </div>
    )
  }
  if (allRows.length === 0) {
    return (
      <div data-testid="results-view-economics" {...bindingMark} className="p-6 text-center text-xs text-muted">
        The solved network has no generators, storage units, stores or converters to evaluate.
      </div>
    )
  }

  const periodLabel = filter.selectedPeriod != null ? ` (period ${filter.selectedPeriod})` : ''

  return (
    <div data-testid="results-view-economics" {...bindingMark} className="flex flex-col gap-5 p-5 overflow-y-auto h-full text-sm results-scroll-clear [&>*]:shrink-0">

      {/* ── Capital costs unavailable ─────────────────────────────────── */}
      {/* Deliberately a banner and not an early return: the resolver's failure
          says nothing about revenue, energy or variable costs, and blanking a
          working half of the tab would trade one wrong impression for another.
          Copy follows AggregatedOverview's partial-payload guard and
          shared.tsx's WindowCapBanner — a plain statement of what happened and
          what it means for the numbers on screen, not an alarm. */}
      {!costsAvailable && (
        <div className="rounded border border-warn/40 bg-warn/5 px-3 py-2 text-[11px] text-warn">
          <span className="font-semibold">Capital costs are unavailable.</span>{' '}
          The capital-cost resolver failed for this run, so fixed cost, FOM, net
          profit and LCOE / LCOS could not be computed — they are shown as
          “{COST_UNAVAILABLE}” rather than as zero. Revenue, energy delivered
          and variable costs are unaffected and remain accurate. Re-run the
          solve; if this persists it is a bug rather than a setting, and the
          reason is in <span className="font-mono">pypsa-gui.log</span>.
        </div>
      )}

      {/* ── KPI strip ──────────────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between mb-2 gap-3 flex-wrap">
          <h3 className="text-h3 font-semibold text-text">
            Portfolio economics{periodLabel}
            {carrierFilter.isFiltered && (
              <span className="ml-2 text-[10.5px] font-normal text-muted">
                · filtered to {carrierFilter.selectedCarrier}
              </span>
            )}
          </h3>
          <div className="flex items-center gap-3 flex-wrap">
            <CarrierFilter {...bindCarrierFilter(carrierFilter, availableCarriers)} label="Carrier" />
            <span className="text-[10px] text-muted">
              {/* "0 profitable · 0 loss-making" is exactly the reading a
                  null-summing count would produce, and it looks like a
                  finding rather than a gap. Say what is actually known. */}
              {priceLimit
                ? `${allRows.length} assets · profitability ${withheldCell(priceLimit)}`
                : costsAvailable
                ? `${kpis.profitable} profitable · ${kpis.unprofitable} loss-making · ${allRows.length} total`
                : `${allRows.length} assets · profitability ${COST_UNAVAILABLE}`}
            </span>
          </div>
        </div>
        <div className="grid gap-3 grid-cols-2 md:grid-cols-4">
          <KPI accent label="Total revenue"
               value={kpis.revenue != null ? fmtCurrency(kpis.revenue) : '—'}
               sub="Σ dispatch × bus marginal price"
               {...(kpis.revenue == null ? withheld : {})}
               hint="Annualised market revenue across every generator, storage unit and store. Storage uses discharge revenue only (charge cost is booked separately)." />
          <KPI label="Fixed cost"
               value={kpis.fixed != null ? fmtCurrency(kpis.fixed) : COST_UNAVAILABLE}
               sub={kpis.fixed != null
                 ? 'annualised CAPEX + fixed O&M (gens + storage)'
                 : 'capital-cost resolver failed — see the note above'}
               hint="Σ ((overnight × annuity, or capital_cost) + fom_cost) × p_nom_opt over generators, storage units, stores and converters (electrolysers / heat pumps / P2X) — the fixed cost the LP objective actually paid (PyPSA's periodized_cost). FOM is shown separately in the table but is already part of this figure. Reconciles EXACTLY with the Dispatch tab's CAPEX (annuitised) KPI — measured Δ 0.00. It does NOT match Capacity expansion's cost_breakdown.capex, which also includes line and transformer CAPEX and is several times larger. Shown as 'unavailable' rather than 0 when the capital-cost resolver fails." />
          <KPI label="Variable cost"
               value={fmtCurrency(kpis.vom + (kpis.charge_cost ?? 0))}
               sub={kpis.charge_cost == null
                 // VOM alone, labelled as such: the charge cost is withheld.
                 ? `VOM only. ${withheldTotalNote('charge cost', priceLimit)}`
                 : kpis.charge_cost > 0
                 ? `VOM ${fmtCurrency(kpis.vom)} + charge ${fmtCurrency(kpis.charge_cost)}`
                 : 'Σ dispatch × marginal_cost'}
               hint="Σ |p| × marginal_cost, plus a committed unit's stand-by, start and stop costs. For storage assets this also includes the cost of charging energy (charge_mwh × bus price) — the market price paid to fill the reservoir." />
          <KPI label="Net profit"
               value={kpis.net != null ? fmtCurrency(kpis.net) : COST_UNAVAILABLE}
               {...(kpis.net == null && priceLimit ? withheld : {})}
               sub={kpis.net == null && !priceLimit
                 ? 'needs fixed cost, which could not be computed'
                 : kpis.profitMarginPct != null
                 ? `margin ${kpis.profitMarginPct >= 0 ? '' : '−'}${Math.abs(kpis.profitMarginPct).toFixed(1)}% · = revenue − ${(kpis.charge_cost ?? 0) > 0 ? 'charge − ' : ''}vom − ${kpis.wear > 0 ? 'cell wear − ' : ''}fixed`
                 : `= revenue − ${(kpis.charge_cost ?? 0) > 0 ? 'charge − ' : ''}vom − ${kpis.wear > 0 ? 'cell wear − ' : ''}fixed`}
               deltaState={kpis.net == null ? 'warn' : kpis.net > 0 ? 'ok' : kpis.net < 0 ? 'err' : undefined}
               hint="Sum of per-asset net profits (revenue − charge − VOM − cell wear − fixed). Margin = net ÷ revenue. Negative means the portfolio doesn't recover its annualised costs at market prices." />
        </div>
        <div className="mt-3 grid gap-3 grid-cols-2 md:grid-cols-4">
          <KPI label="Energy delivered"
               value={fmtEnergy(kpis.energy)}
               sub="MWh sold into the market (Σ p+ × weight)"
               hint="Σ dispatch × weight. For storage, this is the discharged energy (positive p only) — charge MWh isn't double-counted." />
          <KPI label="Charge cost (storage)"
               value={kpis.charge_cost != null ? fmtCurrency(kpis.charge_cost) : '—'}
               sub="market price paid to fill"
               {...(!hasStorage
                 ? { state: 'not_applicable' as const, reason: 'This network has no storage.' }
                 : kpis.charge_cost == null ? withheld
                 : Math.abs(kpis.charge_cost) > 1e-3 ? {} : { state: 'zero' as const })}
               hint="Σ charge_mwh × bus price across every storage asset. Zero on networks without storage. Subtracts directly from storage revenue in the net-profit roll-up." />
          <KPI label={figureName('system_cost_per_mwh')}
               value={kpis.sysLcoe != null
                 ? `${kpis.sysLcoe.toFixed(2)} €/MWh`
                 : costsAvailable ? '—' : COST_UNAVAILABLE}
               sub={`(Σ fixed + vom + ${kpis.wear > 0 ? 'cell wear + ' : ''}charge) / Σ energy`}
               {...(nothingDispatched ? NOTHING_DISPATCHED
                 : kpis.sysLcoe == null && kpis.charge_cost == null ? withheld : {})}
               hint={`${figureTag('system_cost_per_mwh')}: ${figureBasis('system_cost_per_mwh')} The avg capture price needs to exceed it for the portfolio to recover costs.`} />
          <KPI label="Avg capture price"
               value={kpis.avgCapture != null ? `${kpis.avgCapture.toFixed(2)} €/MWh` : '—'}
               sub="Σ revenue / Σ energy delivered"
               {...(nothingDispatched ? NOTHING_DISPATCHED
                 : kpis.avgCapture == null && kpis.revenue == null ? withheld : {})}
               hint="Volume-weighted average price the portfolio earned on delivered MWh (discharge for storage). Compare to the system cost per MWh delivered: capture above it means market prices cover production cost on average." />
        </div>
        {/* The backend's own framing of a near-zero net profit: an extendable
            asset at an interior optimum earns ≈ zero BY CONSTRUCTION. Said
            here, beside the number, not only in a chat reading note. */}
        {(payload?.reading_notes?.length ?? 0) > 0 && (
          <p className="mt-3 text-[11px] text-muted border border-border rounded px-2 py-1"
             data-testid="economics-reading-notes">
            {payload!.reading_notes!.join(' ')}
          </p>
        )}
      </section>

      {/* ── Top profit / loss chart ───────────────────────────────────── */}
      {profitChartData.length > 0 && (
        <ChartFrame
          title="Top profitable & loss-making assets"
          hint="Bar height is net profit. Green is above 0, red is below."
          right={<ChartActions chartRef={profitChartRef} onExportCSV={onExportCSV} filename={`asset_economics_profit${filter.selectedPeriod != null ? `_${filter.selectedPeriod}` : ''}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`} 
            report={{
              view: 'economics', unit: 'EUR',
              figure: `profit${filter.selectedPeriod != null ? `_${filter.selectedPeriod}` : ''}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`.slice(0, 64),
              period: filter.selectedPeriod != null ? String(filter.selectedPeriod) : null,
              columns: ['asset','net_profit_eur','carrier','group'], rows: profitChartData.map(r => [r.name, r.value, r.carrier, r.group]),
            }} />}
        >
          <div ref={profitChartRef}>
            <ResponsiveContainer width="100%" height={CHART_HEIGHT.lg}>
              <BarChart data={profitChartData} margin={{ top: 18, right: 20, left: 30, bottom: 60 }}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis dataKey="name" {...CHART_AXIS} angle={-30} textAnchor="end" height={80} interval={0} />
                <YAxis {...CHART_AXIS} label={yAxisLabel('€')}
                  tickFormatter={(v: number) => fmtCurrency(v, 0)} />
                <RTooltip {...CHART_TOOLTIP}
                  formatter={(v: number) => [fmtCurrency(v), 'Net profit']} />
                <Bar dataKey="value">
                  {profitChartData.map((row, i) => (
                    <Cell key={i} fill={row.value > 0 ? 'var(--color-success)' : 'var(--color-danger)'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      )}

      {/* ── LCOE / LCOS bar chart ─────────────────────────────────────── */}
      {lcoeChartData.length > 0 && (
        <ChartFrame
          title="Per-asset LCOE / LCOS"
          hint="Ranked low → high. Storage shows LCOS (includes charging electricity cost). Electrolysers are Link components and their LCOH is in the Hydrogen panel below, so an H₂ storage bar here is a different asset, not the electrolyser."
          right={<ChartActions chartRef={lcoeChartRef} onExportCSV={onExportCSV} filename={`asset_lcoe_lcos${filter.selectedPeriod != null ? `_${filter.selectedPeriod}` : ''}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`} 
            report={{
              view: 'economics', unit: 'EUR/MWh',
              figure: `lcoe${filter.selectedPeriod != null ? `_${filter.selectedPeriod}` : ''}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`.slice(0, 64),
              period: filter.selectedPeriod != null ? String(filter.selectedPeriod) : null,
              columns: ['asset','eur_per_mwh','measure','carrier','group'], rows: lcoeChartData.map(r => [r.name, r.value, r.kind, r.carrier, r.group]),
            }} />}
        >
          <div ref={lcoeChartRef}>
            <ResponsiveContainer width="100%" height={Math.max(CHART_HEIGHT.lg, lcoeChartData.length * 22)}>
              <BarChart data={lcoeChartData} layout="vertical" margin={{ top: 18, right: 30, left: 100, bottom: 5 }}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis type="number" {...CHART_AXIS} label={yAxisLabel('€/MWh')} />
                <YAxis dataKey="name" type="category" width={150}
                  tick={{ fontSize: 9, fill: 'var(--color-axis)' }}
                  stroke="var(--color-grid)" tickLine={false} />
                <RTooltip {...CHART_TOOLTIP}
                  formatter={(v: number, _n: string, ctx: { payload?: { kind?: string } }) =>
                    [`${v.toFixed(2)} €/MWh`, ctx.payload?.kind ?? 'LCOE']} />
                <Legend {...CHART_LEGEND} />
                <Bar dataKey="value" name="€/MWh">
                  {lcoeChartData.map((row, i) => (
                    <Cell key={i} fill={colourForCarrier(row.carrier, i)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      )}

      {/* ── Per-asset / per-group table ───────────────────────────────── */}
      <ChartFrame
        title={view === 'groups' ? 'By asset group' : 'By individual asset'}
        hint={view === 'groups' ? 'Click a group to expand individual assets.' : 'Click an asset to expand per-period breakdown.'}
        count={view === 'groups' ? 3 : sortedAssets.length}
        right={
          <div className="flex items-center gap-3">
            <Seg
              value={view}
              onChange={setView}
              options={[
                { value: 'groups', label: 'Groups' },
                { value: 'assets', label: 'Assets' },
              ]}
            />
            {view === 'assets' && (
              <Seg
                value={sortKey}
                onChange={setSortKey}
                options={[
                  { value: 'net_profit', label: 'Net profit' },
                  { value: 'lcoe',       label: 'LCOE/LCOS' },
                  { value: 'revenue',    label: 'Revenue' },
                  { value: 'energy',     label: 'Energy' },
                ]}
              />
            )}
            {view === 'assets' && (
              <button
                onClick={() => setSortDesc(s => !s)}
                title="Toggle ascending / descending"
                className="text-[10px] text-muted hover:text-text px-1"
              >
                {sortDesc ? '↓ desc' : '↑ asc'}
              </button>
            )}
          </div>
        }
      >
        <div className="border border-border rounded overflow-auto max-h-[600px]">
          <table className="w-full text-xs border-collapse" style={{ minWidth: 1100 }}>
            <thead className="sticky top-0 bg-bg-2 z-10">
              <tr className="border-b border-border">
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Asset</th>
                <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Capacity</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Capacity factor = dispatched energy / (capacity × modelled hours). Generators only.">Cap. factor</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Energy</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Revenue</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Storage only — cost to charge from the market.">Charge cost</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Σ |output| × running cost.">VOM</th>
                {showWear && <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Batteries only — what sizing charged for replacing worn cells earlier than their stated life. A cost of the plan, not a payment.">Cell wear</th>}
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Fixed cost: (yearly capital cost + fixed O&M) × optimised capacity × years in service — annuitised CAPEX plus fixed O&M, what the LP objective paid.">Fixed</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Net profit</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="LCOE for generators, LCOS for storage, and for converters the all-in cost per MWh of output — capital + VOM + the energy bought. That last one matches the LCOH panel exactly.">LCOE/LCOS</th>
                <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Avg price for generators (€/MWh sold); discharge−charge spread for storage.">Spread / avg €</th>
              </tr>
            </thead>
            <tbody>
              {view === 'groups' ? (
                (['Renewables', 'Thermal', 'Storage', 'Converters'] as GroupKey[]).map(g => {
                  const total = groupTotals[g]
                  const rows = groupedRows[g]
                  if (rows.length === 0) return null
                  const open = openGroups.has(g)
                  return (
                    <GroupSection
                      key={g}
                      groupKey={g}
                      open={open}
                      onToggle={() => {
                        setOpenGroups(s => {
                          const n = new Set(s); n.has(g) ? n.delete(g) : n.add(g); return n
                        })
                      }}
                      total={total}
                      assets={
                        // When the group is open, respect the active period
                        // projection (so the inner rows match the strip).
                        filter.selectedPeriod != null
                          ? rows.map(r => projectedRows.find(p => p.name === r.name) ?? r)
                          : rows
                      }
                      openAssets={openAssets}
                      setOpenAssets={setOpenAssets}
                      isMultiPeriod={payload.is_multi_period}
                      selectedPeriod={filter.selectedPeriod}
                      costsAvailable={costsAvailable}
                      showWear={showWear}
                      priceLimit={priceLimit}
                    />
                  )
                })
              ) : (
                sortedAssets.map(r => {
                  const aOpen = openAssets.has(r.name)
                  return (
                    <AssetRow
                      key={r.name}
                      row={r}
                      open={aOpen}
                      onToggle={() => {
                        setOpenAssets(s => {
                          const n = new Set(s); n.has(r.name) ? n.delete(r.name) : n.add(r.name); return n
                        })
                      }}
                      isMultiPeriod={payload.is_multi_period}
                      // When period is selected, hide the period-rollout
                      // since we're already viewing one period.
                      showByPeriod={filter.selectedPeriod == null}
                      costsAvailable={costsAvailable}
                      showWear={showWear}
                      priceLimit={priceLimit}
                    />
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </ChartFrame>

      {/* ── Hydrogen LCOH (Link-based electrolysers) ──────────────────── */}
      {/* Moved here from above the per-asset table so the user reads
          electrolyser link economics immediately alongside the gen/storage
          economics. Same time basis (horizon-scaled CAPEX) so the €/MWh
          numbers are directly comparable to LCOS/LCOE rows above. */}
      {lcohSection}

      {/* ── Methodology note ──────────────────────────────────────────── */}
      <details className="border border-border rounded text-[11px]">
        <summary className="px-3 py-2 cursor-pointer text-muted hover:text-text">
          Methodology — how revenue, profit, LCOE and LCOS are computed
        </summary>
        <div className="px-3 py-2 space-y-2 text-text/80 leading-relaxed">
          <p>
            <span className="font-mono">revenue</span> = Σₜ p[t] × marginal_price[bus, t] × weight[t]. Storage assets only count
            <span className="font-mono"> max(p[t], 0)</span> (discharge); charging power generates
            <span className="font-mono"> charge_cost</span> instead.
          </p>
          <p>
            <span className="font-mono">vom_cost</span> = Σₜ |output[t]| × running cost × weight[t]. For generators the absolute value
            matches the dispatch sign convention; storage applies the running cost to discharge only (PyPSA's standard formulation).
          </p>
          <p>
            <span className="font-mono">cell wear</span> (batteries) = what sizing charged for replacing cells that their use wears out before
            their stated life. It is a cost of the plan, not a payment, so it is not in the investment case, which books the replacement itself.
          </p>
          <p>
            <span className="font-mono">fixed_cost</span> = (yearly capital cost + fixed O&M) × optimised capacity × the years the asset is in service. The yearly capital cost is already annualised
            (overnight × annuity if you typed an overnight cost) and the LP objective adds fixed O&M on top of it, so this equals the
            LP-objective contribution; Fixed O&amp;M is the O&M share of it, shown separately, not an extra.
            Σ fixed_cost across this table reconciles exactly with the Dispatch tab's <span className="font-mono">CAPEX (annuitised)</span> KPI.
            It is deliberately smaller than Capacity expansion's <span className="font-mono">cost_breakdown.capex</span>, which also
            counts line and transformer CAPEX — this tab covers only generators, storage units, stores and converters.
          </p>
          <p>
            When the capital-cost resolver fails, every figure derived from it — fixed_cost, FOM, net_profit, LCOE / LCOS — is
            reported as “{COST_UNAVAILABLE}” rather than as zero, here and in the CSV export. A zero would be indistinguishable
            from a genuinely free asset.
          </p>
          <p>
            <span className="font-mono">net_profit</span> = revenue − charge_cost − vom_cost − cell wear − fixed_cost. Negative means the
            asset doesn't recover its annualised costs at market prices — common for must-run thermal or for storage that's
            sized for reliability rather than arbitrage.
          </p>
          <p>
            <span className="font-mono">LCOE</span> (generators) = (fixed_cost + vom_cost) / energy_dispatched.
            <span className="font-mono"> LCOS</span> (storage) = (fixed_cost + vom_cost + cell wear + charge_cost) / discharge_mwh — every
            MWh delivered into the market has to pay for the asset itself plus the electricity it consumed to fill the reservoir.
          </p>
          <p>
            Weighting: snapshot_weightings.objective × investment_period_weightings.years — same convention used by
            n.statistics() and elsewhere in this Results panel. Multi-period runs distribute fixed_cost across periods in
            proportion to each period's <span className="font-mono">years</span> weight.
          </p>
        </div>
      </details>
    </div>
  )
}

// ── Group section ────────────────────────────────────────────────────────
function GroupSection({
  groupKey, open, onToggle, total, assets, openAssets, setOpenAssets,
  isMultiPeriod, selectedPeriod, costsAvailable, showWear, priceLimit,
}: {
  groupKey: GroupKey
  open: boolean
  onToggle: () => void
  total: AggregatedAssetRow
  assets: AggregatedAssetRow[]
  openAssets: Set<string>
  setOpenAssets: (updater: (prev: Set<string>) => Set<string>) => void
  isMultiPeriod: boolean
  selectedPeriod: number | string | null
  // Needed because a null LCOE has TWO meanings — "zero energy, ratio
  // undefined" (render `—`) and "capital costs unavailable" (render the
  // marker). The value alone cannot tell them apart.
  costsAvailable: boolean
  showWear: boolean
  // Set on an integer solve: a null price-based figure reads withheldCell.
  priceLimit?: string
}) {
  return (
    <>
      <tr
        onClick={onToggle}
        className="bg-bg-2 cursor-pointer border-b border-border hover:bg-panel"
      >
        <td className="px-2 py-1.5 font-semibold text-text">
          <div className="flex items-center gap-1.5">
            {open ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
            {groupKey}
          </div>
        </td>
        <td className="px-2 py-1 text-[10px] text-muted">{assets.length} asset{assets.length === 1 ? '' : 's'}</td>
        <td className="px-2 py-1 text-right text-[10px] text-muted">{total.capacity_label}</td>
        <td className="px-2 py-1 text-right text-[10px] text-muted">—</td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">{fmtEnergy(total.energy_mwh)}</td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {total.revenue_eur != null ? fmtCurrency(total.revenue_eur) : <Withheld reason={priceLimit ?? ''} />}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {total.charge_cost_eur == null ? <Withheld reason={priceLimit ?? ''} />
            : total.charge_cost_eur > 0 ? fmtCurrency(total.charge_cost_eur) : '—'}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">{fmtCurrency(total.vom_cost_eur)}</td>
        {showWear && <td className="px-2 py-1 text-right font-mono text-[11px]">{total.wear_cost_eur ? fmtCurrency(total.wear_cost_eur) : '—'}</td>}
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {total.fixed_cost_eur != null ? fmtCurrency(total.fixed_cost_eur) : <Unavailable />}
        </td>
        <td className="px-2 py-1 text-right"><ProfitChip value={total.net_profit_eur} priceLimit={priceLimit} /></td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {total.lcoe_or_lcos != null ? `${total.lcoe_or_lcos.toFixed(2)} €/MWh`
            : priceLimit && priceBasedLcoe(groupKey) ? <Withheld reason={priceLimit} />
            : costsAvailable ? '—' : <Unavailable />}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {total.spread_or_avg_price != null ? `${total.spread_or_avg_price.toFixed(2)} €/MWh`
            : priceLimit ? <Withheld reason={priceLimit} /> : '—'}
        </td>
      </tr>
      {open && assets.map((r, i) => {
        const aOpen = openAssets.has(r.name)
        return (
          <AssetRow
            key={r.name}
            row={r}
            indent
            zebra={i % 2 === 0}
            open={aOpen}
            onToggle={() => setOpenAssets(s => {
              const n = new Set(s); n.has(r.name) ? n.delete(r.name) : n.add(r.name); return n
            })}
            isMultiPeriod={isMultiPeriod}
            showByPeriod={selectedPeriod == null}
            costsAvailable={costsAvailable}
            showWear={showWear}
            priceLimit={priceLimit}
          />
        )
      })}
    </>
  )
}

// ── Asset row + (optional) per-period sub-table ───────────────────────────
function AssetRow({
  row, indent = false, zebra = false, open, onToggle, isMultiPeriod, showByPeriod,
  costsAvailable, showWear, priceLimit,
}: {
  row: AggregatedAssetRow
  indent?: boolean
  zebra?: boolean
  open: boolean
  onToggle: () => void
  isMultiPeriod: boolean
  showByPeriod: boolean
  costsAvailable: boolean
  showWear: boolean
  priceLimit?: string
}) {
  const lcoeWithheld = !!priceLimit && priceBasedLcoe(row.group)
  const expandable = isMultiPeriod && showByPeriod && row.by_period.length > 0
  return (
    <>
      <tr
        onClick={expandable ? onToggle : undefined}
        className={`border-b border-border/40 ${zebra ? 'bg-bg' : 'bg-panel/60'}
          ${expandable ? 'cursor-pointer hover:bg-panel' : ''}`}
      >
        <td className={`px-2 py-1 font-mono text-[11px] ${indent ? 'pl-6' : ''}`}>
          <div className="flex items-center gap-1">
            {expandable && (open ? <ChevronDown size={9} className="text-muted" /> : <ChevronRight size={9} className="text-muted" />)}
            <span>{row.name}</span>
          </div>
        </td>
        <td className="px-2 py-1 text-[11px] text-muted">{row.carrier || '—'}</td>
        <td className="px-2 py-1 text-right text-[11px] text-muted">{row.capacity_label}</td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.capacity_factor != null ? `${(row.capacity_factor * 100).toFixed(0)}%` : '—'}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">{fmtEnergy(row.energy_mwh)}</td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.revenue_eur != null ? fmtCurrency(row.revenue_eur) : <Withheld reason={priceLimit ?? ''} />}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.charge_cost_eur == null ? <Withheld reason={priceLimit ?? ''} />
            : row.charge_cost_eur > 0 ? fmtCurrency(row.charge_cost_eur) : '—'}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">{fmtCurrency(row.vom_cost_eur)}</td>
        {showWear && <td className="px-2 py-1 text-right font-mono text-[11px]">{row.wear_cost_eur ? fmtCurrency(row.wear_cost_eur) : '—'}</td>}
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.fixed_cost_eur != null ? fmtCurrency(row.fixed_cost_eur) : <Unavailable />}
        </td>
        <td className="px-2 py-1 text-right"><ProfitChip value={row.net_profit_eur} priceLimit={priceLimit} /></td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.lcoe_or_lcos != null ? `${row.lcoe_or_lcos.toFixed(2)} €/MWh`
            : lcoeWithheld ? <Withheld reason={priceLimit!} />
            : costsAvailable ? '—' : <Unavailable />}
        </td>
        <td className="px-2 py-1 text-right font-mono text-[11px]">
          {row.spread_or_avg_price != null ? `${row.spread_or_avg_price.toFixed(2)} €/MWh`
            : priceLimit ? <Withheld reason={priceLimit} /> : '—'}
        </td>
      </tr>
      {expandable && open && (
        <tr className="bg-bg-2/50 border-b border-border/40">
          <td colSpan={showWear ? 13 : 12} className="px-4 py-2">
            <div className="text-[10px] text-muted mb-1.5 uppercase tracking-wider">
              Per-period breakdown
            </div>
            <table className="w-full text-[10.5px] border-collapse">
              <thead>
                <tr className="border-b border-border/40">
                  <th className="text-left  px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Period</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Energy</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Revenue</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Charge cost</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">VOM</th>
                  {showWear && <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Cell wear</th>}
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Fixed</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">Net profit</th>
                  <th className="text-right px-2 py-0.5 text-muted font-semibold uppercase tracking-wider">LCOE/LCOS</th>
                </tr>
              </thead>
              <tbody>
                {row.by_period.map(pe => (
                  <tr key={String(pe.period)} className="border-b border-border/20">
                    <td className="px-2 py-0.5 font-mono">{pe.period}</td>
                    <td className="px-2 py-0.5 text-right font-mono">{fmtEnergy(pe.energy_mwh)}</td>
                    <td className="px-2 py-0.5 text-right font-mono">
                      {pe.revenue_eur != null ? fmtCurrency(pe.revenue_eur) : <Withheld reason={priceLimit ?? ''} />}
                    </td>
                    <td className="px-2 py-0.5 text-right font-mono">
                      {pe.charge_cost_eur == null ? <Withheld reason={priceLimit ?? ''} />
                        : pe.charge_cost_eur > 0 ? fmtCurrency(pe.charge_cost_eur) : '—'}
                    </td>
                    <td className="px-2 py-0.5 text-right font-mono">{fmtCurrency(pe.vom_cost_eur)}</td>
                    {showWear && <td className="px-2 py-0.5 text-right font-mono">{pe.wear_cost_eur ? fmtCurrency(pe.wear_cost_eur) : '—'}</td>}
                    <td className="px-2 py-0.5 text-right font-mono">
                      {pe.fixed_cost_eur != null ? fmtCurrency(pe.fixed_cost_eur) : <Unavailable />}
                    </td>
                    <td className="px-2 py-0.5 text-right"><ProfitChip value={pe.net_profit_eur} priceLimit={priceLimit} /></td>
                    <td className="px-2 py-0.5 text-right font-mono">
                      {pe.lcoe_or_lcos != null ? `${pe.lcoe_or_lcos.toFixed(2)} €/MWh`
                        : lcoeWithheld ? <Withheld reason={priceLimit!} />
                        : costsAvailable ? '—' : <Unavailable />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </>
  )
}

// ── LCOH section ────────────────────────────────────────────────────────────
// Levelised Cost of Hydrogen, integrated into the Economics tab so it lives
// alongside per-asset LCOE/LCOS instead of in a separate Hydrogen tab. The
// section picks the period slice from `useResultsFilter()`:
//   • 'all' (Aggregated)            → fleet horizon LCOH + per-link horizon LCOH
//   • specific period (e.g. 2026)   → fleet period LCOH + per-link period LCOH
// When the user picks a period AND the network is multi-period AND the
// payload carries `by_period`, we substitute that period's values into the
// table. Backwards-compatible: single-period networks see only the horizon
// view (which collapses to the same numbers).

function LcohSection({ lcoh, state }: { lcoh: EconomicsParts['lcoh']; state?: PartState }) {
  const filter = useResultsFilter()
  if (state === 'unreadable') {
    // GK B S1: an LCOH that could not be read is not "no electrolysers" (the section used to hide).
    return (
      <p data-testid="economics-lcoh-unreadable" className="text-xs text-muted">
        The hydrogen cost (LCOH) could not be read. Try again in a moment.
      </p>
    )
  }
  // Links whose buses don't say whether they make hydrogen: without a word the figure would just be missing.
  const unsure = lcoh?.unsure_links?.length ? (
    <p data-testid="economics-lcoh-unsure" className="text-[11px] text-muted mb-2.5">{UNSURE_ELECTROLYSERS}{lcoh.unsure_links.join(', ')}.</p>
  ) : null
  if (!lcoh || lcoh.rows.length === 0) return unsure

  const isPeriod = filter.selectedPeriod != null && typeof filter.selectedPeriod === 'number'
  const periodInt = isPeriod ? (filter.selectedPeriod as number) : null

  // Pick fleet KPI source: horizon `total` (default) or the matching
  // by_period entry. The `total` object can be null on networks with no
  // production this run; guard for it.
  const fleet = lcoh.total
  const fleetPeriod = isPeriod && fleet?.by_period
    ? fleet.by_period.find(p => p.period === periodInt) ?? null
    : null
  const usePeriodView = !!fleetPeriod

  const fleetH2 = usePeriodView ? fleetPeriod!.h2_produced_mwh : (fleet?.h2_produced_mwh ?? 0)
  const fleetCapex = usePeriodView ? fleetPeriod!.capex_eur : (fleet?.capex_eur ?? 0)
  const fleetVom = usePeriodView ? fleetPeriod!.vom_cost_eur : (fleet?.vom_cost_eur ?? 0)
  const fleetElec = usePeriodView ? fleetPeriod!.electricity_cost_eur : (fleet?.electricity_cost_eur ?? 0)
  const fleetLcohMwh = usePeriodView ? fleetPeriod!.lcoh_eur_per_mwh_h2 : (fleet?.lcoh_eur_per_mwh_h2 ?? null)
  const fleetLcohKg = usePeriodView ? fleetPeriod!.lcoh_eur_per_kg_h2 : (fleet?.lcoh_eur_per_kg_h2 ?? null)

  const scopeLabel = usePeriodView ? `period ${periodInt}` : 'horizon (all periods)'
  const idle = idleElectrolysers(lcoh.rows, usePeriodView ? periodInt : null)

  return (
    <section>
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-h3 font-semibold text-text">
          Levelised Cost of Hydrogen (LCOH)
          <span className="ml-2 text-[10px] font-normal text-muted">{scopeLabel}</span>
        </h3>
        <span className="text-[10px] text-muted">
          {lcoh.rows.length} electrolyser{lcoh.rows.length === 1 ? '' : 's'}
        </span>
      </div>
      <p className="text-[11px] text-muted mb-2.5">
        LCOH = (fixed cost [annuitised CAPEX + fixed O&M] + variable OPEX + electricity input cost) ÷ H₂ produced.
        €/kg uses LHV-based 33.33 kWh/kg conversion. Covers electrolyser
        <span className="font-mono"> Link</span> components only — H₂ <em>storage</em> shows up as
        LCOS in the per-asset chart above (a different asset), and the Compare tab's
        “H2” carrier merges electrolyser + storage, so neither will match this number.
      </p>
      {fleet && (
        <div className="grid gap-3 grid-cols-2 md:grid-cols-4 mb-3">
          <KPI accent label="Fleet LCOH"
               value={fleetLcohMwh != null ? `${fleetLcohMwh.toFixed(1)} €/MWh` : '—'}
               sub={fleetLcohKg != null ? `${fleetLcohKg.toFixed(2)} €/kg` : ''}
               hint={`Σ (capex + opex + elec) ÷ Σ H₂ produced over ${scopeLabel}`} />
          <KPI label="H₂ produced"
               value={fmtEnergy(fleetH2)}
               sub={`across ${scopeLabel}`}
               hint="Σ p0_consume × efficiency × weights — output at bus1 in MWh_H2" />
          <KPI label="Fixed cost (CAPEX + FOM)"
               value={fmtCurrency(fleetCapex)}
               sub="electrolyser fleet"
               hint="Yearly capital cost plus fixed O&M, for the years each electrolyser is in service" />
          <KPI label="Electricity input cost"
               value={fmtCurrency(fleetElec)}
               sub="corrected bus0 price × consume"
               hint="Cost of electrons fed into the electrolysers, priced at merit-order (curtailment-subsidy-removed) bus duals — same correction the per-asset economics use" />
        </div>
      )}
      {fleetLcohMwh != null && idle.length > 0 && (
        <p data-testid="economics-lcoh-idle" className="text-[11px] text-muted mb-2.5">
          {idleElectrolysersNote(idle, usePeriodView ? periodInt : null)}
        </p>
      )}
      {unsure}
      <div className="rounded-card border border-border bg-bg overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-[11.5px] min-w-[900px]">
            <thead className="bg-bg-2 border-b border-border">
              <tr className="text-muted">
                <th className="text-left  py-1 px-3 font-medium">Link</th>
                <th className="text-right py-1 px-3 font-medium">Carrier</th>
                <th className="text-right py-1 px-3 font-medium">Capacity (MW)</th>
                <th className="text-right py-1 px-3 font-medium">η</th>
                <th className="text-right py-1 px-3 font-medium">H₂ produced</th>
                <th className="text-right py-1 px-3 font-medium" title="Annuitised CAPEX + fixed O&M">Fixed cost</th>
                <th className="text-right py-1 px-3 font-medium">VOM</th>
                <th className="text-right py-1 px-3 font-medium">Electricity</th>
                <th className="text-right py-1 px-3 font-medium">€/MWh_H₂</th>
                <th className="text-right py-1 px-3 font-medium">€/kg_H₂</th>
              </tr>
            </thead>
            <tbody>
              {lcoh.rows.map(r => {
                const periodRow = isPeriod && r.by_period
                  ? r.by_period.find(p => p.period === periodInt) ?? null
                  : null
                const useP = !!periodRow
                const h2 = useP ? periodRow!.h2_produced_mwh : r.h2_produced_mwh
                const cap = useP ? periodRow!.capex_eur : r.capex_eur
                const vom = useP ? periodRow!.vom_cost_eur : r.vom_cost_eur
                const elec = useP ? periodRow!.electricity_cost_eur : r.electricity_cost_eur
                const lcohMwh = useP ? periodRow!.lcoh_eur_per_mwh_h2 : r.lcoh_eur_per_mwh_h2
                const lcohKg = useP ? periodRow!.lcoh_eur_per_kg_h2 : r.lcoh_eur_per_kg_h2
                return (
                  <tr key={r.name} className="border-b border-border/40">
                    <td className="py-1 px-3 text-text font-mono">{r.name}</td>
                    <td className="py-1 px-3 text-right text-muted">{r.carrier || '—'}</td>
                    <td className="py-1 px-3 text-right font-mono text-text">{r.p_nom_opt_mw.toFixed(1)}</td>
                    <td className="py-1 px-3 text-right font-mono text-text">{r.efficiency.toFixed(2)}</td>
                    <td className="py-1 px-3 text-right font-mono text-text">{fmtEnergy(h2)}</td>
                    <td className="py-1 px-3 text-right font-mono text-muted">{fmtCurrency(cap)}</td>
                    <td className="py-1 px-3 text-right font-mono text-muted">{fmtCurrency(vom)}</td>
                    <td className="py-1 px-3 text-right font-mono text-muted">{fmtCurrency(elec)}</td>
                    <td className="py-1 px-3 text-right font-mono text-text">
                      {lcohMwh != null ? lcohMwh.toFixed(1) : '—'}
                    </td>
                    <td className="py-1 px-3 text-right font-mono text-text">
                      {lcohKg != null ? lcohKg.toFixed(2) : '—'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  )
}
