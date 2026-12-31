import { Fragment, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip as RTooltip, Cell, Legend,
} from 'recharts'
import { Download } from 'lucide-react'
import toast from 'react-hot-toast'
import { simulationApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import { financeApi } from '../../api/finance'
import { displayedResultsApi } from '../../api/displayedResults'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import FuelRunHours from './FuelRunHours'
import OperatingReserve from './OperatingReserve'
import { BatteryCellRows, UnbuiltBatteryNotes } from './investment/cellLife'
import { getObjectiveDecomposition, type ObjectiveDecomposition } from '../../api/results'
import { studyStale } from './investment/financeModel'
import type { Generator, Line as LineT, Link as LinkT, ShortLivedCells, StorageUnit, Store, Transformer } from '../../api/types'
import { fmtCurrency, fmtPower, fmtEnergy, downloadCSV, KPI, isRenewableCarrier, ChartActions,
  Seg, CHART_GRID, CHART_AXIS, CHART_TOOLTIP, CHART_LEGEND, yAxisLabel,
  COST_UNAVAILABLE, FIGURE_NOT_COMPUTED, ChartFrame, CHART_HEIGHT, carrierColour, chartFigure } from './shared'
import { useResultsFilter } from './filterContext'
import { useFilterableTable, TableSearchBox, SortHeader } from './useFilterableTable'
import { CarrierFilter, useCarrierFilter, bindCarrierFilter } from './CarrierFilter'
import { canonicaliseCarrier, type ComponentClass } from './carrierAliases'
import NotSolved from './NotSolved'
import ResultState from '../../components/ResultState'
import { retiredSize } from './retired'
import { CO2_PRICE_COST, CO2_REMOVAL_CREDIT, UNSERVED_PENALTY, co2UnreadWords, totalCostWords } from './headlineWords'
import { totalCostBasis } from './costBasis'
import { withheldCell } from './sectionWords'
import { NOT_RECORDED_KPI, NotRecordedNote } from './NotRecorded'
import { failedReadState } from '../../components/ResultState'

// ── Capacity Expansion tab ────────────────────────────────────────────────────
// Cost summary (KPIs + CAPEX-by-class chart) sits at the top. Below it, one
// table PER component class — generators (with Renewable/Conventional split),
// lines, transformers, storage units, stores, links — each showing the columns
// most useful for that class:
//   • build_year tells you WHEN the optimiser placed the investment (relevant
//     for myopic / perfect-foresight multi-period runs).
//   • length only matters for Lines.
//   • Stores measure capacity in MWh (energy), Storage Units in MW (power) +
//     max_hours → MWh.
// Each subsection auto-hides when its asset list is empty so a single-carrier
// network doesn't show 5 "No expansion" cards.

// Theme series tokens (chart theme, ui-modern 02), so the bars follow light / dark.
const COMPONENT_COLOR: Record<string, string> = {
  Generator:    'var(--color-carrier-wind)',
  StorageUnit:  'var(--color-carrier-storage)',
  Store:        'var(--color-series-5)',
  Link:         'var(--color-carrier-ccgt)',
  Line:         'var(--color-series-7)',
  Transformer:  'var(--color-carrier-load)',
}

// PyPSA stores most extendability attrs (build_year, p_nom_opt, …) on the
// component DataFrame; our TS types omit a few of them. Cast through unknown
// to read them without flooding every getter with `as { build_year?: number }`.
function attr<T = number>(obj: object, key: string): T | undefined {
  return (obj as unknown as Record<string, T | undefined>)[key]
}
function buildYear(obj: object): number | '' {
  const v = attr<number>(obj, 'build_year')
  return v == null || !Number.isFinite(v) ? '' : v
}

// Currency cell for a per-asset capex/capital_cost/savings figure that may be
// NaN — `costPerUnit` returns NaN (not null) for an asset whose upfront cost
// the backend could not resolve, specifically so it propagates through the
// arithmetic below (cc * delta, reduce sums) without widening every row type
// in this file to `number | null`. This is the ONE place that needs to
// become visible again: every table cell rendering a capex-derived number
// MUST go through this, never bare `fmtCurrency`, or an unresolved asset
// prints "—" (shared.tsx's existing "does not apply" marker — wrong word) or
// silently renders whatever `fmtCurrency`'s own non-finite fallback is.
type CostMode = 'annual' | 'lifetime'

/** The cost build-up in a sentence: the CO₂ lines only where the solve has them. The credit's bar goes down. */
const stackWords = (cost: { co2_cost?: number | null; co2_removal_credit?: number | null } | null | undefined, capex: string, plain: string) => {
  const total = 'the optimised Total annual system cost'
  const priced = `${capex}, other OPEX and the CO₂ price`
  if (cost?.co2_removal_credit) {
    const steps = cost.co2_cost ? priced : `${capex} and other OPEX`
    return `${steps} stack up; the CO₂ removal credit takes off its part. What is left is ${total}.`
  }
  return `${cost?.co2_cost ? priced : plain} stack up to ${total}.`
}

// The per-unit CAPEX column's heading. In annualised mode the cell is the
// asset's annual fixed cost (annuitised investment + FOM, `costPerUnit`), a
// per-year figure; in total-investment mode it is the upfront overnight
// cost (PV), which is not.
const perUnitCapexLabel = (mode: CostMode) =>
  mode === 'annual' ? 'CAPEX €/MW/yr' : 'CAPEX €/MW'

const fmtCapexCell = (v: number, digits = 1) =>
  Number.isFinite(v) ? fmtCurrency(v, digits) : COST_UNAVAILABLE

interface SizedRowBase {
  name: string
  carrier?: string
  initial: number
  optimal: number
  delta: number
  capital_cost: number
  capex: number
  build_year: number | ''
}
interface SizedLineRow extends SizedRowBase { length: number }
interface SizedStorageRow extends SizedRowBase { max_hours: number; optimal_energy: number }

// Retirements are the mirror: same shape but instead of (delta, capex) we
// track (retired, savings) — both stored as positive numbers so the table
// labels read naturally without negatives. Optimal is still the final
// capacity; initial - retired ≈ optimal.
interface RetiredRowBase {
  name: string
  carrier?: string
  initial: number
  optimal: number
  retired: number       // |delta|, positive
  capital_cost: number
  savings: number       // capital_cost × retired
  build_year: number | ''
}
interface RetiredLineRow extends RetiredRowBase { length: number }
interface RetiredStorageRow extends RetiredRowBase { max_hours: number; retired_energy: number }

const NO_STORAGE = { state: 'not_applicable' as const, reason: 'This network has no storage.' }

export default function CapacityExpansion() {
  const currentProject = useUIStore(s => s.currentProject)
  const filter = useResultsFilter()
  const capexChartRef = useRef<HTMLDivElement | null>(null)
  const waterfallChartRef = useRef<HTMLDivElement | null>(null)
  const perPeriodCapRef = useRef<HTMLDivElement | null>(null)
  const perPeriodClassRef = useRef<HTMLDivElement | null>(null)
  // A5.2: the cost breakdown and the economics by carrier as one bound view
  // (one solve, one binding), so a chat navigation can prove the figures shown.
  // The economics carry the market-accounting storage charge cost (bus_price ×
  // |charge|) — not in PyPSA statistics OPEX. Same source as Dispatch's
  // "Storage charge cost" so the two tabs can be reconciled without merging definitions.
  const { data: displayed, isLoading, isError, error: readError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'capex'),
    queryFn: displayedResultsApi.capex,
  })
  const cost = displayed?.data.cost_breakdown
  const econByCarrier = displayed?.data.economics_by_carrier

  const { data: generators = [], isSuccess: generatorsLoaded } = useQuery({ queryKey: nk(currentProject, 'generators'), queryFn: networkApi.getGenerators })
  const { data: storageUnits = [], isSuccess: storageUnitsLoaded } = useQuery({ queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits })
  const { data: stores = [], isSuccess: storesLoaded } = useQuery({ queryKey: nk(currentProject, 'stores'), queryFn: networkApi.getStores })
  const { data: links = [] }        = useQuery({ queryKey: nk(currentProject, 'links'),         queryFn: networkApi.getLinks })
  const { data: lines = [] }        = useQuery({ queryKey: nk(currentProject, 'lines'),         queryFn: networkApi.getLines })
  const { data: transformers = [] } = useQuery({ queryKey: nk(currentProject, 'transformers'),  queryFn: networkApi.getTransformers })

  // Per-vintage breakdown — populated by the backend when an asset's
  // per-period bounds were applied at the last solve. Lets the table emit one
  // row per (asset, build_year) tuple, so a battery built across 2026 / 2027 /
  // 2028 reports those three rows individually instead of collapsing to the
  // parent's single (pre-expansion) build_year.
  // The cells' wear comes from the investment case: no note without one that is up to date.
  const { data: investmentCase } = useQuery({
    queryKey: nk(currentProject, 'results', 'investment_case'), queryFn: financeApi.getInvestmentCase, enabled: !!currentProject,
  })
  const shortCells = studyStale(investmentCase).stale ? undefined : investmentCase?.short_lived_cells
  const { data: decomposition } = useQuery({
    queryKey: nk(currentProject, 'results', 'objective_decomposition'), queryFn: getObjectiveDecomposition,
  })
  const { data: vintageResults } = useQuery({
    queryKey: nk(currentProject, 'results', 'vintage_results'),
    queryFn: networkApi.listVintageResults,
  })
  const vintagesFor = (componentClass: string, name: string) => {
    const periods = vintageResults?.results?.[componentClass]?.[name]?.periods
    if (!periods || periods.length === 0) return null
    return periods
  }
  // Existing (pre-multi-period) capacity carried on the parent before
  // vintage expansion. Each per-vintage row's `initial` accumulates this
  // base plus every earlier vintage's build, so the table reads as a
  // chronological "what was already installed before this period".
  const initialCapacityFor = (componentClass: string, name: string): number =>
    vintageResults?.results?.[componentClass]?.[name]?.initial_capacity ?? 0
  // Cross-row sort: build_year ascending (chronological — earliest vintages
  // first). Non-vintage assets carry their original build_year too, so the
  // mixed sort still makes sense. Ties fall back to capex DESC so the
  // biggest investment within a year stays at the top.
  type SortableRow = { build_year: number | ''; capex: number }
  const sortByBuildYear = <T extends SortableRow>(a: T, b: T) => {
    const ay = typeof a.build_year === 'number' ? a.build_year : Number.POSITIVE_INFINITY
    const by = typeof b.build_year === 'number' ? b.build_year : Number.POSITIVE_INFINITY
    if (ay !== by) return ay - by
    return b.capex - a.capex
  }

  // Periodized per-asset CAPEX from PyPSA's own annuity math — fills in the
  // gap when an asset has capital_cost=0 but overnight_cost>0. Without this
  // the tables below show €0 for any battery / line / etc. parameterised
  // via overnight_cost alone, which was the source of the
  // "Why is the investment 0?" confusion in the original UI.
  // Defaults to an empty object so the lookups below (and the .map calls
  // on `Object.keys(...)`) stay safe before the query resolves.
  const { data: assetCosts = {} } = useQuery({
    queryKey: nk(currentProject, 'asset_costs'),
    queryFn: simulationApi.getAssetCosts,
    // Solver Settings' discount rate moves these too: read again whenever the tab opens.
    staleTime: 0,
  })
  // ── CAPEX display mode ──────────────────────────────────────────────────
  // "Annualised"        — €/MW/yr from PyPSA's periodized cost (LP value).
  // "Total investment"  — present-value of the upfront overnight investment.
  //                       Future-year builds get discounted back to the
  //                       reference year (= min build_year) at each asset's
  //                       own discount_rate. For year-0 builds the PV
  //                       factor is 1, so the displayed number matches the
  //                       nominal overnight × Δcapacity that users expect.
  const [costMode, setCostMode] = useState<CostMode>('annual')
  // Per-asset cost lookup. In lifetime mode we return the PV-adjusted
  // overnight value so the table / chart / KPIs all show today's-money
  // capex for assets the optimiser placed in future years.
  //
  // `overnight_cost_available === false` means the backend could not resolve
  // THIS asset's upfront cost (see AssetCostMap in api/simulation.ts) — the
  // trap this branch exists to close: falling through to `raw` below is
  // `capital_cost`, which is exactly 0 for assets priced via `overnight_cost`
  // alone (the whole reason this per-asset lookup exists — see the comment
  // on the `assetCosts` query above). Returning `raw` for an unresolved asset
  // would silently reprint the "€0" this endpoint exists to fix. Returning
  // NaN instead lets it propagate through the downstream capex/savings
  // arithmetic (`cc * delta`, `reduce` sums) without widening every row type
  // in this file to `number | null`; every render site that turns one of
  // these numbers into a currency string MUST go through `fmtCapexCell`
  // (never bare `fmtCurrency`), which renders NaN as "unavailable".
  const costPerUnit = (comp: string, name: string, raw: number): number => {
    const m = assetCosts[comp]?.[name]
    if (!m) return raw
    if (costMode === 'lifetime') {
      if (m.overnight_cost_available === false) return NaN
      const v = m.overnight_cost_pv
      return v != null && Number.isFinite(v) && v > 0 ? v : raw
    }
    // Annualised mode: the asset's FIXED cost — annuitised investment plus
    // fixed O&M (`fixed_cost`, PyPSA's periodized_cost). That is the
    // coefficient the LP objective paid per MW and what cost_breakdown.capex
    // / capex_expansion now carry, so the per-asset table and the KPI row
    // above it stay on one basis. `capital_cost` (investment only) is the
    // fallback for a payload that predates the `fixed_cost` key.
    const v = m.fixed_cost ?? m.capital_cost
    return v != null && Number.isFinite(v) && v > 0 ? v : raw
  }

  // Dedupe rows by (name, build_year) — keeps only the entry with the
  // highest CAPEX per key. Handles two pathological cases:
  //
  //   1) Race during initial render: `assetCosts` defaults to `{}` while
  //      its useQuery is still pending, so `costPerUnit` returns the raw
  //      `g.capital_cost` (often 0 for assets parameterised via
  //      `overnight_cost`). When `assetCosts` arrives, the memo re-runs
  //      and emits fresh rows with the proper periodized cost — but in
  //      some React-Query transition states the table briefly shows both
  //      copies side-by-side, producing "Solar2 2026 €0" alongside
  //      "Solar2 2026 €2.9M".
  //
  //   2) Vintage payload artefacts: if vintage_results ever ends up with
  //      a duplicate build_year entry (manual asset rename, save/load
  //      across schema changes), the unguarded flatMap would render both.
  //
  // The pickHighest dedupe is idempotent and cheap; it's preferable to
  // hard-suppressing the loading-state rows because waiting for ALL
  // queries to resolve would block the table render for the whole tab.
  function dedupeSizedRows<T extends { name: string; build_year: number | ''; capex: number }>(rows: T[]): T[] {
    const byKey = new Map<string, T>()
    for (const r of rows) {
      const k = `${r.name}@${r.build_year}`
      const prev = byKey.get(k)
      if (!prev || r.capex > prev.capex) byKey.set(k, r)
    }
    return Array.from(byKey.values())
  }

  // Per-class sized rows. Each filter follows the same pattern: extendable
  // assets where the optimiser actually grew the nominal capacity (delta>0).
  // Threshold of 1e-6 hides numerical-noise rows when the solver returns
  // p_nom_opt ≈ p_nom but not exactly equal.
  // flatMap with `[row]` / `[]` gives clean SizedRowBase[] inference without
  // needing an explicit type-predicate filter — the empty-array branch
  // already narrows out the no-row case.
  const sizedGens = useMemo<SizedRowBase[]>(() => {
    const out = (generators as Generator[]).flatMap<SizedRowBase>(g => {
      if (attr<boolean>(g, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(g, 'p_nom_opt')
      const ini = g.p_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const cc = costPerUnit('generators', g.name, g.capital_cost ?? 0)
      const vintages = vintagesFor('Generator', g.name)
      if (vintages) {
        // One row per vintage build year. `initial` accumulates: it's the
        // parent's pre-existing capacity at the start of the EARLIEST
        // vintage, then each subsequent vintage's row picks up the running
        // total so far. `optimal` is the cumulative total INCLUDING this
        // vintage's build. delta = this vintage's contribution alone.
        let cumulative = initialCapacityFor('Generator', g.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: g.name, carrier: g.carrier ?? '',
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: g.name, carrier: g.carrier ?? '',
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(g),
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [generators, assetCosts, costMode, vintageResults])

  const sizedLines = useMemo<SizedLineRow[]>(() => {
    const out = (lines as LineT[]).flatMap<SizedLineRow>(l => {
      if (attr<boolean>(l, 's_nom_extendable') !== true) return []
      const opt = attr<number>(l, 's_nom_opt')
      const ini = l.s_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const cc = costPerUnit('lines', l.name, l.capital_cost ?? 0)
      const vintages = vintagesFor('Line', l.name)
      if (vintages) {
        let cumulative = initialCapacityFor('Line', l.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: l.name, carrier: l.carrier ?? '',
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
              length: l.length ?? 0,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: l.name, carrier: l.carrier ?? '',
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(l),
        length: l.length ?? 0,
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lines, assetCosts, costMode, vintageResults])

  const sizedTransformers = useMemo<SizedRowBase[]>(() => {
    const out = (transformers as Transformer[]).flatMap<SizedRowBase>(t => {
      if (attr<boolean>(t, 's_nom_extendable') !== true) return []
      const opt = attr<number>(t, 's_nom_opt')
      const ini = t.s_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const cc = costPerUnit('transformers', t.name, t.capital_cost ?? 0)
      const vintages = vintagesFor('Transformer', t.name)
      if (vintages) {
        let cumulative = initialCapacityFor('Transformer', t.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: t.name,
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: t.name,
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(t),
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [transformers, assetCosts, costMode, vintageResults])

  const sizedStorage = useMemo<SizedStorageRow[]>(() => {
    const out = (storageUnits as StorageUnit[]).flatMap<SizedStorageRow>(s => {
      if (attr<boolean>(s, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(s, 'p_nom_opt')
      const ini = s.p_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const hours = s.max_hours ?? 0
      const cc = costPerUnit('storage_units', s.name, s.capital_cost ?? 0)
      const vintages = vintagesFor('StorageUnit', s.name)
      if (vintages) {
        let cumulative = initialCapacityFor('StorageUnit', s.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: s.name, carrier: s.carrier ?? '',
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
              max_hours: hours,
              optimal_energy: cumulative * hours,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: s.name, carrier: s.carrier ?? '',
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(s),
        max_hours: hours,
        optimal_energy: opt * hours,
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storageUnits, assetCosts, costMode, vintageResults])

  const sizedStores = useMemo<SizedRowBase[]>(() => {
    const out = (stores as Store[]).flatMap<SizedRowBase>(s => {
      if (attr<boolean>(s, 'e_nom_extendable') !== true) return []
      const opt = attr<number>(s, 'e_nom_opt')
      const ini = (s as unknown as { e_nom?: number }).e_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const cc = costPerUnit('stores', s.name, s.capital_cost ?? 0)
      const vintages = vintagesFor('Store', s.name)
      if (vintages) {
        let cumulative = initialCapacityFor('Store', s.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: s.name, carrier: s.carrier ?? '',
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: s.name, carrier: s.carrier ?? '',
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(s),
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stores, assetCosts, costMode, vintageResults])

  const sizedLinks = useMemo<SizedRowBase[]>(() => {
    const out = (links as LinkT[]).flatMap<SizedRowBase>(l => {
      if (attr<boolean>(l, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(l, 'p_nom_opt')
      const ini = l.p_nom ?? 0
      if (opt == null || !Number.isFinite(opt)) return []
      const cc = costPerUnit('links', l.name, l.capital_cost ?? 0)
      const vintages = vintagesFor('Link', l.name)
      if (vintages) {
        let cumulative = initialCapacityFor('Link', l.name)
        return vintages
          .filter(v => v.p_nom_opt > 1e-6)
          .map(v => {
            const initialRow = cumulative
            cumulative += v.p_nom_opt
            return {
              name: l.name, carrier: l.carrier ?? '',
              initial: initialRow, optimal: cumulative, delta: v.p_nom_opt,
              capital_cost: cc,
              capex: cc * v.p_nom_opt,
              build_year: v.build_year,
            }
          })
      }
      const delta = opt - ini
      if (delta <= 1e-6) return []
      return [{
        name: l.name, carrier: l.carrier ?? '',
        initial: ini, optimal: opt, delta,
        capital_cost: cc,
        capex: cc * delta,
        build_year: buildYear(l),
      }]
    })
    return dedupeSizedRows(out).sort(sortByBuildYear)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [links, assetCosts, costMode, vintageResults])

  // (Carrier filter declared further down, after the retired-row useMemos
  // — keeps the topological order of references clean.)

  // ── Retired assets ─────────────────────────────────────────────────────
  // A retirement needs a solve this page can read (template-e2e 14, GK B2 (3) d): before one
  // the network serves p_nom_opt = 0, which is no retirement. The same status query (and key)
  // the Results page polls, so this reads its cache.
  const { data: solveStatus } = useQuery({
    queryKey: nk(currentProject, 'simulationStatus'), queryFn: simulationApi.getStatus,
  })
  const solved = solveStatus != null && !solveStatus.running && solveStatus.objective != null
    && solveStatus.dispatch !== 'none'
  // Mirror of the sized*-arrays but filtering for delta < 0 — i.e. capacity
  // the optimiser chose to RETIRE this run. A retirement is only possible
  // when (a) the asset is extendable and (b) p_nom_min is below p_nom. PyPSA
  // calls this "decommissioning" — the model can shrink the asset down to
  // its lower bound if the avoided capital_cost outweighs lost OPEX value.
  //
  // We store the absolute amount retired (|delta|) and the corresponding
  // savings (capital_cost × |delta|) so the table reads naturally ("retired
  // 200 MW, saved €50k/yr") without callers having to negate.
  const retiredGens = useMemo<RetiredRowBase[]>(() => {
    const out = (generators as Generator[]).flatMap<RetiredRowBase>(g => {
      if (attr<boolean>(g, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(g, 'p_nom_opt')
      const ini = g.p_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(g, 'p_nom_min'))
      if (retired == null || opt == null) return []
      const cc = costPerUnit('generators', g.name, g.capital_cost ?? 0)
      return [{
        name: g.name, carrier: g.carrier ?? '',
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(g),
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [generators, assetCosts, costMode, solved])

  const retiredLines = useMemo<RetiredLineRow[]>(() => {
    const out = (lines as LineT[]).flatMap<RetiredLineRow>(l => {
      if (attr<boolean>(l, 's_nom_extendable') !== true) return []
      const opt = attr<number>(l, 's_nom_opt')
      const ini = l.s_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(l, 's_nom_min'))
      if (retired == null || opt == null) return []
      const cc = costPerUnit('lines', l.name, l.capital_cost ?? 0)
      return [{
        name: l.name, carrier: l.carrier ?? '',
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(l),
        length: l.length ?? 0,
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lines, assetCosts, costMode, solved])

  const retiredTransformers = useMemo<RetiredRowBase[]>(() => {
    const out = (transformers as Transformer[]).flatMap<RetiredRowBase>(t => {
      if (attr<boolean>(t, 's_nom_extendable') !== true) return []
      const opt = attr<number>(t, 's_nom_opt')
      const ini = t.s_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(t, 's_nom_min'))
      if (retired == null || opt == null) return []
      const cc = costPerUnit('transformers', t.name, t.capital_cost ?? 0)
      return [{
        name: t.name,
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(t),
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [transformers, assetCosts, costMode, solved])

  const retiredStorage = useMemo<RetiredStorageRow[]>(() => {
    const out = (storageUnits as StorageUnit[]).flatMap<RetiredStorageRow>(s => {
      if (attr<boolean>(s, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(s, 'p_nom_opt')
      const ini = s.p_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(s, 'p_nom_min'))
      if (retired == null || opt == null) return []
      const hours = s.max_hours ?? 0
      const cc = costPerUnit('storage_units', s.name, s.capital_cost ?? 0)
      return [{
        name: s.name, carrier: s.carrier ?? '',
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(s),
        max_hours: hours,
        retired_energy: retired * hours,
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storageUnits, assetCosts, costMode, solved])

  const retiredStores = useMemo<RetiredRowBase[]>(() => {
    const out = (stores as Store[]).flatMap<RetiredRowBase>(s => {
      if (attr<boolean>(s, 'e_nom_extendable') !== true) return []
      const opt = attr<number>(s, 'e_nom_opt')
      const ini = (s as unknown as { e_nom?: number }).e_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(s, 'e_nom_min'))
      if (retired == null || opt == null) return []
      const cc = costPerUnit('stores', s.name, s.capital_cost ?? 0)
      return [{
        name: s.name, carrier: s.carrier ?? '',
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(s),
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stores, assetCosts, costMode, solved])

  const retiredLinks = useMemo<RetiredRowBase[]>(() => {
    const out = (links as LinkT[]).flatMap<RetiredRowBase>(l => {
      if (attr<boolean>(l, 'p_nom_extendable') !== true) return []
      const opt = attr<number>(l, 'p_nom_opt')
      const ini = l.p_nom ?? 0
      const retired = retiredSize(solved, ini, opt, attr<number>(l, 'p_nom_min'))
      if (retired == null || opt == null) return []
      const cc = costPerUnit('links', l.name, l.capital_cost ?? 0)
      return [{
        name: l.name, carrier: l.carrier ?? '',
        initial: ini, optimal: opt, retired,
        capital_cost: cc,
        savings: cc * retired,
        build_year: buildYear(l),
      }]
    })
    return out.sort((a, b) => b.savings - a.savings)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [links, assetCosts, costMode, solved])

  // ── Carrier filter ───────────────────────────────────────────────────
  // Union of carriers across all sized + retired rows — drives the filter
  // strip above the per-class tables. Transformers don't carry a carrier
  // attribute in PyPSA so they don't contribute to the union; when a
  // specific carrier is selected the Transformer table auto-hides.
  //
  // The filter only scopes the asset-level breakdowns (CAPEX-by-class
  // chart, per-period charts, per-class tables). System-wide KPIs at the
  // top stay full-system because /api/results/cost_breakdown returns
  // aggregates, not per-carrier slices — re-deriving them client-side
  // here would mismatch PyPSA's own n.statistics() roll-up.
  // Canonicalise each row's carrier through the cross-tab alias map BEFORE
  // collecting into the filter strip — so a user with `BESS` and `Li-Ion`
  // storage sees ONE 'Battery' chip (matching the Dispatch tab's grouping)
  // rather than two distinct chips that don't transfer between tabs.
  // Component class controls which alias scheme applies (storage gets
  // aliased; generators / links / lines stay as raw lowercased values).
  const availableCarriers = useMemo(() => {
    const seen = new Set<string>()
    const push = (cls: ComponentClass, rows: Array<{ carrier?: string }>) => {
      for (const r of rows) seen.add(canonicaliseCarrier(cls, r.carrier))
    }
    push('Generator',   sizedGens)
    push('Line',        sizedLines)
    push('StorageUnit', sizedStorage)
    push('Store',       sizedStores)
    push('Link',        sizedLinks)
    push('Generator',   retiredGens)
    push('Line',        retiredLines)
    push('StorageUnit', retiredStorage)
    push('Store',       retiredStores)
    push('Link',        retiredLinks)
    return [...seen].sort((a, b) => {
      if (a === 'unspecified' && b !== 'unspecified') return 1
      if (b === 'unspecified' && a !== 'unspecified') return -1
      return a.localeCompare(b)
    })
  }, [sizedGens, sizedLines, sizedStorage, sizedStores, sizedLinks,
      retiredGens, retiredLines, retiredStorage, retiredStores, retiredLinks])
  const carrierFilter = useCarrierFilter({
    availableCarriers,
    storageKey: 'results:capacity_expansion:carrier',
  })

  // Apply the filter to each sized + retired array. The carrier on each row
  // is canonicalised through the same alias map used when building
  // `availableCarriers`, so the chip "Battery" matches BESS / Li-Ion /
  // lithium-ion rows. Empty filter (null) → no-op short-circuits.
  const filterByCarrier = <T extends { carrier?: string }>(cls: ComponentClass, rows: T[]): T[] =>
    carrierFilter.isFiltered
      ? rows.filter(r => carrierFilter.matchesSelected(canonicaliseCarrier(cls, r.carrier)))
      : rows
  const visibleGens    = useMemo(() => filterByCarrier('Generator',   sizedGens),    [sizedGens,    carrierFilter])
  const visibleLines   = useMemo(() => filterByCarrier('Line',        sizedLines),   [sizedLines,   carrierFilter])
  const visibleStorage = useMemo(() => filterByCarrier('StorageUnit', sizedStorage), [sizedStorage, carrierFilter])
  const visibleStores  = useMemo(() => filterByCarrier('Store',       sizedStores),  [sizedStores,  carrierFilter])
  const visibleLinks   = useMemo(() => filterByCarrier('Link',        sizedLinks),   [sizedLinks,   carrierFilter])
  // Transformers carry no carrier → only visible when filter is "All".
  // Wrapped in useMemo so the `[]` / `sizedTransformers` swap returns a
  // stable identity per filter state — downstream `capexByClass`,
  // `perPeriod`, `totalRetirementSavings` lists this in their deps; without
  // memo a fresh array literal every render invalidates them constantly.
  const visibleTransformers = useMemo(
    () => carrierFilter.isFiltered ? [] : sizedTransformers,
    [carrierFilter.isFiltered, sizedTransformers],
  )
  const visibleRetiredGens    = useMemo(() => filterByCarrier('Generator',   retiredGens),    [retiredGens,    carrierFilter])
  const visibleRetiredLines   = useMemo(() => filterByCarrier('Line',        retiredLines),   [retiredLines,   carrierFilter])
  const visibleRetiredStorage = useMemo(() => filterByCarrier('StorageUnit', retiredStorage), [retiredStorage, carrierFilter])
  const visibleRetiredStores  = useMemo(() => filterByCarrier('Store',       retiredStores),  [retiredStores,  carrierFilter])
  const visibleRetiredLinks   = useMemo(() => filterByCarrier('Link',        retiredLinks),   [retiredLinks,   carrierFilter])
  const visibleRetiredTransformers = useMemo(
    () => carrierFilter.isFiltered ? [] : retiredTransformers,
    [carrierFilter.isFiltered, retiredTransformers],
  )

  // Total sized assets (for the summary message at the bottom). Reflects
  // the active filter — "12 assets expanded" under an H2 filter should
  // mean 12 H2 assets, not 12 total.
  const totalSized =
    visibleGens.length + visibleLines.length + visibleTransformers.length +
    visibleStorage.length + visibleStores.length + visibleLinks.length
  const totalRetired =
    visibleRetiredGens.length + visibleRetiredLines.length + visibleRetiredTransformers.length +
    visibleRetiredStorage.length + visibleRetiredStores.length + visibleRetiredLinks.length

  const totalRetirementSavings = useMemo(() => {
    const sum = (rs: { savings: number }[]) => rs.reduce((a, r) => a + r.savings, 0)
    return sum(visibleRetiredGens) + sum(visibleRetiredLines) + sum(visibleRetiredTransformers)
         + sum(visibleRetiredStorage) + sum(visibleRetiredStores) + sum(visibleRetiredLinks)
  }, [visibleRetiredGens, visibleRetiredLines, visibleRetiredTransformers,
      visibleRetiredStorage, visibleRetiredStores, visibleRetiredLinks])

  // Bar chart data: INCREMENTAL expansion CAPEX per class, derived from the
  // same sized*-row arrays the Investments tables render. This guarantees the
  // chart and the table can never disagree.
  //
  // Why not pull this from /cost_breakdown's `b.capex` (PyPSA n.statistics
  // 'Capital Expenditure') like before? Because that column is the annualised
  // cost of ALL installed capacity (p_nom × capital_cost for non-extendable,
  // p_nom_opt × capital_cost for extendable) — it includes assets that were
  // never expanded. Users (correctly) read the chart as "capacity expansion"
  // and expect it to match the per-asset table. The mismatch was the bug.
  //
  // The top-row CAPEX KPI keeps the n.statistics() figure (annualised
  // installed-capacity cost) — labelled accordingly via its hint — because
  // that's the right input to system-cost accounting.
  const capexByClass = useMemo(() => {
    const sum = (rs: { capex: number }[]) => rs.reduce((a, r) => a + r.capex, 0)
    return [
      { name: 'Generator',    capex: sum(visibleGens) },
      { name: 'Line',         capex: sum(visibleLines) },
      { name: 'Transformer',  capex: sum(visibleTransformers) },
      { name: 'StorageUnit',  capex: sum(visibleStorage) },
      { name: 'Store',        capex: sum(visibleStores) },
      { name: 'Link',         capex: sum(visibleLinks) },
    ]
      .filter(b => b.capex > 0)
      .sort((a, b) => b.capex - a.capex)
  }, [visibleGens, visibleLines, visibleTransformers, visibleStorage, visibleStores, visibleLinks])

  // System-cost waterfall: how the annual system cost builds up from existing-
  // capacity CAPEX → new-build CAPEX → OPEX, ending at the optimised Total. The
  // step bars sum EXACTLY to Total (Total = capex + opex; existing = capex −
  // capex_expansion). Annual terms only — OPEX has no lifetime variant, so a
  // lifetime waterfall would mix construction with operating cost.
  const costWaterfall = useMemo(() => {
    type Row = { name: string; base: number; value: number; abs: number; color: string }
    if (!cost) return [] as Row[]
    const capex = cost.capex ?? 0
    const opex = cost.opex ?? 0
    const total = cost.total ?? (capex + opex)
    // A null `capex_expansion` is a failed expansion compute: the split into
    // existing and new build is unknown, so CAPEX stays one unsplit step.
    const expansion = cost.capex_expansion
    const capexSteps = expansion == null
      ? [{ name: 'CAPEX', value: capex, color: 'var(--color-chart-3)' }]
      : [
          { name: 'Existing CAPEX', value: Math.max(capex - expansion, 0), color: 'var(--color-chart-3)' },
          { name: 'New-build CAPEX', value: expansion, color: 'var(--color-chart-key)' },
        ]
    const co2 = cost.co2_cost ?? 0
    const removal = cost.co2_removal_credit ?? 0
    const steps = [
      ...capexSteps,
      { name: co2 || removal ? 'Other OPEX' : 'OPEX', value: opex - co2 - removal, color: 'var(--color-chart-2)' },
      { name: 'CO₂ price', value: co2, color: 'var(--color-chart-4)' },
      { name: CO2_REMOVAL_CREDIT, value: removal, color: 'var(--color-chart-1)' },
    ]
    let cum = 0
    const rows: Row[] = steps
      .filter(s => Math.abs(s.value) > 1e-6)
      .map(s => {
        const from = cum
        cum += s.value
        // The credit steps down: its bar hangs from the level before it.
        const down = s.name === CO2_REMOVAL_CREDIT
        return { name: s.name, base: down ? cum : from, value: down ? -s.value : s.value, abs: s.value, color: s.color }
      })
    rows.push({ name: 'Total', base: 0, value: total, abs: total, color: 'var(--color-muted)' })
    return rows
  }, [cost])

  const totalExpansionCapex = useMemo(
    () => capexByClass.reduce((a, b) => a + b.capex, 0),
    [capexByClass],
  )

  // ── Per-period aggregation (multi-period capacity-expansion runs) ───────
  // Groups every sized asset by its build_year — the investment period the
  // optimiser placed it in. Powers the "Capacity expansion by period" charts.
  // Only build years that are real period labels (finite, > 0) count: a
  // single-period run leaves build_year at 0 / '' for everything, so
  // perPeriod comes back empty and the whole section auto-hides.
  const perPeriod = useMemo(() => {
    const classed: Array<{ cls: string; by: number | ''; delta: number; capex: number }> = [
      ...visibleGens.map(r => ({ cls: 'Generator', by: r.build_year, delta: r.delta, capex: r.capex })),
      ...visibleLines.map(r => ({ cls: 'Line', by: r.build_year, delta: r.delta, capex: r.capex })),
      ...visibleTransformers.map(r => ({ cls: 'Transformer', by: r.build_year, delta: r.delta, capex: r.capex })),
      ...visibleStorage.map(r => ({ cls: 'StorageUnit', by: r.build_year, delta: r.delta, capex: r.capex })),
      ...visibleStores.map(r => ({ cls: 'Store', by: r.build_year, delta: r.delta, capex: r.capex })),
      ...visibleLinks.map(r => ({ cls: 'Link', by: r.build_year, delta: r.delta, capex: r.capex })),
    ]
    const byYear = new Map<number, Record<string, number>>()
    for (const r of classed) {
      const y = typeof r.by === 'number' && Number.isFinite(r.by) && r.by > 0 ? r.by : null
      if (y == null) continue
      let e = byYear.get(y)
      if (!e) { e = { period: y, capacityAdded: 0, capex: 0 }; byYear.set(y, e) }
      e.capacityAdded += r.delta
      e.capex += r.capex
      e[r.cls] = (e[r.cls] ?? 0) + r.capex
    }
    return [...byYear.values()].sort((a, b) => a.period - b.period)
  }, [visibleGens, visibleLines, visibleTransformers, visibleStorage, visibleStores, visibleLinks])

  // Component classes that actually carry per-period CAPEX — drives which
  // stacked <Bar> series the breakdown chart renders.
  const perPeriodClasses = useMemo(
    () => (['Generator', 'Line', 'Transformer', 'StorageUnit', 'Store', 'Link'] as const)
      .filter(c => perPeriod.some(p => (p[c] ?? 0) > 0)),
    [perPeriod],
  )

  const exportCostCSV = () => {
    if (!cost) return
    downloadCSV('results_cost_breakdown.csv',
      ['component', 'capex_EUR', 'opex_EUR', 'total_EUR'],
      cost.by_component.map(b => [b.component, b.capex, b.opex, b.total]),
    )
    toast.success('Exported')
  }

  if (isLoading) return <div className="p-6 text-muted text-xs">Loading…</div>
  // A failed read is not "not run yet" (rulings ai, aa): the error toast says why.
  if (isError && !cost) return (
    <div className="p-6" data-testid="capex-error">
      <ResultState state={failedReadState(readError)} reason="The capacity expansion could not be read. Try again in a moment." />
    </div>
  )
  if (!cost) return (
    <NotSolved what="Capacity expansion" />
  )

  // Respect the shared period selector so the cost KPIs line up with the
  // Dispatch tab. With a period picked we show THAT period's totals
  // (annualised, single-period); aggregated we show the years-weighted
  // horizon SUM (`cost.opex` / `cost.capex`) — same contract as Dispatch's
  // `periodEntry?.opex ?? cost.opex`.
  //
  // Period-awareness ONLY applies in annualised mode: `cost.by_period` carries
  // annualised per-period capex/opex, but the lifetime (PV) CAPEX is a single
  // horizon-wide present value with no per-period breakdown. Mixing a horizon
  // PV CAPEX with a single-period OPEX under a "period N" header would be a
  // mixed-scope number, so in lifetime mode the whole strip stays horizon-wide.
  const periodEntry = (costMode === 'annual' && filter.selectedPeriod != null && cost.by_period)
    ? cost.by_period.find(p => p.period === filter.selectedPeriod)
    : null
  const displayOpex = periodEntry?.opex ?? cost.opex
  // ── The PV (lifetime) CAPEX figures are `number | null` ──────────────────
  // `null` means the backend could not resolve an upfront cost for some
  // component class — see `CostBreakdown` in api/simulation.ts. It is NOT a
  // zero, so `?? 0` is banned here: it was `cost.capex_lifetime ?? 0` that
  // rendered "€0.00" for a network whose lines were 95.8% of its CAPEX.
  // Annualised mode is unaffected and stays a plain number.
  const capexLifetimeAvailable = cost.capex_lifetime_available !== false
  const displayCapex: number | null = costMode === 'lifetime'
    ? cost.capex_lifetime
    : (periodEntry?.capex ?? cost.capex)
  // `||` not `??` on the expansion figure, deliberately: PyPSA's
  // `expanded_capex()` returns 0 (not null) on multi-period runs, so a zero
  // must still fall through to the frontend-computed per-asset sum. A NULL is
  // a different thing — the resolve failed, and `totalExpansionCapex` is built
  // from the same unresolved upfront costs, so it cannot stand in.
  // The annual figure follows the same rule: a null `capex_expansion` is a
  // failed expansion compute, read as unavailable, the same state the
  // headline strip's new-build card shows (ui-modern 06).
  const displayExpansionCapex: number | null = costMode === 'lifetime'
    ? (cost.capex_expansion_lifetime == null
        ? null
        : cost.capex_expansion_lifetime || totalExpansionCapex)
    : (cost.capex_expansion == null
        ? null
        : cost.capex_expansion || totalExpansionCapex)
  const displayStorageCapex: number | null = costMode === 'lifetime'
    ? cost.storage_capex_expansion_lifetime
    : cost.storage_capex_expansion
  // Total system cost is CAPEX + OPEX; an unknown CAPEX makes it unknown too.
  // `null + number` is NaN in JS, which would print "€NaN" — a different kind
  // of confident nonsense, so the null is carried through explicitly.
  const displayTotalCost: number | null =
    displayCapex == null ? null : displayCapex + displayOpex
  // The charts' € ticks put the sign before the €, as the tiles and the total do: one sign
  // position in the view (UX 2 (5) on #1783), never "€-5.0 M".
  const fmtAxisCurrency = (v: number) => (v < 0 ? `-${fmtCurrency(-v, 1)}` : fmtCurrency(v, 1))
  const fmtCostOrUnavailable = (v: number | null) =>
    v == null ? COST_UNAVAILABLE : fmtCurrency(v)
  const scopeLabel = periodEntry ? `period ${filter.selectedPeriod}` : 'horizon (all periods)'
  // Sum storage-charge market cost across carriers (Meur → eur). Period
  // selector applies when by_period is populated; otherwise horizon total.
  // Result states (UX overhaul S2): storage figures on a network with no
  // storage do not apply; a storage CAPEX where nothing may expand, or a
  // curtailment cost no generator carries, was not modelled. Neither reads as
  // €0.00 or "—" any more; a real zero says it is one.
  const storageLoaded = storageUnitsLoaded && storesLoaded
  const noStorage = storageLoaded && storageUnits.length === 0 && stores.length === 0
  const noExtendableStorage = storageLoaded
    && !storageUnits.some(s => attr<boolean>(s, 'p_nom_extendable') === true)
    && !stores.some(s => attr<boolean>(s, 'e_nom_extendable') === true)
  const noCurtailmentCost = generatorsLoaded && cost.curtailment_cost === 0
    && !generators.some(g => (attr<number>(g, 'curtailment_cost') ?? 0) > 0)

  // null when any carrier's figure is withheld (an integer solve has no
  // marginal prices) — never a partial sum read as the whole.
  const sumOverCarriers = (field: 'storage_charge_cost_meur' | 'lost_load_cost_meur', period: number | string | null): number | null => {
    const carriers = econByCarrier?.by_carrier
    if (!carriers) return 0
    const periodKey = period != null ? String(period) : null
    let sumMeur = 0
    for (const e of Object.values(carriers)) {
      const bucket = e[field]
      if (bucket === null) return null
      if (!bucket) continue
      if (periodKey && bucket.by_period && periodKey in bucket.by_period) {
        sumMeur += bucket.by_period[periodKey] ?? 0
      } else {
        sumMeur += bucket.total ?? 0
      }
    }
    return sumMeur * 1e6
  }
  const storageChargeCostEur = sumOverCarriers('storage_charge_cost_meur', filter.selectedPeriod)
  // In the total's own scope: the horizon unless the KPIs show one period.
  const co2Unread = cost.co2_cost === null
  const co2CostEur = (periodEntry ?? cost).co2_cost ?? 0
  const co2RemovalEur = (periodEntry ?? cost).co2_removal_credit ?? 0
  const horizonPenaltyEur = sumOverCarriers('lost_load_cost_meur', null) ?? 0
  const penaltyUnknown = econByCarrier?.lost_load_cost_unknown === true
  const unservedPenaltyEur = sumOverCarriers('lost_load_cost_meur', periodEntry ? periodEntry.period : null) ?? 0

  return (
    <div data-testid="results-view-capex" className="flex flex-col gap-5 p-5 overflow-y-auto h-full results-scroll-clear [&>*]:shrink-0"
      data-result-tab="capex" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>

      {/* ── Upfront (PV) CAPEX unavailable ─────────────────────── */}
      {/* Gated on lifetime mode on purpose: in Annualised mode not one figure
          on this tab depends on the failed resolve, and a banner that fires
          when nothing on screen is affected is one users learn to ignore.
          A banner and not an early return, for the same reason Economics
          chose one — capacities, annualised CAPEX and OPEX are all still
          correct, and blanking them would trade one wrong impression for
          another. Copy and tokens follow that tab and shared.tsx's
          WindowCapBanner. */}
      {!capexLifetimeAvailable && costMode === 'lifetime' && (
        <div className="rounded border border-warn/40 bg-warn/5 px-3 py-2 text-[11px] text-warn">
          <span className="font-semibold">Upfront (PV) investment costs are unavailable.</span>{' '}
          The backend could not resolve an upfront cost for at least one
          component class, so the present-value CAPEX figures could not be
          computed — they are shown as “{COST_UNAVAILABLE}” rather than as
          zero, including the horizon totals, which would otherwise silently
          omit the missing component. Switch to{' '}
          <span className="font-medium">Annualised</span> for figures that do
          not depend on it; the reason for the failure is in{' '}
          <span className="font-mono">pypsa-gui.log</span>.
        </div>
      )}

      {(cost.pcs_statcom_notes ?? []).map(note => (
        <p key={note} data-testid="pcs-statcom-note" className="text-[11px] text-muted">{note.replace(/\.$/, '')}.</p>
      ))}

      {/* ── Cost KPIs ──────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between mb-2.5">
          <h3 className="text-h3 font-semibold text-text">
            Total system cost
            <span className="ml-2 text-[10px] font-normal text-muted">
              {scopeLabel}
            </span>
          </h3>
          <div className="flex items-center gap-2">
            {/* Annualised vs. total-investment toggle. CAPEX-side KPIs and
                the chart below switch between the annual annuity and the
                present value of the upfront overnight investment (future
                build years are discounted back to year-0 of the model). */}
            <Seg
              value={costMode}
              onChange={setCostMode}
              options={[
                { value: 'annual', label: 'Annualised' },
                { value: 'lifetime', label: 'Total investment (PV)' },
              ]}
            />
            <button
              onClick={exportCostCSV}
              className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
            ><Download size={11} /> CSV</button>
          </div>
        </div>
        <div className="grid grid-cols-4 gap-3">
          {/* New-investment headline — the "how much money is this project asking
              for?" number. Sits in the accent slot so it's the first thing the
              user sees. Mode-aware (annualised vs PV). */}
          <KPI
            accent
            label={costMode === 'lifetime' ? 'Total new investment (PV)' : 'Total new investment per year'}
            // See `displayExpansionCapex` for why the zero-fallback to the
            // frontend-computed per-asset sum survives but a null does not.
            value={fmtCostOrUnavailable(displayExpansionCapex)}
            {...(costMode !== 'lifetime' && displayExpansionCapex == null
              ? { state: 'unavailable' as const, reason: FIGURE_NOT_COMPUTED } : {})}
            hint={costMode === 'lifetime'
              ? 'Sum of (Δcapacity × overnight_cost × PV factor) for new capacity built this run. PV factor = (1+r)^-(build_year − reference) per asset. Includes every vintage row for assets with per-period bounds.'
              : 'PyPSA n.statistics.expanded_capex() — capital_cost × Δp_nom for new capacity built this run. Includes every vintage row for assets with per-period bounds.'} />
          <KPI
            label={costMode === 'lifetime' ? 'CAPEX (installed, PV)' : 'CAPEX (installed)'}
            value={fmtCostOrUnavailable(displayCapex)}
            hint={costMode === 'lifetime'
              ? 'Present value of upfront overnight investment for ALL installed capacity. Future-year builds are discounted at each asset\'s discount_rate from build_year back to the model reference year.'
              : periodEntry
                ? `Annualised cost of ALL installed capacity in period ${filter.selectedPeriod} (existing + new).`
                : 'Annualised cost of ALL installed capacity — existing + new, summed across periods (PyPSA n.statistics()).'} />
          <KPI label={periodEntry ? 'OPEX (period)' : 'OPEX (horizon)'} value={fmtCurrency(displayOpex)}
            hint={periodEntry
              ? `LP variable OPEX in period ${filter.selectedPeriod}: Σ marginal_cost × dispatch (PyPSA n.statistics operational expenditure), plus the cost of a CO₂ price. Not in it: storage charge at bus price, curtailment and lost load, which Dispatch "OPEX (total)" counts; that figure leaves out the CO₂ price.`
              : 'LP variable OPEX over the horizon: Σ marginal_cost × dispatch (PyPSA n.statistics), plus the cost of a CO₂ price. Not in it: storage charge at bus price, curtailment and lost load, which Dispatch "OPEX (total)" counts; that figure leaves out the CO₂ price.'} />
          <KPI
            label="Total system cost"
            value={displayTotalCost == null ? COST_UNAVAILABLE : totalCostWords(displayTotalCost).value}
            sub={displayTotalCost == null ? undefined : totalCostWords(displayTotalCost).note}
            hint={costMode === 'lifetime'
              ? 'PV of upfront investment + LP OPEX. Mixed-horizon by design — toggle to Annualised for an apples-to-apples comparison.'
              : periodEntry
                ? `Annualised fixed cost (CAPEX + fixed O&M, installed) + LP OPEX with the cost of a CO₂ price, for period ${filter.selectedPeriod}. Leaves out the penalty for unserved energy, which nobody pays.`
                : 'Annualised fixed cost (CAPEX + fixed O&M, installed) + LP OPEX with the cost of a CO₂ price, summed across periods. Leaves out the penalty for unserved energy, which nobody pays.'} />
          {co2Unread && <KPI label={CO2_PRICE_COST} value="" state="unavailable" reason={co2UnreadWords(cost.co2_removal_credit)} />}
          {co2CostEur !== 0 && (
            <KPI label={CO2_PRICE_COST} value={fmtCurrency(co2CostEur)} sub="in OPEX and in the total"
              hint="Σ dispatch × t CO₂ per MWh × CO₂ price over the emitting generators, weighted by snapshot and period years." />
          )}
          {co2RemovalEur < 0 && (
            <KPI label={CO2_REMOVAL_CREDIT} value={fmtCurrency(co2RemovalEur)} sub="in OPEX and in the total"
              hint="Paid for removed CO₂: Σ dispatch × t CO₂ removed per MWh × CO₂ price, weighted by snapshot and period years." />
          )}
          {(unservedPenaltyEur > 0 || penaltyUnknown) && (
            <KPI label={UNSERVED_PENALTY} sub="not in the total"
              {...(penaltyUnknown ? NOT_RECORDED_KPI : { value: fmtCurrency(unservedPenaltyEur) })}
              hint="Unserved energy × the value of lost load set for the solve. The solve minimises it with the costs, but nobody pays it." />
          )}
          {/* Curtailment / storage-charge / storage-investment — market or
              investment slices that are NOT folded into LP OPEX above. */}
          <KPI
            label="Storage charge cost"
            value={storageChargeCostEur === null ? ''
              : Math.abs(storageChargeCostEur) > 1e-3 ? fmtCurrency(storageChargeCostEur) : fmtCurrency(0)}
            {...(noStorage ? NO_STORAGE
              : storageChargeCostEur === null
                ? { state: 'unavailable' as const, reason: withheldCell(econByCarrier?.unavailable_reason) }
              : Math.abs(storageChargeCostEur) > 1e-3 ? {} : { state: 'zero' as const })}
            hint="Market accounting: bus_price × |storage charge| × weights (same as Dispatch Storage charge cost). Not part of LP variable OPEX — adding it to OPEX (horizon) without the CO₂ price recovers Dispatch OPEX (total) when gen cost is the only other term." />
          <KPI
            label="Curtailment cost"
            value={fmtCurrency(cost.curtailment_cost)}
            {...(noCurtailmentCost
              ? { state: 'not_modelled' as const, reason: 'No generator has a curtailment cost set.' }
              : cost.curtailment_cost > 0 ? {} : { state: 'zero' as const })}
            hint="Σ curtailment_t × curtailment_cost over renewables that opted in (curtailment_cost > 0). Already weighted by snapshot × period years. Zero unless a renewable was given a curtailment_cost." />
          <KPI
            label={costMode === 'lifetime' ? 'Storage CAPEX (new, PV)' : 'Storage CAPEX (new)'}
            value={fmtCostOrUnavailable(displayStorageCapex)}
            {...(noStorage
              ? NO_STORAGE
              : noExtendableStorage
                ? { state: 'not_modelled' as const, reason: 'No storage was allowed to expand in this run.' }
                : costMode !== 'lifetime' && displayStorageCapex == null
                  ? { state: 'unavailable' as const, reason: FIGURE_NOT_COMPUTED }
                  : displayStorageCapex === 0 ? { state: 'zero' as const } : {})}
            hint="CAPEX-expansion across StorageUnit + Store assets only — the storage slice of total new investment. Multi-vintage assets contribute one term per build year." />
        </div>
        <NotRecordedNote show={penaltyUnknown} />
      </section>

      {(cost.ring_notes?.length ?? 0) > 0 && (
        <section data-testid="ring-notes" className="flex flex-col gap-1 text-[11px] text-muted">
          <h3 className="text-h3 font-semibold text-text">Sizes in rings</h3>
          {cost.ring_notes!.map(note => <p key={note}>{note}</p>)}
        </section>
      )}

      <FuelRunHours cost={cost} />

      <OperatingReserve />

      {/* ── System-cost waterfall ──────────────────────────────── */}
      {costWaterfall.length > 1 && (
        <ChartFrame
          title="System cost build-up"
          figure={`${totalCostWords(costWaterfall[costWaterfall.length - 1]?.abs ?? 0).value} ${totalCostBasis((cost?.by_period?.length ?? 0) >= 2)}`}
          hint="horizon (all periods): how the total system cost builds up; ignores the period selector"
          right={
            <ChartActions
              chartRef={waterfallChartRef}
              onExportCSV={() => {
                downloadCSV('system_cost_waterfall.csv', ['component', 'EUR_per_year'],
                  costWaterfall.map(d => [d.name, d.abs]))
                toast.success('Exported')
              }}
              filename="system_cost_waterfall"
              report={{
                view: 'capacity-expansion', figure: 'cost-buildup', unit: 'EUR/year',
                columns: ['component', 'EUR_per_year'],
                rows: costWaterfall.map(d => [d.name, d.abs]),
              }} />
          }
          bodyClassName="p-3"
        >
          <p className="text-[11px] text-muted mb-3">
            {cost?.capex_expansion == null ? (
              <>{stackWords(cost, 'CAPEX', 'CAPEX and OPEX')}{' '}
                <span data-testid="waterfall-split-unavailable" className="text-warn">
                  The split into existing and new-build CAPEX is unavailable: it could not be computed for this solve, so CAPEX is one step.
                </span>
              </>
            ) : (
              <>{stackWords(cost, 'Existing-capacity CAPEX, new-build CAPEX', 'Existing-capacity CAPEX, new-build CAPEX and OPEX')}</>
            )}{cost && cost.curtailment_cost > 0 && (
              <> A curtailment penalty of <span className="font-medium text-text">{fmtCurrency(cost.curtailment_cost)}</span>{' '}
              is a separate objective term, not part of Total.</>
            )}{horizonPenaltyEur > 0 && (
              <> The penalty for unserved energy of <span className="font-medium text-text">{fmtCurrency(horizonPenaltyEur)}</span>{' '}
              is not part of Total.</>
            )}{penaltyUnknown && <> The penalty for unserved energy, not recorded by this solve, is not part of Total.</>}{(decomposition?.battery_wear_total_eur ?? 0) > 0 && (
              <> The solve also charged <span className="font-medium text-text">{fmtCurrency(decomposition?.battery_wear_total_eur)}</span>{' '}
              for the wear of battery cells. That is not a payment and is not part of Total.</>
            )}
          </p>
          <div ref={waterfallChartRef}>
            <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
              <BarChart data={costWaterfall} margin={{ top: 18, right: 16, left: 8, bottom: 0 }}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis dataKey="name" {...CHART_AXIS} />
                <YAxis {...CHART_AXIS} width={72} tickFormatter={fmtAxisCurrency}
                  label={yAxisLabel('€ per year')} />
                <RTooltip
                  cursor={{ fill: 'var(--color-tint)' }}
                  content={(props: { active?: boolean; payload?: Array<{ payload?: { name: string; abs: number } }> }) => {
                    const row = props.active ? props.payload?.[0]?.payload : undefined
                    if (!row) return null
                    return (
                      <div className="rounded border border-border bg-bg px-2 py-1 text-[11px] shadow">
                        <div className="text-text font-medium">{row.name}</div>
                        <div className="text-muted font-mono">{fmtCurrency(row.abs)}</div>
                      </div>
                    )
                  }}
                />
                {/* Transparent offset bar lifts each step to its cumulative base. */}
                <Bar dataKey="base" stackId="wf" fill="transparent" isAnimationActive={false} />
                <Bar dataKey="value" stackId="wf" radius={[4, 4, 0, 0]} isAnimationActive={false}>
                  {costWaterfall.map((d, i) => <Cell key={i} fill={d.color} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      )}

      {/* ── Expansion CAPEX by component class ─────────────────── */}
      <ChartFrame
        title="New-build CAPEX by component class"
        figure={capexByClass.length > 0 ? `${fmtCurrency(totalExpansionCapex)}${costMode === 'lifetime' ? ' present value' : ' per year'}` : undefined}
        hint={costMode === 'lifetime' ? 'present value of upfront investment' : 'per year'}
        right={capexByClass.length > 0 && (
          <ChartActions
            chartRef={capexChartRef}
            onExportCSV={() => {
              // Suffix the filename with the active carrier so a user who
              // compares carriers doesn't end up overwriting the same
              // CSV. No suffix on "All" so the legacy filename survives.
              const carrierSuf = carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''
              downloadCSV(`expansion_capex_${costMode}${carrierSuf}.csv`,
                ['component', 'capex_EUR'],
                capexByClass.map(d => [d.name, d.capex]))
              toast.success('Exported')
            }}
            filename={`expansion_capex_${costMode}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`}
            report={{
              view: 'capacity-expansion', figure: `capex-by-class_${costMode}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`.slice(0, 64),
              unit: 'EUR', columns: ['component', 'capex_EUR'],
              rows: capexByClass.map(d => [d.name, d.capex]),
            }} />
        )}
        bodyClassName="p-3"
      >
        <p className="text-[11px] text-muted mb-3">
          Incremental investment cost of the <span className="font-medium text-text">new</span> capacity built by
          the optimiser{costMode === 'lifetime'
            ? ' (Δ × overnight cost discounted to year 0 via (1+r)^-(build year − reference year))'
            : ' (Δ × yearly capital cost)'}. Differs from the top-row CAPEX KPI, which covers <em>all</em>
          installed capacity including assets that already existed.
        </p>
        {capexByClass.length === 0 ? (
          <div className="py-7 text-center text-[11.5px] text-muted">
            No capacity-expansion costs (no extendable assets, or none were sized up).
          </div>
        ) : (
          <div ref={capexChartRef}>
            <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
              {/* maxBarSize: one asset class is a bar, not a full-width slab (audit finding 5). */}
              <BarChart data={capexByClass} margin={{ top: 18, right: 16, left: 8, bottom: 0 }} maxBarSize={72}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis dataKey="name" {...CHART_AXIS} />
                <YAxis {...CHART_AXIS} width={72} tickFormatter={fmtAxisCurrency}
                  label={yAxisLabel(costMode === 'lifetime' ? '€ (present value)' : '€ per year')} />
                <RTooltip {...CHART_TOOLTIP} formatter={(v: number) => fmtCurrency(v)} />
                <Bar dataKey="capex" radius={[4, 4, 0, 0]}>
                  {capexByClass.map((d, i) => (
                    <Cell key={i} fill={COMPONENT_COLOR[d.name] ?? 'var(--color-series-1)'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </ChartFrame>

      {/* ── Capacity expansion by period (multi-period runs only) ── */}
      {/* Auto-hides on single-period runs — perPeriod is empty when no asset
          carries a real build_year. Two charts: total capacity + CAPEX per
          period, then the same CAPEX broken down by component class. */}
      {perPeriod.length > 0 && (
        <>
          <ChartFrame
            title="Capacity added per build year"
            figure={chartFigure(fmtPower(perPeriod.reduce((a, p) => a + p.capacityAdded, 0)), 'added')}
            hint="grouped by build year"
            right={
              <ChartActions
                chartRef={perPeriodCapRef}
                onExportCSV={() => {
                  const carrierSuf = carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''
                  downloadCSV(`capacity_expansion_by_period${carrierSuf}.csv`,
                    ['period', 'capacity_added', 'capex_EUR'],
                    perPeriod.map(p => [p.period, p.capacityAdded, p.capex]))
                  toast.success('Exported')
                }}
                filename={`capacity_expansion_by_period${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`}
                report={{
                  view: 'capacity-expansion', figure: `added-per-build-year_${costMode}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`.slice(0, 64),
                  columns: ['period', 'capacity_added', 'capex_EUR'],
                  rows: perPeriod.map(p => [p.period, p.capacityAdded, p.capex]),
                }} />
            }
            bodyClassName="p-3"
          >
            <p className="text-[11px] text-muted mb-3">
              New capacity and incremental investment the optimiser placed in
              each investment period (the asset’s build year). Capacity
              is a nameplate sum across component classes (MW · MVA · MWh);
              the cost is {costMode === 'lifetime' ? 'present-value upfront investment' : 'per year'}.
            </p>
            <div ref={perPeriodCapRef}>
              <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
                <BarChart data={perPeriod} margin={{ top: 18, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid {...CHART_GRID} />
                  <XAxis dataKey="period" {...CHART_AXIS} />
                  <YAxis yAxisId="cap" {...CHART_AXIS}
                    tickFormatter={(v: number) => fmtPower(v, 0)}
                    label={yAxisLabel('Capacity added')} />
                  <YAxis yAxisId="capex" orientation="right" {...CHART_AXIS}
                    tickFormatter={fmtAxisCurrency} />
                  <RTooltip {...CHART_TOOLTIP}
                    formatter={(v: number, name: string) =>
                      name === 'Total CAPEX' ? fmtCurrency(v) : fmtPower(v)} />
                  <Legend {...CHART_LEGEND} />
                  <Bar yAxisId="cap" dataKey="capacityAdded" name="Capacity added"
                    fill={carrierColour('wind')} radius={[4, 4, 0, 0]} />
                  <Bar yAxisId="capex" dataKey="capex" name="Total CAPEX"
                    fill="var(--color-series-7)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartFrame>

          <ChartFrame
            title="Investment by asset class, per period"
            figure={`${fmtCurrency(perPeriod.reduce((a, p) => a + p.capex, 0))}${costMode === 'lifetime' ? ' present value' : ' per year'}`}
            hint={costMode === 'lifetime' ? 'present value of upfront investment' : 'per year'}
            right={
              <ChartActions
                chartRef={perPeriodClassRef}
                onExportCSV={() => {
                  const carrierSuf = carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''
                  downloadCSV(`investment_by_class_per_period${carrierSuf}.csv`,
                    ['period', ...perPeriodClasses, 'total_EUR'],
                    perPeriod.map(p => [
                      p.period,
                      ...perPeriodClasses.map(c => p[c] ?? 0),
                      p.capex,
                    ]))
                  toast.success('Exported')
                }}
                filename={`investment_by_class_per_period${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`}
                report={{
                  view: 'capacity-expansion', figure: `investment-by-class_${costMode}${carrierFilter.isFiltered ? `_${carrierFilter.selectedCarrier}` : ''}`.slice(0, 64),
                  unit: 'EUR', columns: ['period', ...perPeriodClasses, 'total_EUR'],
                  rows: perPeriod.map(p => [p.period, ...perPeriodClasses.map(c => p[c] ?? 0), p.capex]),
                }} />
            }
            bodyClassName="p-3"
          >
            <p className="text-[11px] text-muted mb-3">
              The same per-period investment, broken down by component class —
              shows which technologies the optimiser invested in, and when.
            </p>
            <div ref={perPeriodClassRef}>
              <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
                <BarChart data={perPeriod} margin={{ top: 18, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid {...CHART_GRID} />
                  <XAxis dataKey="period" {...CHART_AXIS} />
                  <YAxis {...CHART_AXIS} width={72} tickFormatter={fmtAxisCurrency}
                    label={yAxisLabel(costMode === 'lifetime' ? '€ (present value)' : '€ per year')} />
                  <RTooltip {...CHART_TOOLTIP} formatter={(v: number) => fmtCurrency(v)} />
                  <Legend {...CHART_LEGEND} />
                  {perPeriodClasses.map(c => (
                    <Bar key={c} dataKey={c} name={c} stackId="capex"
                      fill={COMPONENT_COLOR[c] ?? 'var(--color-series-1)'} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartFrame>
        </>
      )}

      {/* ── Per-class disaggregated tables ─────────────────────── */}
      <section className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-baseline gap-2">
            <h3 className="text-h3 font-semibold text-text">Investments by asset</h3>
            <span className="text-[11px] text-muted">
              {totalSized} asset{totalSized === 1 ? '' : 's'} expanded
              {carrierFilter.isFiltered && ` · filtered to ${carrierFilter.selectedCarrier}`}
            </span>
          </div>
          {/* Carrier filter strip — scopes the per-class tables, CAPEX-by-class
              chart, and per-period charts. Top-row KPIs stay full-system
              because n.statistics()'s aggregates can't be sliced client-side
              without losing per-carrier accuracy. */}
          <CarrierFilter {...bindCarrierFilter(carrierFilter, availableCarriers)} label="Carrier" />
        </div>

        <UnbuiltBatteryNotes wear={decomposition?.battery_wear} />
        {totalSized === 0 ? (
          <div className="border border-border rounded p-4 text-center text-xs text-muted">
            {carrierFilter.isFiltered
              ? `No expanded assets match carrier "${carrierFilter.selectedCarrier}". Switch the filter to "All" to see every expanded asset.`
              : 'No assets had capacity expansion (every extendable asset stayed at its initial size).'}
          </div>
        ) : (
          <>
            {visibleGens.length > 0 && (
              <GenerationTable rows={visibleGens} costMode={costMode} />
            )}
            {visibleLines.length > 0 && (
              <LinesTable rows={visibleLines} />
            )}
            {visibleTransformers.length > 0 && (
              <TransformersTable rows={visibleTransformers} />
            )}
            {visibleStorage.length > 0 && (
              <StorageTable rows={visibleStorage} cells={shortCells} wear={decomposition} />
            )}
            {visibleStores.length > 0 && (
              <StoresTable rows={visibleStores} cells={shortCells} wear={decomposition} />
            )}
            {visibleLinks.length > 0 && (
              <LinksTable rows={visibleLinks} />
            )}
          </>
        )}
      </section>

      {/* ── Retired assets ─────────────────────────────────────── */}
      {/* Only renders when at least one asset shrank below its initial size.
          For typical electricity runs this is empty (most assets are either
          non-extendable or have p_nom_min ≥ p_nom, making decommissioning
          infeasible). Shown right after Investments so the user has both
          directions of capacity change in one place. */}
      {totalRetired > 0 && (
        <section className="flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <h3 className="text-h3 font-semibold text-text">Retired assets</h3>
            <span className="text-[11px] text-muted">
              {totalRetired} asset{totalRetired === 1 ? '' : 's'} retired
              {' · saves '}{fmtCapexCell(totalRetirementSavings, 2)}
            </span>
          </div>
          {visibleRetiredGens.length > 0       && <RetirementGenerationTable rows={visibleRetiredGens} costMode={costMode} />}
          {visibleRetiredLines.length > 0      && <RetirementLinesTable rows={visibleRetiredLines} />}
          {visibleRetiredTransformers.length > 0 && <RetirementTransformersTable rows={visibleRetiredTransformers} />}
          {visibleRetiredStorage.length > 0    && <RetirementStorageTable rows={visibleRetiredStorage} />}
          {visibleRetiredStores.length > 0     && <RetirementStoresTable rows={visibleRetiredStores} />}
          {visibleRetiredLinks.length > 0      && <RetirementLinksTable rows={visibleRetiredLinks} />}
        </section>
      )}
    </div>
  )
}

// ── Subsection table primitives ────────────────────────────────────────────
// One wrapper takes the title + count + columns + CSV export, every per-class
// table just declares what its row looks like. Keeps the per-class tables
// consistent without making every body cell pluggable through props.

function SubTable({
  title, color, count, onExport, children, searchSlot,
}: {
  title: string; color: string; count: number; onExport: () => void
  children: React.ReactNode
  // Optional filter/search input rendered between the count and the CSV
  // button. The wrapping table opts in by passing a <TableSearchBox/> from
  // its own `useFilterableTable` hook — keeps the SubTable shell oblivious
  // to filter state so tables that don't need filtering stay unchanged.
  searchSlot?: React.ReactNode
}) {
  return (
    <div className="border border-border rounded overflow-hidden">
      <div
        className="flex items-center justify-between px-3 py-1.5 border-b border-border gap-2 flex-wrap"
        style={{ background: `${color}10` }}
      >
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded"
            style={{ background: `${color}25`, color }}>
            {title}
          </span>
          <span className="text-[11px] text-muted">{count} asset{count === 1 ? '' : 's'} expanded</span>
        </div>
        <div className="flex items-center gap-2 ml-auto">
          {searchSlot}
          <button
            onClick={onExport}
            className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
          ><Download size={11} /> CSV</button>
        </div>
      </div>
      <div className="overflow-auto max-h-72">
        <table className="w-full text-xs border-collapse" style={{ minWidth: 640 }}>
          {children}
        </table>
      </div>
    </div>
  )
}

const Th = ({ children, align = 'left' }: { children: React.ReactNode; align?: 'left' | 'right' }) => (
  <th className={`px-2 py-1.5 text-[10px] font-semibold text-muted uppercase tracking-wide whitespace-nowrap ${align === 'right' ? 'text-right' : 'text-left'}`}>
    {children}
  </th>
)
const Td = ({ children, align = 'left', mono = false, bold = false, color }: {
  children: React.ReactNode; align?: 'left' | 'right'; mono?: boolean; bold?: boolean; color?: string
}) => (
  <td
    className={`px-2 py-1 text-[11px] ${align === 'right' ? 'text-right' : ''} ${mono ? 'font-mono' : ''} ${bold ? 'font-semibold' : ''}`}
    style={color ? { color } : undefined}
  >{children}</td>
)
const RowBg = ({ i, children }: { i: number; children: React.ReactNode }) => (
  <tr className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>{children}</tr>
)

// ── Generation (Generators) ─────────────────────────────────────────────────
// Combined conventional + renewable in one table; a `Type` column tells them
// apart so the user can sort/scan by category without splitting into two
// sub-tables (which would inflate vertical space for small networks).
function GenerationTable({ rows, costMode }: { rows: SizedRowBase[]; costMode: CostMode }) {
  type GenKey = 'name' | 'type' | 'carrier' | 'initial' | 'delta' | 'optimal' | 'build_year' | 'capital_cost' | 'capex'
  const ft = useFilterableTable<SizedRowBase, GenKey>({
    rows,
    initialSortKey: null,
    getSearchText: r => [
      r.name, r.carrier ?? '',
      isRenewableCarrier(r.carrier ?? '') ? 'renewable' : 'conventional',
    ].join(' ').toLowerCase(),
    getValue: (r, k) => {
      if (k === 'type') return isRenewableCarrier(r.carrier ?? '') ? 'renewable' : 'conventional'
      if (k === 'name' || k === 'carrier') return r[k] ?? ''
      return r[k] as number
    },
  })
  const exportCSV = () => downloadCSV(
    'results_generation_expansion.csv',
    ['name', 'type', 'carrier', 'initial_MW', 'optimal_MW', 'delta_MW',
     'build_year', 'annualised_capital_cost_EUR_per_MW', 'capex_EUR'],
    ft.rows.map(r => [
      r.name,
      isRenewableCarrier(r.carrier ?? '') ? 'Renewable' : 'Conventional',
      r.carrier ?? '',
      r.initial, r.optimal, r.delta,
      r.build_year, r.capital_cost, r.capex,
    ]),
  )
  return (
    <SubTable
      title="Generation" color={COMPONENT_COLOR.Generator} count={rows.length}
      onExport={exportCSV}
      searchSlot={<TableSearchBox value={ft.search} onChange={ft.setSearch} placeholder="Filter by name / carrier…" />}
    >
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border text-[10px] font-semibold text-muted uppercase tracking-wide">
          <SortHeader columnKey="name"         label="Name"        sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('name')}         className="px-2" />
          <SortHeader columnKey="type"         label="Type"        sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('type')}         className="px-2" />
          <SortHeader columnKey="carrier"      label="Carrier"     sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('carrier')}      className="px-2" />
          <SortHeader columnKey="initial"      label="Initial"     sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('initial')}      className="px-2" align="right" />
          <SortHeader columnKey="delta"        label="Built"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('delta')}        className="px-2" align="right" />
          <SortHeader columnKey="optimal"      label="Total"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('optimal')}      className="px-2" align="right" />
          <SortHeader columnKey="build_year"   label="Build year"  sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('build_year')}   className="px-2" align="right" />
          <SortHeader columnKey="capital_cost" label={perUnitCapexLabel(costMode)} sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('capital_cost')} className="px-2" align="right" />
          <SortHeader columnKey="capex"        label="CAPEX"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('capex')}        className="px-2" align="right" />
        </tr>
      </thead>
      <tbody>
        {ft.rows.map((r, i) => {
          const isRen = isRenewableCarrier(r.carrier ?? '')
          return (
            <RowBg i={i} key={`${r.name}@${r.build_year}`}>
              <Td mono>{r.name}</Td>
              <Td>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                  isRen ? 'bg-success/15 text-success' : 'bg-warn/15 text-warn'
                }`}>{isRen ? 'Renewable' : 'Conventional'}</span>
              </Td>
              <Td><span className="text-muted">{r.carrier}</span></Td>
              <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
              <Td align="right" mono color="var(--color-success)">+{fmtPower(r.delta, 1)}</Td>
              <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
              <Td align="right" mono>{r.build_year || '—'}</Td>
              <Td align="right" mono>{fmtCapexCell(r.capital_cost)}</Td>
              <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
            </RowBg>
          )
        })}
      </tbody>
    </SubTable>
  )
}

// ── Lines ───────────────────────────────────────────────────────────────────
// MVA per asset = s_nom. Length stays per-line (km). build_year is uncommon
// on Line in older PyPSA versions; rendered as "—" when missing.
function LinesTable({ rows }: { rows: SizedLineRow[] }) {
  const exportCSV = () => downloadCSV(
    'results_lines_expansion.csv',
    ['name', 'length_km', 'initial_MVA', 'optimal_MVA', 'delta_MVA',
     'build_year', 'annualised_capital_cost_EUR_per_MVA_km', 'capex_EUR'],
    rows.map(r => [r.name, r.length, r.initial, r.optimal, r.delta, r.build_year, r.capital_cost, r.capex]),
  )
  return (
    <SubTable title="Lines" color={COMPONENT_COLOR.Line} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th>
          <Th align="right">Length</Th>
          <Th align="right">Initial</Th><Th align="right">Built</Th><Th align="right">Total</Th>
          <Th align="right">Build year</Th>
          <Th align="right">CAPEX</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td align="right" mono>{r.length ? `${r.length.toFixed(1)} km` : '—'}</Td>
            <Td align="right" mono>{fmtPower(r.initial, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono color="var(--color-success)">+{fmtPower(r.delta, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

// ── Transformers ────────────────────────────────────────────────────────────
// PyPSA models transformer rating as s_nom (MVA). We don't render a Carrier
// column because Transformer doesn't carry one in PyPSA's data model.
function TransformersTable({ rows }: { rows: SizedRowBase[] }) {
  const exportCSV = () => downloadCSV(
    'results_transformers_expansion.csv',
    ['name', 'initial_MVA', 'optimal_MVA', 'delta_MVA', 'build_year',
     'annualised_capital_cost_EUR_per_MVA', 'capex_EUR'],
    rows.map(r => [r.name, r.initial, r.optimal, r.delta, r.build_year, r.capital_cost, r.capex]),
  )
  return (
    <SubTable title="Transformers" color={COMPONENT_COLOR.Transformer} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th>
          <Th align="right">Initial</Th><Th align="right">Built</Th><Th align="right">Total</Th>
          <Th align="right">Build year</Th>
          <Th align="right">CAPEX</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td align="right" mono>{fmtPower(r.initial, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono color="var(--color-success)">+{fmtPower(r.delta, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

// ── Storage Units ──────────────────────────────────────────────────────────
// StorageUnit's "size" is power (p_nom MW); the energy rating MWh is derived
// as p_nom × max_hours. Both shown so the user can spot if max_hours was set
// inconsistently across the storage fleet.
function StorageTable({ rows, cells, wear }: { rows: SizedStorageRow[]; cells?: ShortLivedCells[]; wear?: ObjectiveDecomposition | null }) {
  type SKey = 'name' | 'carrier' | 'initial' | 'delta' | 'optimal' | 'max_hours' | 'optimal_energy' | 'build_year' | 'capex'
  const ft = useFilterableTable<SizedStorageRow, SKey>({
    rows,
    getSearchText: r => [r.name, r.carrier ?? ''].join(' ').toLowerCase(),
    getValue: (r, k) => (k === 'name' || k === 'carrier') ? (r[k] ?? '') : r[k] as number,
  })
  const exportCSV = () => downloadCSV(
    'results_storage_expansion.csv',
    ['name', 'carrier', 'initial_MW', 'optimal_MW', 'delta_MW',
     'max_hours', 'optimal_MWh', 'build_year',
     'annualised_capital_cost_EUR_per_MW', 'capex_EUR'],
    ft.rows.map(r => [
      r.name, r.carrier ?? '',
      r.initial, r.optimal, r.delta,
      r.max_hours, r.optimal_energy, r.build_year,
      r.capital_cost, r.capex,
    ]),
  )
  return (
    <SubTable
      title="Storage Units" color={COMPONENT_COLOR.StorageUnit} count={rows.length}
      onExport={exportCSV}
      searchSlot={<TableSearchBox value={ft.search} onChange={ft.setSearch} placeholder="Filter…" />}
    >
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border text-[10px] font-semibold text-muted uppercase tracking-wide">
          <SortHeader columnKey="name"           label="Name"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('name')}           className="px-2" />
          <SortHeader columnKey="carrier"        label="Carrier"    sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('carrier')}        className="px-2" />
          <SortHeader columnKey="initial"        label="Initial"    sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('initial')}        className="px-2" align="right" />
          <SortHeader columnKey="delta"          label="Built"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('delta')}          className="px-2" align="right" />
          <SortHeader columnKey="optimal"        label="Total"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('optimal')}        className="px-2" align="right" />
          <SortHeader columnKey="max_hours"      label="Hours"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('max_hours')}      className="px-2" align="right" />
          <SortHeader columnKey="optimal_energy" label="Energy"     sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('optimal_energy')} className="px-2" align="right" />
          <SortHeader columnKey="build_year"     label="Build year" sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('build_year')}     className="px-2" align="right" />
          <SortHeader columnKey="capex"          label="CAPEX"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('capex')}          className="px-2" align="right" />
        </tr>
      </thead>
      <tbody>
        {ft.rows.map((r, i) => (
          <Fragment key={`${r.name}@${r.build_year}`}>
          <RowBg i={i}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
            <Td align="right" mono color="var(--color-success)">+{fmtPower(r.delta, 1)}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.max_hours ? r.max_hours.toFixed(1) : '—'}</Td>
            <Td align="right" mono>{fmtEnergy(r.optimal_energy, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
          </RowBg>
          <BatteryCellRows name={r.name} cells={cells} wear={wear?.battery_wear} notCharged={wear?.battery_wear_not_charged}
            outOfRange={wear?.battery_wear_out_of_range} columns={9} />
          </Fragment>
        ))}
      </tbody>
    </SubTable>
  )
}

// ── Stores ─────────────────────────────────────────────────────────────────
// Store's primary capacity is energy (e_nom MWh) — they have no separate
// power rating in PyPSA (that's the connected Link's job).
function StoresTable({ rows, cells, wear }: { rows: SizedRowBase[]; cells?: ShortLivedCells[]; wear?: ObjectiveDecomposition | null }) {
  const exportCSV = () => downloadCSV(
    'results_stores_expansion.csv',
    ['name', 'carrier', 'initial_MWh', 'optimal_MWh', 'delta_MWh',
     'build_year', 'annualised_capital_cost_EUR_per_MWh', 'capex_EUR'],
    rows.map(r => [r.name, r.carrier ?? '', r.initial, r.optimal, r.delta, r.build_year, r.capital_cost, r.capex]),
  )
  return (
    <SubTable title="Stores" color={COMPONENT_COLOR.Store} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th><Th>Carrier</Th>
          <Th align="right">Initial</Th><Th align="right">Built</Th><Th align="right">Total</Th>
          <Th align="right">Build year</Th>
          <Th align="right">CAPEX</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <Fragment key={`${r.name}@${r.build_year}`}>
          <RowBg i={i}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtEnergy(r.initial, 1)}</Td>
            <Td align="right" mono color="var(--color-success)">+{fmtEnergy(r.delta, 1)}</Td>
            <Td align="right" mono>{fmtEnergy(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
          </RowBg>
          <BatteryCellRows name={r.name} cells={cells} wear={wear?.battery_wear} notCharged={wear?.battery_wear_not_charged} columns={7} store />
          </Fragment>
        ))}
      </tbody>
    </SubTable>
  )
}

// ── Links (power-flow conversion devices: electrolysers, fuel cells, P2H) ──
function LinksTable({ rows }: { rows: SizedRowBase[] }) {
  type LKey = 'name' | 'carrier' | 'initial' | 'delta' | 'optimal' | 'build_year' | 'capex'
  const ft = useFilterableTable<SizedRowBase, LKey>({
    rows,
    getSearchText: r => [r.name, r.carrier ?? ''].join(' ').toLowerCase(),
    getValue: (r, k) => (k === 'name' || k === 'carrier') ? (r[k] ?? '') : r[k] as number,
  })
  const exportCSV = () => downloadCSV(
    'results_links_expansion.csv',
    ['name', 'carrier', 'initial_MW', 'optimal_MW', 'delta_MW',
     'build_year', 'annualised_capital_cost_EUR_per_MW', 'capex_EUR'],
    ft.rows.map(r => [r.name, r.carrier ?? '', r.initial, r.optimal, r.delta, r.build_year, r.capital_cost, r.capex]),
  )
  return (
    <SubTable
      title="Links" color={COMPONENT_COLOR.Link} count={rows.length}
      onExport={exportCSV}
      searchSlot={<TableSearchBox value={ft.search} onChange={ft.setSearch} placeholder="Filter…" />}
    >
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border text-[10px] font-semibold text-muted uppercase tracking-wide">
          <SortHeader columnKey="name"       label="Name"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('name')}       className="px-2" />
          <SortHeader columnKey="carrier"    label="Carrier"    sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('carrier')}    className="px-2" />
          <SortHeader columnKey="initial"    label="Initial"    sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('initial')}    className="px-2" align="right" />
          <SortHeader columnKey="delta"      label="Built"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('delta')}      className="px-2" align="right" />
          <SortHeader columnKey="optimal"    label="Total"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('optimal')}    className="px-2" align="right" />
          <SortHeader columnKey="build_year" label="Build year" sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('build_year')} className="px-2" align="right" />
          <SortHeader columnKey="capex"      label="CAPEX"      sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('capex')}      className="px-2" align="right" />
        </tr>
      </thead>
      <tbody>
        {ft.rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
            <Td align="right" mono color="var(--color-success)">+{fmtPower(r.delta, 1)}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.capex)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Retirement tables — same structural template as the Investments tables, with
// (retired, savings) replacing (delta, capex). Coloured danger-red on the
// minus column so retirements are visually distinct from green expansion rows.
// Build year column shows when the asset was originally placed in service —
// useful for "is the optimiser ripping out my newest stuff or my oldest?"
// inspection.
// ─────────────────────────────────────────────────────────────────────────────

const RETIRED_COLOR = 'var(--color-danger)'  // danger red — applies to all retirement table headers

function RetirementGenerationTable({ rows, costMode }: { rows: RetiredRowBase[]; costMode: CostMode }) {
  const exportCSV = () => downloadCSV(
    'results_generation_retired.csv',
    ['name', 'type', 'carrier', 'initial_MW', 'optimal_MW', 'retired_MW',
     'build_year', 'annualised_capital_cost_EUR_per_MW', 'savings_EUR'],
    rows.map(r => [
      r.name,
      isRenewableCarrier(r.carrier ?? '') ? 'Renewable' : 'Conventional',
      r.carrier ?? '',
      r.initial, r.optimal, r.retired,
      r.build_year, r.capital_cost, r.savings,
    ]),
  )
  return (
    <SubTable title="Generation" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th><Th>Type</Th><Th>Carrier</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Build year</Th>
          <Th align="right">{perUnitCapexLabel(costMode)}</Th><Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => {
          const isRen = isRenewableCarrier(r.carrier ?? '')
          return (
            <RowBg i={i} key={`${r.name}@${r.build_year}`}>
              <Td mono>{r.name}</Td>
              <Td>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                  isRen ? 'bg-success/15 text-success' : 'bg-warn/15 text-warn'
                }`}>{isRen ? 'Renewable' : 'Conventional'}</span>
              </Td>
              <Td><span className="text-muted">{r.carrier}</span></Td>
              <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
              <Td align="right" mono color={RETIRED_COLOR}>−{fmtPower(r.retired, 1)}</Td>
              <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
              <Td align="right" mono>{r.build_year || '—'}</Td>
              <Td align="right" mono>{fmtCapexCell(r.capital_cost)}</Td>
              <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
            </RowBg>
          )
        })}
      </tbody>
    </SubTable>
  )
}

function RetirementLinesTable({ rows }: { rows: RetiredLineRow[] }) {
  const exportCSV = () => downloadCSV(
    'results_lines_retired.csv',
    ['name', 'length_km', 'initial_MVA', 'optimal_MVA', 'retired_MVA',
     'build_year', 'annualised_capital_cost_EUR_per_MVA_km', 'savings_EUR'],
    rows.map(r => [r.name, r.length, r.initial, r.optimal, r.retired, r.build_year, r.capital_cost, r.savings]),
  )
  return (
    <SubTable title="Lines" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th>
          <Th align="right">Length</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Build year</Th>
          <Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td align="right" mono>{r.length ? `${r.length.toFixed(1)} km` : '—'}</Td>
            <Td align="right" mono>{fmtPower(r.initial, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono color={RETIRED_COLOR}>−{fmtPower(r.retired, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

function RetirementTransformersTable({ rows }: { rows: RetiredRowBase[] }) {
  const exportCSV = () => downloadCSV(
    'results_transformers_retired.csv',
    ['name', 'initial_MVA', 'optimal_MVA', 'retired_MVA', 'build_year',
     'annualised_capital_cost_EUR_per_MVA', 'savings_EUR'],
    rows.map(r => [r.name, r.initial, r.optimal, r.retired, r.build_year, r.capital_cost, r.savings]),
  )
  return (
    <SubTable title="Transformers" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Build year</Th>
          <Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td align="right" mono>{fmtPower(r.initial, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono color={RETIRED_COLOR}>−{fmtPower(r.retired, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1).replace('MW', 'MVA')}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

function RetirementStorageTable({ rows }: { rows: RetiredStorageRow[] }) {
  const exportCSV = () => downloadCSV(
    'results_storage_retired.csv',
    ['name', 'carrier', 'initial_MW', 'optimal_MW', 'retired_MW',
     'max_hours', 'retired_MWh', 'build_year',
     'annualised_capital_cost_EUR_per_MW', 'savings_EUR'],
    rows.map(r => [
      r.name, r.carrier ?? '',
      r.initial, r.optimal, r.retired,
      r.max_hours, r.retired_energy, r.build_year,
      r.capital_cost, r.savings,
    ]),
  )
  return (
    <SubTable title="Storage Units" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th><Th>Carrier</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Hours</Th>
          <Th align="right">Energy retired</Th>
          <Th align="right">Build year</Th>
          <Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
            <Td align="right" mono color={RETIRED_COLOR}>−{fmtPower(r.retired, 1)}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.max_hours ? r.max_hours.toFixed(1) : '—'}</Td>
            <Td align="right" mono>{fmtEnergy(r.retired_energy, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

function RetirementStoresTable({ rows }: { rows: RetiredRowBase[] }) {
  const exportCSV = () => downloadCSV(
    'results_stores_retired.csv',
    ['name', 'carrier', 'initial_MWh', 'optimal_MWh', 'retired_MWh',
     'build_year', 'annualised_capital_cost_EUR_per_MWh', 'savings_EUR'],
    rows.map(r => [r.name, r.carrier ?? '', r.initial, r.optimal, r.retired, r.build_year, r.capital_cost, r.savings]),
  )
  return (
    <SubTable title="Stores" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th><Th>Carrier</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Build year</Th>
          <Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtEnergy(r.initial, 1)}</Td>
            <Td align="right" mono color={RETIRED_COLOR}>−{fmtEnergy(r.retired, 1)}</Td>
            <Td align="right" mono>{fmtEnergy(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}

function RetirementLinksTable({ rows }: { rows: RetiredRowBase[] }) {
  const exportCSV = () => downloadCSV(
    'results_links_retired.csv',
    ['name', 'carrier', 'initial_MW', 'optimal_MW', 'retired_MW',
     'build_year', 'annualised_capital_cost_EUR_per_MW', 'savings_EUR'],
    rows.map(r => [r.name, r.carrier ?? '', r.initial, r.optimal, r.retired, r.build_year, r.capital_cost, r.savings]),
  )
  return (
    <SubTable title="Links" color={RETIRED_COLOR} count={rows.length} onExport={exportCSV}>
      <thead className="sticky top-0 bg-bg-2 z-10">
        <tr className="border-b border-border">
          <Th>Name</Th><Th>Carrier</Th>
          <Th align="right">Initial</Th><Th align="right">Retired</Th><Th align="right">Remaining</Th>
          <Th align="right">Build year</Th>
          <Th align="right">Savings</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <RowBg i={i} key={`${r.name}@${r.build_year}`}>
            <Td mono>{r.name}</Td>
            <Td><span className="text-muted">{r.carrier ?? ''}</span></Td>
            <Td align="right" mono>{fmtPower(r.initial, 1)}</Td>
            <Td align="right" mono color={RETIRED_COLOR}>−{fmtPower(r.retired, 1)}</Td>
            <Td align="right" mono>{fmtPower(r.optimal, 1)}</Td>
            <Td align="right" mono>{r.build_year || '—'}</Td>
            <Td align="right" mono bold>{fmtCapexCell(r.savings)}</Td>
          </RowBg>
        ))}
      </tbody>
    </SubTable>
  )
}
