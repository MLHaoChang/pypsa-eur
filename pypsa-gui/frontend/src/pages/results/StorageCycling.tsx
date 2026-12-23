import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
} from 'recharts'
import { networkApi } from '../../api/network'
import { displayedResultsApi } from '../../api/displayedResults'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import type { StorageUnit } from '../../api/types'
import {
  type TSPayload, WindowCapBanner, useWeightCtx, snapshotWeightAt,
  CHART_GRID, CHART_AXIS, CHART_TOOLTIP, yAxisLabel,
  ChartFrame, CHART_HEIGHT, carrierColour,
  ChartZero,
} from './shared'
import { resolveRange, useResultsFilter } from './filterContext'
import { useResultsWindow } from '../../hooks/useResultsWindow'
import ResultState from '../../components/ResultState'
import { useFilterableTable, TableSearchBox, SortHeader } from './useFilterableTable'
import ReserveCommitments from './ReserveCommitments'
import { failedReadState } from '../../components/ResultState'

// ── Storage cycling result tab ──────────────────────────────────────────────
// Per-storage-unit cycle count (Σ |p| × Δt ÷ (2 × p_nom_opt × duration))
// computed directly from `storage_units_t.p` so the result is correct
// regardless of whether `vintage_results` is populated. Aggregates per
// carrier (battery / hydrogen / heat / pumped hydro) for the headline view
// and offers a per-unit drill-down. Respects the period filter — when a
// specific period is selected, the throughput is restricted to that period's
// snapshots.

const STORAGE_BATTERY_ALIASES  = new Set(['battery', 'bess', 'li-ion', 'lithium', 'lithium-ion'])
const STORAGE_HYDROGEN_ALIASES = new Set(['h2', 'hydrogen', 'h2 storage', 'h2_storage', 'hydrogen storage'])
const STORAGE_HEAT_ALIASES     = new Set(['heat', 'thermal', 'tes', 'thermal storage', 'heat storage'])
const STORAGE_PHS_ALIASES      = new Set(['phs', 'pumped hydro', 'pumped storage', 'psh'])
function storageCarrierKey(raw: string | undefined | null): string {
  const c = (raw ?? '').trim().toLowerCase()
  if (STORAGE_BATTERY_ALIASES.has(c))  return 'battery'
  if (STORAGE_HYDROGEN_ALIASES.has(c)) return 'hydrogen'
  if (STORAGE_HEAT_ALIASES.has(c))     return 'heat'
  if (STORAGE_PHS_ALIASES.has(c))      return 'pumped_hydro'
  return c || 'unspecified'
}
function storageCarrierLabel(k: string): string {
  if (k === 'battery')      return 'Battery'
  if (k === 'hydrogen')     return 'Hydrogen'
  if (k === 'heat')         return 'Heat'
  if (k === 'pumped_hydro') return 'Pumped Hydro'
  if (k === 'unspecified')  return 'Unspecified'
  return k.charAt(0).toUpperCase() + k.slice(1)
}

interface UnitRow {
  name: string
  carrier: string
  pNom: number
  energyCap: number
  throughput: number
  cycles: number
}

// Per-period cumulative capacity for a vintage-expanded asset:
// initial + Σ vintages with build_year ≤ period. Returns null when the asset
// has no vintage entry (the caller should fall back to the parent's final
// p_nom_opt × max_hours in that case).
interface VintageResultsShape {
  results: Record<string, Record<string, {
    capacity_field: string
    initial_capacity: number
    periods: Array<{ build_year: number; p_nom_opt: number }>
  }>>
}
function vintageCapAtPeriod(
  vr: VintageResultsShape | null | undefined,
  componentClass: 'StorageUnit',
  assetName: string,
  period: number,
): number | null {
  if (!vr) return null
  const compMap = vr.results?.[componentClass]
  if (!compMap) return null
  const entry = compMap[assetName]
  if (!entry) return null
  let cap = entry.initial_capacity ?? 0
  for (const v of entry.periods ?? []) {
    if (v.build_year <= period) cap += v.p_nom_opt ?? 0
  }
  return Number.isFinite(cap) ? cap : null
}

export default function StorageCycling() {
  const currentProject = useUIStore(s => s.currentProject)
  const filter = useResultsFilter()
  // Positional bounds for the active Horizon filter, resolved against the
  // SNAPSHOT INDEX (not a results payload) — same hook Dispatch uses so the
  // storage-dispatch query below can be windowed before any payload exists.
  const { win, winValid, fetchRange } = useResultsWindow(currentProject)
  // A5.2: the dispatch as a bound view, so a chat navigation can prove the figures shown.
  const { data: displayed, isFetched: dispatchFetched, isError, error: readError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'storage', win.from, win.to),
    queryFn: () => displayedResultsApi.storage(fetchRange),
    enabled: winValid,
  })
  const storPowerTS = displayed?.data
  const { data: storageUnits = [], isSuccess: unitsLoaded } = useQuery({ queryKey: nk(currentProject, 'storage_units'), queryFn: networkApi.getStorageUnits })
  const { data: vintageResults } = useQuery({ queryKey: nk(currentProject, 'results', 'vintage_results'), queryFn: networkApi.listVintageResults })

  // Resolve the row range using the same snapshot timeline the dispatch
  // chart uses. Defaults to the full series when no horizon filter / period
  // is active. `useWeightCtx` (shared.tsx) also hands back the weight
  // context (snapshot_weightings + investment_period_weightings) the
  // throughput accumulator below reads via `snapshotWeightAt` — single
  // recipe shared with every other Results tab instead of a local `snap`
  // query + hand-rolled weight lookup.
  const { weightCtx, refIndex, refPeriods } = useWeightCtx(storPowerTS as TSPayload | null)
  const range = resolveRange(refIndex, filter, refPeriods)

  // Per-unit accumulator. Walks the storage-power TS once and aggregates
  // |p| × snap_weight per (asset, period). Per-period capacity comes from
  // vintage_results (initial + Σ vintages with build_year ≤ P) so a battery
  // that was 50 MW in 2026 and grew to 472 MW in 2028 reads the correct
  // 200 MWh denominator for 2026 instead of the final 1888 MWh.
  //
  // Without this, period-filtered cycles for early years collapse to
  // throughput / (2 × FINAL_cap) and a battery running near daily cycling
  // (~365 cycles/year) on its early 50 MW shows as ~42 — the user-reported
  // bug. See projects.py:_per_period_pnom for the matching backend logic.
  const units: UnitRow[] = useMemo(() => {
    const ts = storPowerTS as TSPayload | null
    if (!ts || ts.data.length === 0) return []
    const meta = new Map<string, { pNom: number; maxHours: number; carrier: string }>()
    for (const s of storageUnits as StorageUnit[]) {
      const pNom = Number((s as unknown as { p_nom_opt?: number }).p_nom_opt
                  ?? (s as unknown as { p_nom?: number }).p_nom
                  ?? 0)
      const maxHours = Number((s as unknown as { max_hours?: number }).max_hours ?? 0)
      meta.set(s.name, { pNom, maxHours, carrier: storageCarrierKey(s.carrier) })
    }
    // Snapshot weight is resolved via the shared `snapshotWeightAt`
    // (shared.tsx) rather than a local Map — that helper already keys by
    // snapshot ISO (flat) or `period|timestep` (multi-period) instead of
    // array position, which matters here because `storPowerTS` — and
    // therefore `row` below — can be a WINDOWED slice (row 0 is whichever
    // absolute snapshot the window starts at, not absolute row 0) while
    // `weightCtx.snapshotWeights` always covers the FULL horizon. A
    // positional `weight[row]` read would silently pull the wrong
    // snapshot's weight whenever the window didn't start at row 0.
    //
    // Basis: 'generators', NOT 'objective'. Storage throughput (MWh) is an
    // ENERGY quantity — `routers/results.py::get_asset_economics` (backend,
    // :3308-3310) draws the same line: `w_vals_energy` (snapshot_weightings.
    // generators) for energy columns, `w_vals` (.objective) for € columns,
    // and the storage discharge/charge accumulation there (results.py:
    // 3634-3635) uses `w_vals_energy` too. Weighting throughput by
    // `objective` disagreed with that convention — and with every other
    // Results tab's energy path (`shared.tsx`'s `weightedSum` 'generators'
    // calls) — whenever `objective != generators` (time-aggregated /
    // sampled-weeks runs, exactly when weights matter).
    //
    // `snapshotWeightAt` deliberately excludes `periodWeights.years`:
    // throughput is bucketed PER PERIOD below and divided by that period's
    // own capacity, so annualising it here would double-count `years` (the
    // per-period cycle count is already a per-solved-year figure, same
    // reasoning as `Dispatch.tsx`'s `FullLoadHoursSection`).
    //
    // No local weight Map/`wAt` here — that was a fourth, independently-
    // drifting copy of the same (period|timestep)-keyed lookup `shared.tsx`
    // already centralises in `_snapshotWeightRow`.
    const lastRow = ts.data.length - 1
    const rFrom = Math.max(0, Math.min(range.from, lastRow))
    const rTo   = Math.max(0, Math.min(range.to,   lastRow))
    // Bucket throughput by (column, period). For flat networks the period
    // key is `null` and there's only one bucket per column.
    //
    // `ts.periods` only — NOT `?? snap?.periods`. `_ts_payload` (backend)
    // emits a `periods` array for every MultiIndex frame, so the fallback
    // never fires for a genuine multi-period payload. Worse, it was actively
    // wrong on a WINDOWED multi-period payload: `snap.periods` is full-
    // horizon (absolute row i), while `row` here indexes into `ts.data`,
    // which is window-relative. Falling back to it would misalign every
    // row's period the same way the pre-fix `_snapshotWeightRow` did.
    const periods = ts.periods ?? null
    const throughputByColPeriod = new Map<string, Map<number | null, number>>()
    const periodSet = new Set<number | null>()
    for (let row = rFrom; row <= rTo; row++) {
      const raw = periods ? periods[row] : undefined
      const p: number | null = typeof raw === 'number' ? raw
                              : typeof raw === 'string' && /^-?\d+$/.test(raw) ? Number(raw)
                              : null
      const w = snapshotWeightAt(weightCtx, row, ts.index[row], p, 'generators')
      periodSet.add(p)
      for (let col = 0; col < ts.columns.length; col++) {
        const v = ts.data[row][col]
        if (!Number.isFinite(v)) continue
        const key = ts.columns[col]
        let perPeriod = throughputByColPeriod.get(key)
        if (!perPeriod) { perPeriod = new Map(); throughputByColPeriod.set(key, perPeriod) }
        perPeriod.set(p, (perPeriod.get(p) ?? 0) + Math.abs(v) * w)
      }
    }

    const selectedPeriod = filter.selectedPeriod
    const out: UnitRow[] = []
    for (const [name, perPeriod] of throughputByColPeriod) {
      const m = meta.get(name)
      if (!m) continue
      const finalEnergyCap = m.pNom * m.maxHours

      // capForPeriod resolves the cumulative-by-period capacity. Falls back
      // to finalEnergyCap when no vintage record exists (non-extendable
      // asset, or vintage_results not populated).
      const capForPeriod = (p: number | null): number => {
        if (p == null || !vintageResults) return finalEnergyCap
        const v = vintageCapAtPeriod(vintageResults, 'StorageUnit', name, p)
        if (v == null || !Number.isFinite(v) || v <= 0) return finalEnergyCap
        return v * m.maxHours
      }

      if (selectedPeriod != null && typeof selectedPeriod === 'number') {
        // Period filter active — single-period values.
        const tp = perPeriod.get(selectedPeriod) ?? 0
        const ec = capForPeriod(selectedPeriod)
        const pNomP = ec > 0 ? ec / m.maxHours : m.pNom
        out.push({
          name,
          carrier: m.carrier,
          pNom: pNomP,
          energyCap: ec,
          throughput: tp,
          cycles: ec > 0 ? tp / (2 * ec) : 0,
        })
        continue
      }

      // Aggregated view — average per-period cycles (matches the backend
      // _compute_storage_cycling_summary convention so a 3-year horizon
      // doesn't read 3× the per-year count).
      let sumCycles = 0
      let sumTp = 0
      let sumEc = 0
      let nActive = 0
      for (const p of periodSet) {
        const tp = perPeriod.get(p) ?? 0
        const ec = capForPeriod(p)
        if (ec <= 0) continue
        sumCycles += tp / (2 * ec)
        sumTp += tp
        sumEc += ec
        nActive += 1
      }
      if (nActive === 0) {
        out.push({ name, carrier: m.carrier, pNom: m.pNom, energyCap: finalEnergyCap, throughput: 0, cycles: 0 })
        continue
      }
      out.push({
        name,
        carrier: m.carrier,
        pNom: (sumEc / nActive) / (m.maxHours || 1),
        energyCap: sumEc / nActive,
        throughput: sumTp / nActive,
        cycles: sumCycles / nActive,
      })
    }
    out.sort((a, b) => b.cycles - a.cycles)
    return out
  }, [storPowerTS, storageUnits, weightCtx, range, vintageResults, filter.selectedPeriod])

  // Aggregate per-carrier cycle counts: weighted average of unit cycles
  // by energy capacity, so a large unit doesn't get the same weight as a
  // tiny one.
  const carrierStats = useMemo(() => {
    const groups = new Map<string, { tp: number; ec: number }>()
    for (const u of units) {
      const g = groups.get(u.carrier) ?? { tp: 0, ec: 0 }
      g.tp += u.throughput
      g.ec += u.energyCap
      groups.set(u.carrier, g)
    }
    return Array.from(groups.entries())
      .map(([carrier, g]) => ({
        carrier,
        cycles: g.ec > 0 ? g.tp / (2 * g.ec) : 0,
        throughput: g.tp,
        energyCap: g.ec,
      }))
      .sort((a, b) => b.cycles - a.cycles)
  }, [units])

  // Say which empty case this is (UX overhaul D3 row 34): a network with no
  // storage units has nothing to cycle; one with units but no dispatch has
  // not been solved yet.
  if (unitsLoaded && storageUnits.length === 0) {
    return (
      <div className="p-6">
        <ResultState state="not_applicable" reason="This network has no storage units." />
      </div>
    )
  }
  // A failed read is not "not run yet" (rulings ai, aa): the error toast says why.
  if (isError && !storPowerTS) {
    return (
      <div className="p-6" data-testid="storage-error">
        <ResultState state={failedReadState(readError)} reason="The storage dispatch could not be read. Try again in a moment." />
      </div>
    )
  }
  if (!storPowerTS || units.length === 0) {
    if (!unitsLoaded) return null
    return (
      <div className="p-6 flex flex-col gap-4">
        <ResultState state="not_run"
          reason="Cycles come from the solved storage dispatch. Run a solve to count them." />
        {/* Reserve products on the backup storage (DC 06): their products and
            "not solved" lines are known before a solve. While the dispatch
            still loads this view is replaced, so a scroll request waits. */}
        <ReserveCommitments settled={dispatchFetched || !winValid} />
      </div>
    )
  }

  const periodLabel = filter.selectedPeriod != null ? `period ${filter.selectedPeriod}` : 'horizon'

  return (
    // [&>*]:shrink-0: the cards keep their height and the column scrolls (DC 06
    // adds a tall reserve card; a shrinking card would clip its content).
    <div data-testid="results-view-storage" className="flex flex-col h-full overflow-auto p-4 gap-4 results-scroll-clear [&>*]:shrink-0"
      data-result-tab="storage" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
      {/* Truncated-window banner — see FIX 1 secondary in the
          results-tabs-window final review: a narrow-but-wide window can
          still hit the server's MAX_RESPONSE_VALUES cap. */}
      <WindowCapBanner payloads={[storPowerTS as TSPayload | null]} />
      <header>
        <h3 className="text-h3 font-semibold text-text">
          Storage cycling
          <span className="ml-2 text-[10px] font-normal text-muted">{periodLabel}</span>
        </h3>
        <p className="text-[11px] text-muted mt-1">
          Equivalent full cycles per storage unit. Cycle = Σ |p| × Δt ÷ (2 × optimised capacity × duration)
          — counts charge AND discharge throughput so a battery doing one full discharge + one
          full recharge reads as exactly 1 cycle.
        </p>
      </header>

      {/* Carrier-level cycle counts as a bar chart */}
      <ChartFrame title="Equivalent full cycles by carrier" hint="capacity-weighted"
        figure={carrierStats.some(c => c.cycles > 0)
          ? `${Math.max(...carrierStats.map(c => c.cycles)).toFixed(1)} cycles highest` : undefined}>
        {!carrierStats.some(c => c.cycles > 0) ? (
          <ChartZero>No storage completed a cycle in this window.</ChartZero>
        ) : (
          <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
            <BarChart
              data={carrierStats.map(c => ({ ...c, label: storageCarrierLabel(c.carrier) }))}
              margin={{ top: 18, right: 12, left: 0, bottom: 4 }}
            >
              <CartesianGrid {...CHART_GRID} />
              <XAxis dataKey="label" {...CHART_AXIS} />
              <YAxis {...CHART_AXIS} label={yAxisLabel('Cycles')} />
              <Tooltip {...CHART_TOOLTIP}
                formatter={(v: number) => [`${v.toFixed(2)} cycles`, 'cycles']} />
              <Bar dataKey="cycles" fill={carrierColour('storage')} maxBarSize={72} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartFrame>

      <PerUnitCyclingSection units={units} />

      {/* Reserve products on the backup storage (DC 06); nothing without them. */}
      <ReserveCommitments />

    </div>
  )
}

function PerUnitCyclingSection({ units }: { units: UnitRow[] }) {
  type K = 'name' | 'carrier' | 'pNom' | 'energyCap' | 'throughput' | 'cycles'
  const ft = useFilterableTable<UnitRow, K>({
    rows: units,
    initialSortKey: 'cycles',
    initialSortDir: 'desc',
    getSearchText: r => [r.name, r.carrier].join(' ').toLowerCase(),
    getValue: (r, k) => (k === 'name' || k === 'carrier') ? r[k] : r[k] as number,
  })
  return (
    <section className="rounded-card border border-border bg-bg overflow-hidden">
      <header className="px-4 py-2.5 border-b border-border bg-bg-2 flex items-center gap-2 flex-wrap">
        <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">Per-unit detail</span>
        <span className="text-[10px] text-muted">click headers to sort</span>
        <span className="flex-1" />
        <TableSearchBox value={ft.search} onChange={ft.setSearch} placeholder="Filter…" />
      </header>
      <div className="p-3">
        <table className="w-full text-[11.5px]">
          <thead>
            <tr className="border-b border-border text-muted">
              <SortHeader columnKey="name"       label="Unit"               sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('name')} />
              <SortHeader columnKey="carrier"    label="Carrier"            sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('carrier')}    align="right" />
              <SortHeader columnKey="pNom"       label="Power (MW)"         sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('pNom')}       align="right" />
              <SortHeader columnKey="energyCap"  label="Energy (MWh)"       sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('energyCap')}  align="right" />
              <SortHeader columnKey="throughput" label="Throughput (MWh)"   sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('throughput')} align="right" />
              <SortHeader columnKey="cycles"     label="Cycles"             sortKey={ft.sortKey} sortDir={ft.sortDir} onClick={ft.onSortClick('cycles')}     align="right" />
            </tr>
          </thead>
          <tbody>
            {ft.rows.map(u => (
              <tr key={u.name} className="border-b border-border/40">
                <td className="py-1 text-text font-mono">{u.name}</td>
                <td className="py-1 text-right text-muted">{storageCarrierLabel(u.carrier)}</td>
                <td className="py-1 text-right font-mono text-text">{u.pNom.toFixed(1)}</td>
                <td className="py-1 text-right font-mono text-text">{u.energyCap.toFixed(1)}</td>
                <td className="py-1 text-right font-mono text-muted">{u.throughput.toFixed(0)}</td>
                <td className="py-1 text-right font-mono text-text">
                  {u.energyCap > 0 ? u.cycles.toFixed(2) : <span className="font-sans text-muted">not built</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
