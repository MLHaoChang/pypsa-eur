import BranchLoading from './BranchLoading'
import { useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid,
  Tooltip as RTooltip, Legend,
} from 'recharts'
import { Download } from 'lucide-react'
import toast from 'react-hot-toast'
import { resultsApi, isPricesWithheld, type AcPfConvergenceRow, type AcPfNotes } from '../../api/simulation'
import { networkApi } from '../../api/network'
import { displayedResultsApi } from '../../api/displayedResults'
import type { Bus } from '../../api/types'
import { type TSPayload, fmtPower, shortStamp, downloadCSV, KPI, ChartActions, Seg,
  CHART_GRID, CHART_AXIS, timeAxis, thinRows, ThinNote, CHART_LEGEND, CHART_TOOLTIP, yAxisLabel,
  useSeasonalViewMode, SeasonalLineCardGrid, seasonalReportTable, thinNoteText, WindowCapBanner,
  WEEKLY_MIN_DAYS, MONTHLY_MIN_DAYS, CHART_HEIGHT, SERIES_TOKENS, SERIES_COLOURS, seriesDash, carrierColour, ChartFrame } from './shared'
import { NOT_RECORDED_KPI, NotRecordedNote } from './NotRecorded'
import { useResultsFilter, resolveRange } from './filterContext'
import { useResultsWindow } from '../../hooks/useResultsWindow'
import { useUIStore } from '../../store/uiStore'
import { readOnlyMessage } from '../../utils/mutationGuard'
import ResultState, { StatePill } from '../../components/ResultState'
import { nk } from '../../utils/queryKeys'
import { acPfConvergenceText } from '../../utils/acPfConvergence'
import { openPanel } from './openPanel'
import LoadPfNote from './LoadPfNote'
import { withheldCell } from './sectionWords'
import { resultsEvidenceApi } from '../../api/resultsEvidence'
import { useHubTemplate } from '../hubDesign/useHubData'
import { fmtPrice } from '../../utils/format'

// Branch loading is the native, source-attested server projection used by
// get_loadflow_summary. Bus/reactive/voltage/loss diagnostics retain their
// separate native queries and do not inherit its data ACK or checking claim.

// CO₂ emissions, the hourly price chart, and the price-drivers table were
// moved to the dedicated Emissions / Prices tabs but their JSX is kept here
// (disabled) pending a follow-up cleanup. Typed `boolean` — not the literal
// `false` — on purpose: a literal-`false` guard makes TS treat the branch as
// dead code and skip control-flow narrowing, which surfaces dozens of
// spurious "possibly null" errors on the result variables inside.
const SHOW_RETIRED_SECTIONS = false as boolean

/** The one Run entry, here: the header's Run through the gate (pre-save, enqueue, log).
 *  It runs the whole solve again; AC power flow follows only when it is switched on.
 *  A network with no lines or transformers has no load flow to switch on: the
 *  "Not applicable" statement below is then the only reason given, and an Energy
 *  Hub points to Grid study. */
function RunAgain({ acPfAvailable, acPfFailed, from, to, enabled }: { acPfAvailable: boolean, acPfFailed: boolean, from: number, to: number, enabled: boolean }) {
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const viewer = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const project = useUIStore(s => s.currentProject)
  const source = useUIStore(s => s.resultSource)
  const isHub = !!useHubTemplate().template
  // Same key as BranchLoading's read, so this shares its request.
  const { data: evidence } = useQuery({
    queryKey: nk(project, 'results', 'loadflow-view', source, from, to),
    queryFn: () => resultsEvidenceApi.loadflow(source, from, to),
    enabled: enabled && !!project,
  })
  const noBranches = evidence?.status === 'unavailable' && evidence.unavailable_kind === 'no_ac_branches'
  const title = noBranches
    ? 'Runs the whole solve again'
    : 'Runs the whole solve again: the optimisation, then AC power flow when it is switched on'
  return (
    <div data-testid="loadflow-run-again" className="flex flex-1 flex-wrap items-center gap-2 px-3 text-[11px]">
      <button type="button" data-testid="loadflow-run-again-btn" onClick={requestRunSolve}
        disabled={viewer}
        title={viewer ? readOnlyMessage('viewer') ?? title : title}
        className="rounded-[6px] border border-border-2 bg-bg px-2 py-1 text-[11px] font-semibold text-text hover:border-border-3 disabled:opacity-50 disabled:cursor-not-allowed">
        Run again
      </button>
      <span className="text-muted">Runs the whole solve again{acPfAvailable || noBranches ? '' : '; AC power flow follows when switched on'}.</span>
      {noBranches && isHub && (
        <button type="button" data-testid="loadflow-open-grid-study" className="text-link underline underline-offset-2"
          onClick={() => openPanel('scenarios', 'campusStudy')}>
          Grid checks are in Grid study ›
        </button>
      )}
      {!acPfAvailable && !acPfFailed && !noBranches && (
        <>
          <StatePill state="not_modelled" />
          <span className="text-muted">AC power flow was not part of this run.</span>
          <button type="button" data-testid="loadflow-switch-on-acpf" className="text-link underline underline-offset-2"
            onClick={() => openPanel('scenarios', 'simparams')}>
            Switch it on under What the Run computes › Load flow ›
          </button>
        </>
      )}
    </div>
  )
}

export default function LoadFlow() {
  // Refs for SVG export — one per chart section.
  const voltageChartRef = useRef<HTMLDivElement | null>(null)
  // resultSource is in the queryKey so every result query re-fetches when the
  // user flips the AC PF toggle (P2). Backend honours the param via ?source=.
  const { resultSource, setResultSource } = useUIStore()
  const currentProject = useUIStore(s => s.currentProject)
  // Positional bounds for the active Horizon filter, resolved against the
  // SNAPSHOT INDEX (not a results payload) — same hook Dispatch uses so the
  // per-snapshot queries below can be windowed before any payload exists.
  const { win, winValid, fetchRange } = useResultsWindow(currentProject)
  const { data: acPfStatus } = useQuery({ queryKey: nk(currentProject, 'results', 'ac_pf', 'status'), queryFn: resultsApi.getAcPfStatus })
  const acPfText = acPfConvergenceText(acPfStatus)
  const acPfAvailable = !!acPfStatus?.available
  // Same key as RunAgain's and BranchLoading's read, so this shares their request.
  const { data: branchEvidence } = useQuery({
    queryKey: nk(currentProject, 'results', 'loadflow-view', resultSource, win.from, win.to),
    queryFn: () => resultsEvidenceApi.loadflow(resultSource, win.from, win.to),
    enabled: winValid && !!currentProject,
  })
  const networkHasNoBranches = branchEvidence?.status === 'unavailable' && branchEvidence.unavailable_kind === 'no_ac_branches'

  const { data: linesTS } = useQuery({
    queryKey: nk(currentProject, 'results', 'lines', resultSource, win.from, win.to),
    queryFn: () => resultsApi.getLineResults(resultSource, fetchRange),
    enabled: winValid,
  })
  // Transformer flows — same shape as lines (per-snapshot p0 on bus0 side).
  // Drives the new Transformers loading table + chart below.
  const { data: trafosTS } = useQuery({
    queryKey: nk(currentProject, 'results', 'transformers', resultSource, win.from, win.to),
    queryFn: () => resultsApi.getTransformerResults(resultSource, fetchRange),
    enabled: winValid,
  })
  // Marginal prices are LP duals — they only exist on the LOPF/SCLOPF solve.
  // PyPSA's `n.pf()` doesn't compute duals, so `?source=ac_pf` would return
  // zeros. Pin to 'lopf' regardless of the active view toggle so the price
  // chart and table stay meaningful even when the user is inspecting AC PF
  // results elsewhere on the page.
  const { data: priceRaw } = useQuery({
    queryKey: nk(currentProject, 'results', 'prices', 'lopf', win.from, win.to),
    queryFn: () => resultsApi.getPrices('lopf', fetchRange),
    enabled: winValid,
  })
  // assistant-assurance 17: a MIP's withheld prices are no prices here; this tab
  // shows none (they live in the Prices tab, which says why).
  const priceTS = isPricesWithheld(priceRaw) ? null : priceRaw
  // CO₂ emissions per-carrier + per-generator, plus shadow price of any
  // primary-energy CO₂ cap. Backend reads dispatched energy × carrier
  // intensity / efficiency. Same source as LOPF dispatch (LP stage).
  // The Emissions tab's bound view, under its query key: one fetch, one toast and
  // one binding for both tabs (A5.2 S3b). A failed read leaves `emissions`
  // undefined, so the CO₂ section stays hidden rather than reading as no cap.
  const { data: displayedEmissions } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'emissions'),
    queryFn: displayedResultsApi.emissions,
  })
  const emissions = displayedEmissions?.data
  // Per-carrier KPIs (CF / curtailment / market value / revenue). Wraps
  // PyPSA's n.statistics helpers.
  const { data: carrierKpis } = useQuery({ queryKey: nk(currentProject, 'results', 'carrier_kpis'), queryFn: resultsApi.getCarrierKpis })
  // Line congestion shadow prices — LP duals on the s_nom capacity constraints.
  // Surfaces which corridors bind and the marginal value of additional capacity.
  const { data: lineDuals } = useQuery({ queryKey: nk(currentProject, 'results', 'line_duals'), queryFn: resultsApi.getLineDuals })
  // Unit-commitment results — only populated when committable=True on at
  // least one generator (MILP path). Returns the binary status grid for the
  // heatmap + per-generator UC stats (starts, shuts, on-hours, UC costs).
  const { data: ucResults } = useQuery({
    queryKey: nk(currentProject, 'results', 'unit_commitment', win.from, win.to),
    queryFn: () => resultsApi.getUnitCommitment(fetchRange),
    enabled: winValid,
  })
  // Transmission losses — single source of truth for both the primary
  // panel and the LP-vs-AC-PF comparison block. Previously we issued three
  // queries: one keyed by `resultSource` + two `__compare/{lopf,ac_pf}`.
  // When `acPfAvailable && resultSource === 'lopf'`, the resultSource
  // query and the `__compare/lopf` query were redundant identical work
  // dedupe-keyed differently — wasted round-trip per LoadFlow mount.
  // Use the two source-specific queries (gated on `acPfAvailable`) as the
  // primary, and derive `lossesData` from whichever matches the current
  // resultSource. Falls back to the resultSource-keyed query only when
  // AC PF isn't available (single LOPF call, no duplicate).
  const { data: lossesLopf } = useQuery({
    queryKey: nk(currentProject, 'results', 'losses', 'lopf'),
    queryFn: () => resultsApi.getLosses('lopf'),
  })
  const { data: lossesAcPf } = useQuery({
    queryKey: nk(currentProject, 'results', 'losses', 'ac_pf'),
    queryFn: () => resultsApi.getLosses('ac_pf'),
    enabled: acPfAvailable,
  })
  const lossesData = resultSource === 'ac_pf' ? lossesAcPf : lossesLopf

  // Result states (UX overhaul S2): a figure the run did not model, or that
  // cannot apply to this network, says so instead of reading as 0 or "—".
  const openSolverSettings = () => useUIStore.getState().setSlidePanel('simparams')
  const lossesNotModelled = lossesData != null && !lossesData.enabled
  // AC-PF-only result series. Only fetched when Stage 2 is available — keeps
  // the network round-trip empty for plain-LOPF runs where these endpoints
  // would return 204. Each returns a TSPayload (snapshot × asset) or null.
  const { data: voltagesTS } = useQuery({
    queryKey: nk(currentProject, 'results', 'voltages', 'ac_pf', win.from, win.to),
    queryFn: () => resultsApi.getVoltages('ac_pf', fetchRange),
    enabled: acPfAvailable && winValid,
  })
  const { data: lineReactiveTS } = useQuery({
    queryKey: nk(currentProject, 'results', 'line_reactive', 'ac_pf', win.from, win.to),
    queryFn: () => resultsApi.getLineReactive('ac_pf', fetchRange),
    enabled: acPfAvailable && winValid,
  })
  const { data: trafoReactiveTS } = useQuery({
    queryKey: nk(currentProject, 'results', 'transformer_reactive', 'ac_pf', win.from, win.to),
    queryFn: () => resultsApi.getTransformerReactive('ac_pf', fetchRange),
    enabled: acPfAvailable && winValid,
  })

  // Snapshots payload — used to translate convergence-map keys into clickable
  // entries that update the snapshot picker on the canvas.
  const { data: snap } = useQuery({ queryKey: nk(currentProject, 'snapshots'), queryFn: networkApi.getSnapshots })
  const setResultsSnapshotIdx = useUIStore(s => s.setResultsSnapshotIdx)
  // The prices endpoint returns TWO parallel data grids: the raw LP duals
  // (`data`) and a merit-order view (`data_adjusted`) which adds back the
  // curtailment-cost subsidy that the solver's extra_functionality term
  // injects on renewables. Toggle below picks which series the chart
  // consumes — negative-price hours visible in `data` typically disappear
  // in `data_adjusted` because they were artefacts of that subsidy.
  type PricesPayload = TSPayload & {
    data_adjusted?: number[][]
    negative_hours?: number
  }

  const { data: buses = [] } = useQuery({ queryKey: nk(currentProject, 'buses'), queryFn: networkApi.getBuses })

  const tsLines = linesTS as TSPayload | null
  const tsTrafos = trafosTS as TSPayload | null

  // Period filter — narrows time-series-driven stats (peak / mean / loading)
  // to the selected investment period. Aggregated (selectedPeriod=null) scans
  // every row; per-period limits to a contiguous slice. Iso clamps still
  // apply on top (today's UI only exposes period switching, not the iso
  // bounds, in LoadFlow — but resolveRange would handle both if added later).
  const filter = useResultsFilter()
  const refIndex = tsLines?.index ?? tsTrafos?.index ?? []
  const refPeriods = tsLines?.periods ?? tsTrafos?.periods
  const range = resolveRange(refIndex, filter, refPeriods)

  // Seasonal averaged view applies to all three time-series charts on this
  // tab (voltage, top-loaded lines, top-loaded transformers). One Seg at the
  // top controls all three for visual consistency with Dispatch / Prices.
  const {
    setViewMode: setLoadFlowViewMode, effectiveMode: lfMode,
    weeklyAvailable: lfWeeklyOk, monthlyAvailable: lfMonthlyOk,
  } = useSeasonalViewMode('results:loadflow-viewmode', refIndex, range)

  // Per-asset min/max/avg over a (snapshot × asset) time series.
  // Used by the AC-PF reactive-power tables and voltage tables.
  //
  // Range-aware: iterates only the slice `[range.from, range.to]` of
  // `ts.data` so KPI strips and tables respect the horizon-filter the
  // user picked. Previously this walked the full series unconditionally
  // — the charts (which slice via `range`) showed period-scoped data
  // but the per-asset tables stayed horizon-wide, producing two
  // disagreeing views of the same data in the same panel.
  function computeMinMaxAvg(
    ts: TSPayload | null,
    rng: { from: number; to: number },
  ) {
    if (!ts) return null
    const lastRow = ts.data.length - 1
    const rFrom = Math.max(0, Math.min(rng.from, lastRow))
    const rTo   = Math.max(0, Math.min(rng.to,   lastRow))
    return ts.columns.map((name, ci) => {
      let s = 0, n = 0, min = Infinity, max = -Infinity
      for (let row = rFrom; row <= rTo; row++) {
        const v = ts.data[row][ci]
        if (Number.isFinite(v)) {
          s += v
          n += 1
          if (v < min) min = v
          if (v > max) max = v
        }
      }
      return {
        name,
        hasData: n > 0,
        min: n ? min : 0,
        max: n ? max : 0,
        mean: n ? s / n : 0,
      }
    }).filter(row => row.hasData)
  }

  // AC-PF reactive-power stats per line / transformer.
  const lineReactiveStats = useMemo(
    () => computeMinMaxAvg(lineReactiveTS as TSPayload | null, range),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [lineReactiveTS, range.from, range.to],
  )
  const trafoReactiveStats = useMemo(
    () => computeMinMaxAvg(trafoReactiveTS as TSPayload | null, range),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [trafoReactiveTS, range.from, range.to],
  )
  // Bus voltage stats (p.u.) — only populated after AC PF runs. The LP stage
  // leaves v_mag_pu at its default (1.0) so showing it for source='lopf' would
  // be misleading; the parent query is `enabled: acPfAvailable` so this is
  // automatically gated.
  const assumedBuses = useMemo(() => new Set(acPfStatus?.notes?.single_buses ?? []), [acPfStatus])
  // A bus that the flow holds though its machines can't: its real voltage is on the other side of the shown one.
  const notHeld = useMemo(() => {
    const out = new Map<string, string>()
    for (const r of acPfStatus?.notes?.reactive?.beyond ?? []) {
      const side = r.side === 'max' ? 'lower' : 'higher'
      out.set(r.bus, out.has(r.bus) && out.get(r.bus) !== side ? 'different' : side)
    }
    return out
  }, [acPfStatus])
  const busVoltageStats = useMemo(() => {
    const stats = computeMinMaxAvg(voltagesTS as TSPayload | null, range)
    if (!stats) return null
    const byName = new Map((buses as Bus[]).map(b => [b.name, b]))
    return stats.map(s => ({
      ...s,
      v_nom: byName.get(s.name)?.v_nom ?? 0,
      carrier: byName.get(s.name)?.carrier ?? '',
      // Only links reach it: the flow sets its voltage and calculates nothing.
      assumed: assumedBuses.has(s.name),
      note: notHeld.has(s.name) ? `real voltage ${notHeld.get(s.name)}${notHeld.get(s.name) === 'different' ? '' : ' than shown'}` : '',
    }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voltagesTS, buses, assumedBuses, notHeld, range.from, range.to])

  // Per-snapshot per-bus voltage rows for the chart. Same shape as topChart
  // (Recharts wants {snapshot, busA, busB, ...} rows). Caps at 8 buses to keep
  // the legend readable; widest-deviation buses surface first.
  const voltageChart = useMemo(() => {
    const tsV = voltagesTS as TSPayload | null
    if (!tsV || !busVoltageStats) return null
    // Sort buses by largest deviation from 1.0 (|max-1| + |1-min|) so the most
    // interesting voltages render first.
    const calculated = busVoltageStats.filter(b => !b.assumed)
    const ranked = [...calculated].sort((a, b) => {
      const da = Math.abs(a.max - 1) + Math.abs(1 - a.min)
      const db = Math.abs(b.max - 1) + Math.abs(1 - b.min)
      return db - da
    })
    const VOLTAGE_CHART_CAP = 8
    const cols = ranked.slice(0, VOLTAGE_CHART_CAP).map(b => b.name)
    const colIdx = new Map(tsV.columns.map((c, i) => [c, i]))
    const rFrom = Math.max(0, range.from)
    const rTo = Math.min(tsV.data.length - 1, range.to)
    const rows: Array<Record<string, number | string | null>> = []
    for (let row = rFrom; row <= rTo; row++) {
      const stamp = tsV.index[row]
      const obj: Record<string, number | string | null> = { snapshot: stamp }
      for (const c of cols) {
        const i = colIdx.get(c)
        const v = i != null ? tsV.data[row][i] : null
        // null (not 1.0!) for missing — a non-converged snapshot displaying
        // as exactly 1.0 p.u. would look like a perfectly-flat voltage,
        // masking the actual divergence.
        obj[c] = Number.isFinite(v as number) ? (v as number) : null
      }
      rows.push(obj)
    }
    return { cols, rows, busTotal: calculated.length }
  }, [voltagesTS, busVoltageStats, range.from, range.to])

  // Per-bus stats: mean marginal price (LOPF), voltage angle (PF — populated
  // by n.pf() into n.buses_t.v_ang and v_mag_pu, neither currently exposed by
  // a /results endpoint, so we report only what we have).
  const busStats = useMemo(() => {
    const tsP = priceTS as TSPayload | null
    if (!tsP) return null
    const byName = new Map((buses as Bus[]).map(b => [b.name, b]))
    // Range-aware: respect the horizon-filter the user picked. Without
    // this slice the table + KPI strip showed horizon-wide stats while
    // the chart below showed period-scoped data — two disagreeing views
    // of the same data in the same panel.
    const lastRow = tsP.data.length - 1
    const rFrom = Math.max(0, Math.min(range.from, lastRow))
    const rTo   = Math.max(0, Math.min(range.to,   lastRow))
    return tsP.columns.map((name, ci) => {
      let s = 0, n = 0, peak = -Infinity, trough = Infinity
      for (let row = rFrom; row <= rTo; row++) {
        const v = tsP.data[row][ci]
        if (Number.isFinite(v)) {
          s += v; n += 1
          if (v > peak) peak = v
          if (v < trough) trough = v
        }
      }
      const mean = n ? s / n : 0
      return {
        name,
        carrier: byName.get(name)?.carrier ?? '',
        v_nom:   byName.get(name)?.v_nom ?? 0,
        meanPrice: mean,
        peakPrice: n ? peak : 0,
        troughPrice: n ? trough : 0,
      }
    }).sort((a, b) => b.meanPrice - a.meanPrice)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [priceTS, buses, range.from, range.to])

  // Hourly marginal-price chart: either the snapshot-wise mean across all
  // buses (single trace, easy to read at a glance) or every bus individually
  // (multi-trace, useful when locational price spreads matter). We pre-build
  // both shapes once and let the view toggle between them — cheaper than
  // re-shaping the (snapshot × bus) array each time the user clicks.
  const [priceView, setPriceView] = useState<'avg' | 'per_bus'>('avg')
  // Switches between the raw LP dual prices and the merit-order series
  // (LP dual + curtailment_cost of the marginal renewable per bus×snapshot).
  // Defaults to LP — that's PyPSA's actual output and matches the bus table
  // above. Users with curtailment_cost set on renewables can flip to
  // "Merit order" to see prices without the dispatch-subsidy effect.
  const [priceSource, setPriceSource] = useState<'lp' | 'merit'>('lp')
  // Price-drivers panel: threshold (€/MWh) above which we ask the backend to
  // identify the marginal generator + classify the spike. 2000 is a useful
  // default — well above normal merit-order prices, below typical VOLL.
  const [driverThreshold, setDriverThreshold] = useState<number>(2000)
  const { data: driversRaw } = useQuery({
    queryKey: nk(currentProject, 'results', 'price_drivers', driverThreshold),
    queryFn: () => resultsApi.getPriceDrivers(driverThreshold, 200),
    // Only worth firing when prices exist. Re-runs when threshold changes.
    enabled: !!priceTS,
  })
  const priceDrivers = isPricesWithheld(driversRaw) ? null : driversRaw

  // When there are many buses, the legend turns into clutter and the colour
  // palette wraps. Cap the per-bus chart at the top-N by mean |price| —
  // small networks (< cap) render everything; larger ones get the most
  // informative buses surfaced first.
  const PER_BUS_CHART_CAP = 12

  const priceChart = useMemo(() => {
    const tsP = priceTS as PricesPayload | null
    if (!tsP || tsP.columns.length === 0) return null
    // Pick raw LP duals or merit-order grid based on the toggle. Falls
    // back to `data` when `data_adjusted` is missing (older backend).
    const grid = priceSource === 'merit' && tsP.data_adjusted
      ? tsP.data_adjusted
      : tsP.data
    // Snapshot-wise mean across buses. We skip non-finite cells so a single
    // NaN doesn't poison the row average. Scoped to the active period range.
    const rFrom = Math.max(0, range.from)
    const rTo = Math.min(tsP.data.length - 1, range.to)
    const avgRows: Array<{ snapshot: string; avg: number }> = []
    for (let row = rFrom; row <= rTo; row++) {
      let s = 0, n = 0
      for (const v of grid[row]) {
        if (Number.isFinite(v)) { s += v; n += 1 }
      }
      avgRows.push({ snapshot: tsP.index[row], avg: n ? s / n : 0 })
    }
    // Per-bus rows. busStats is already sorted by mean price desc, so the
    // top-N slice picks out the highest-mean-priced buses first.
    const ordered = (busStats ?? []).map(b => b.name)
    const cols = ordered.slice(0, PER_BUS_CHART_CAP)
    const colIdxByName = new Map(tsP.columns.map((c, i) => [c, i]))
    const perBusRows: Array<Record<string, number | string | null>> = []
    for (let row = rFrom; row <= rTo; row++) {
      const obj: Record<string, number | string | null> = { snapshot: tsP.index[row] }
      for (const c of cols) {
        const i = colIdxByName.get(c)
        const v = i != null ? grid[row][i] : null
        obj[c] = Number.isFinite(v as number) ? (v as number) : null
      }
      perBusRows.push(obj)
    }
    return { avgRows, perBusRows, cols, busTotal: tsP.columns.length,
             negativeHours: tsP.negative_hours ?? 0,
             hasAdjusted: !!tsP.data_adjusted }
  }, [priceTS, busStats, priceSource, range.from, range.to])

  const exportBusStatsCSV = () => {
    if (!busStats) return
    downloadCSV('results_bus_stats.csv',
      ['name', 'carrier', 'v_nom_kV', 'mean_price_EUR_per_MWh', 'peak_price', 'trough_price'],
      busStats.map(b => [b.name, b.carrier, b.v_nom, b.meanPrice.toFixed(3), b.peakPrice.toFixed(3), b.troughPrice.toFixed(3)]),
    )
    toast.success(`Exported ${busStats.length} rows`)
  }


  return (
    <div data-testid="results-view-loadflow" className="flex flex-col gap-5 p-5 overflow-y-auto h-full text-sm [&>*]:shrink-0">
      {acPfStatus?.failed && (
        <section>
          <p className="text-[11px] text-danger">
            {acPfStatus.failed_internally
              ? 'The AC power flow stopped on an internal error, so there are no AC results. '
              : `The AC power flow failed: ${acPfStatus.failed.replace(/\.$/, '')}. There are no AC results. `}
            The optimisation&apos;s results are not affected.{' '}
            {acPfStatus.failed_internally
              ? 'Run it again; if it fails again, the solver log names the cause.'
              : 'Correct the cause and run it again.'}
          </p>
        </section>
      )}

      {/* ── Truncated-window banner (FIX 1 secondary, results-tabs-window
          final review) — a narrow-but-wide window can still hit the
          server's MAX_RESPONSE_VALUES cap even after the primary fix. ── */}
      <WindowCapBanner payloads={[
        tsLines, tsTrafos, priceTS as TSPayload | null,
        ucResults?.status_grid as TSPayload | null | undefined,
        voltagesTS as TSPayload | null, lineReactiveTS as TSPayload | null,
        trafoReactiveTS as TSPayload | null,
      ]} />

      {/* ── KPI strip ─────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-h3 font-semibold text-text">Network</h3>
          <RunAgain acPfAvailable={acPfAvailable} acPfFailed={!!acPfStatus?.failed} from={win.from} to={win.to} enabled={winValid} />
          {/* Result-source toggle. Hidden when Stage 2 hasn't run yet — the
              backend would just return the same LOPF data either way, so
              giving the user a no-op pill would be misleading. Same store
              backs the canvas overlay (CanvasResultsContext). */}
          {acPfAvailable && (
            <div className="flex border border-border rounded overflow-hidden text-[11px]">
              <button
                onClick={() => setResultSource('lopf')}
                className={`px-2.5 py-1 transition-colors ${
                  resultSource === 'lopf' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-text'
                }`}
                title="LOPF (linear DC-OPF) results"
              >LOPF</button>
              <button
                onClick={() => setResultSource('ac_pf')}
                className={`px-2.5 py-1 transition-colors ${
                  resultSource === 'ac_pf' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-text'
                }`}
                title={`AC Power Flow results (${acPfText.short})`}
              >AC PF</button>
            </div>
          )}
        </div>
        {resultSource === 'ac_pf' && acPfStatus?.available && <LoadPfNote status={acPfStatus} />}
        <BranchLoading from={win.from} to={win.to} enabled={winValid} acPfFailed={!!acPfStatus?.failed} />
      </section>

      {/* ── Time-series view mode (weekly / monthly / full timeframe) ─────── */}
      {/* Applies to the voltage, top-loaded lines, and top-loaded transformers
          charts below. Weekly is the default; it greys out (falling back to
          monthly, then timeframe) when the dataset doesn't span enough of
          each season. */}
      <section className="flex items-center gap-2 flex-wrap">
        <span className="text-[11px] font-medium text-text">Time-series view</span>
        <Seg
          value={lfMode}
          onChange={setLoadFlowViewMode}
          options={[
            { value: 'weekly', label: 'Weekly', disabled: !lfWeeklyOk,
              title: lfWeeklyOk
                ? 'Averaged week per season — 4 charts (Mon–Sun, 168 h)'
                : `Greyed out — needs ≥ ${WEEKLY_MIN_DAYS} days of data in all 4 seasons` },
            { value: 'monthly', label: 'Monthly', disabled: !lfMonthlyOk,
              title: lfMonthlyOk
                ? 'Averaged month per season — 4 charts'
                : `Greyed out — needs ≥ ${MONTHLY_MIN_DAYS} days of data in all 4 seasons` },
            { value: 'timeframe', label: 'Full timeframe',
              title: 'The full dataset — single hourly chart per section' },
          ]}
        />
        <span className="text-[10px] text-muted">
          {lfMode === 'weekly'    && 'One averaged week per season (Winter / Spring / Summer / Autumn).'}
          {lfMode === 'monthly'   && 'One averaged month per season (Winter / Spring / Summer / Autumn).'}
          {lfMode === 'timeframe' && 'Hourly charts over the full selected horizon.'}
        </span>
      </section>

      {/* CO₂ emissions section moved to the dedicated "Emissions" tab.
          Disabled via SHOW_RETIRED_SECTIONS (see note at top of file). */}
      {SHOW_RETIRED_SECTIONS && emissions && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">CO₂ emissions</h3>
            {emissions.cap.active && emissions.cap.cap_tCO2 != null && (
              <span className="text-[10px] text-muted">
                Active cap: <span className="font-mono text-text">{emissions.cap.cap_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂</span>
                {' '}
                ({(emissions.cap.name ?? '')})
              </span>
            )}
          </div>
          <div className={`grid gap-2 ${emissions.cap.active ? 'grid-cols-3' : 'grid-cols-1'}`}>
            <KPI label="Total emissions"
                 value={`${emissions.total_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂`} />
            {emissions.cap.active && (
              <>
                <KPI label="Shadow price (marginal abatement)"
                     {...(emissions.cap.shadow_price_eur_per_tCO2 != null
                       ? { value: `${emissions.cap.shadow_price_eur_per_tCO2.toFixed(2)} €/tCO₂` }
                       : NOT_RECORDED_KPI)} />
                <KPI label="Cap slack"
                     value={emissions.cap.slack_tCO2 != null
                       ? `${emissions.cap.slack_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂`
                       : '—'} />
              </>
            )}
          </div>
          <NotRecordedNote show={emissions.cap.active && emissions.cap.shadow_price_eur_per_tCO2 == null} />
          {emissions.total_tCO2 === 0 ? (
            <p className="text-[11px] text-muted mt-2">
              All dispatched carriers have a CO₂ emissions factor of 0. Set per-carrier
              emission intensities (tCO₂/MWh of primary energy) in the Carriers tab to
              activate this report.
            </p>
          ) : emissions.by_carrier.length > 0 && (
            <div className="mt-2 border border-border rounded overflow-auto max-h-64">
              <table className="w-full text-xs border-collapse" style={{ minWidth: 560 }}>
                <thead className="sticky top-0 bg-bg-2 z-10">
                  <tr className="border-b border-border">
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                    <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">tCO₂</th>
                    <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Share</th>
                  </tr>
                </thead>
                <tbody>
                  {emissions.by_carrier.map((row, i) => (
                    <tr key={row.carrier} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[11px]">{row.carrier || '(blank)'}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{row.tCO2.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{row.share_pct.toFixed(1)} %</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {/* Per-generator table (collapsed by default to keep the panel scannable). */}
          {emissions.by_generator.filter(r => r.tCO2 > 0).length > 0 && (
            <details className="mt-2">
              <summary className="text-[10px] text-muted hover:text-accent cursor-pointer select-none">
                Per-generator breakdown ({emissions.by_generator.filter(r => r.tCO2 > 0).length} emitters)
              </summary>
              <div className="mt-1 border border-border rounded overflow-auto max-h-64">
                <table className="w-full text-xs border-collapse" style={{ minWidth: 560 }}>
                  <thead className="sticky top-0 bg-bg-2 z-10">
                    <tr className="border-b border-border">
                      <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Generator</th>
                      <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Energy (MWh)</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">tCO₂</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Intensity (tCO₂/MWhₑ)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {emissions.by_generator.filter(r => r.tCO2 > 0).map((row, i) => (
                      <tr key={row.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                        <td className="px-2 py-1 font-mono text-[11px]">{row.name}</td>
                        <td className="px-2 py-1 text-[11px] text-muted">{row.carrier || '(blank)'}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{row.energy_mwh.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{row.tCO2.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{row.intensity_tCO2_per_MWh_out.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </section>
      )}

      {/* ── Per-carrier KPIs ────────────────────────────────── */}
      {/* Wraps PyPSA's n.statistics helpers grouped by carrier. Storage revenue
          / market value are overlaid to gross discharge (Economics-aligned);
          generator curtailment is renewable-only (Curtailment-tab-aligned). The four headline
          questions every LOPF report needs to answer: how much was each
          carrier dispatching, how much got left on the table, what price did
          they fetch, how much money did they make. */}
      {carrierKpis && carrierKpis.rows.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">Carrier KPIs ({carrierKpis.rows.length})</h3>
            <button
              onClick={() => {
                if (!carrierKpis) return
                downloadCSV('results_carrier_kpis.csv',
                  ['component', 'carrier', 'capacity_MW', 'energy_MWh', 'capacity_factor_pct', 'curtailment_MWh', 'curtailment_pct', 'market_value_EUR_per_MWh', 'revenue_EUR'],
                  carrierKpis.rows.map(r => [
                    r.component, r.carrier,
                    r.capacity_mw.toFixed(2),
                    r.energy_mwh.toFixed(2),
                    r.capacity_factor_pct.toFixed(2),
                    r.curtailment_mwh?.toFixed(2) ?? null,
                    r.curtailment_pct?.toFixed(2) ?? null,
                    // A withheld figure (integer solve) is an empty cell, never 0.
                    r.market_value_eur_per_mwh?.toFixed(3) ?? null,
                    r.revenue_eur?.toFixed(2) ?? null,
                  ]),
                )
                toast.success(`Exported ${carrierKpis.rows.length} rows`)
              }}
              className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
            ><Download size={11} /> CSV</button>
          </div>
          <div className="border border-border rounded overflow-auto max-h-72">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 760 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Component</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Optimal capacity (post-solve) or installed capacity (input).">Capacity (MW)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Energy dispatched (sum p × snapshot_weighting). PyPSA: n.statistics.supply.">Energy (MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="energy / (capacity × hours_in_horizon). PyPSA: n.statistics.capacity_factor.">CF (%)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Available but not dispatched, for renewable carriers. Storage and thermal plant have none.">Curtailment (MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Curt %</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="revenue / energy. For storage this is the discharge capture price (matches Economics), not PyPSA's net market_value.">Market value (€/MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Generators: Σ p × price × weight. Storage: gross discharge revenue (charge cost is booked separately on Economics / Dispatch — matches those tabs).">Revenue (€)</th>
                </tr>
              </thead>
              <tbody>
                {carrierKpis.rows.map((r, i) => (
                  <tr key={`${r.component}-${r.carrier}`} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                    <td className="px-2 py-1 text-[11px] text-muted">{r.component}</td>
                    <td className="px-2 py-1 text-[11px]">{r.carrier || '(blank)'}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{r.capacity_mw.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{r.energy_mwh.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{r.capacity_factor_pct.toFixed(1)}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{r.curtailment_mwh?.toLocaleString(undefined, { maximumFractionDigits: 1 }) ?? '—'}</td>
                    <td className={`px-2 py-1 font-mono text-[11px] text-right ${(r.curtailment_pct ?? 0) > 50 ? 'text-warn' : ''}`}>{r.curtailment_pct?.toFixed(1) ?? '—'}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {r.market_value_eur_per_mwh == null
                        ? <span className="text-muted">{withheldCell(carrierKpis.price_limit)}</span>
                        : r.market_value_eur_per_mwh.toFixed(2)}
                    </td>
                    <td className={`px-2 py-1 font-mono text-[11px] text-right ${r.revenue_eur != null && r.revenue_eur < 0 ? 'text-danger' : ''}`}>
                      {r.revenue_eur == null
                        ? <span className="text-muted">{withheldCell(carrierKpis.price_limit)}</span>
                        : r.revenue_eur.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[10px] text-muted mt-1.5">
            <strong>CF</strong>: dispatched energy / nameplate × hours. <strong>Curtailment</strong>:
            for renewables, the energy <em>could</em> have been generated but wasn't; for storage, includes idle hours
            so the number inflates and is less directly meaningful. <strong>Market value</strong> = revenue / energy.
            <strong>Revenue</strong>: generators = Σ p × price × weight; storage = gross discharge revenue (Economics-aligned).
          </p>
        </section>
      )}

      {/* ── Line congestion shadow prices ────────────────────── */}
      {/* LP duals on the line capacity constraints. Answers the canonical
          grid-planning question: which corridor would benefit most from
          additional capacity? Hidden when no duals were captured (e.g. on
          an old solve produced before assign_all_duals was wired). */}
      {lineDuals && lineDuals.rows.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">Line congestion (LP duals)</h3>
            {lineDuals.total_congestion_rent_eur > 0 && (
              <span className="text-[10px] text-muted">
                Total congestion rent:{' '}
                <span className="font-mono text-text">
                  €{lineDuals.total_congestion_rent_eur.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </span>
              </span>
            )}
          </div>
          {lineDuals.note && (
            <p className="text-[10px] text-warn mb-2">{lineDuals.note}</p>
          )}
          <div className="border border-border rounded overflow-auto max-h-72">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 680 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Line</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Rating (MW)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Snapshots where the line was at +/- capacity (|mu| > 1e-6).">Binding</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Peak shadow price across all snapshots. The most an extra MW of capacity would be worth at any single hour.">Max mu (€/MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Average shadow price across binding snapshots only.">Mean mu when binding</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Σ |mu| × |p0| × weight. The LP-derived welfare value of redispatching out of this congestion.">Congestion rent (€)</th>
                </tr>
              </thead>
              <tbody>
                {lineDuals.rows.map((r, i) => {
                  const pctBinding = lineDuals.n_snapshots > 0
                    ? (100 * r.binding_hours / lineDuals.n_snapshots).toFixed(0)
                    : '0'
                  const vollHours = r.voll_bound_hours ?? 0
                  const vollDominated = vollHours > 0 && vollHours >= r.binding_hours * 0.5
                  return (
                    <tr key={r.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[11px]">{r.name}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{r.s_nom_MW.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right ${r.binding_hours > 0 ? 'text-warn font-semibold' : ''}`}>
                        {r.binding_hours} / {lineDuals.n_snapshots}{' '}
                        <span className="opacity-60">({pctBinding}%)</span>
                        {vollHours > 0 && (
                          <span className="ml-1 text-[9px] text-danger" title={`${vollHours} of those snapshots had |mu| ≥ 10,000 €/MWh — typically VOLL-priced load shedding, not transmission scarcity. The line is at capacity because demand was being shed, not because more wires would help.`}>
                            · VOLL: {vollHours}
                          </span>
                        )}
                      </td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{r.max_mu_eur_per_MWh.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{r.mean_mu_when_binding_eur_per_MWh.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right ${r.congestion_rent_eur > 0 ? 'font-semibold' : ''} ${vollDominated ? 'text-danger' : ''}`}
                          title={vollDominated ? 'Most of this rent is from VOLL-priced shedding hours — not a real transmission expansion signal.' : undefined}>
                        {r.congestion_rent_eur.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="text-[10px] text-muted mt-1.5">
            Shadow prices are the LP duals of the rating constraint — €/MWh marginal
            benefit of one additional MW of line capacity. A line that binds at €1000/MWh in
            46 hours is roughly worth €46k/MW-year more capacity than one that never binds.
          </p>
        </section>
      )}

      {/* ── Unit commitment ───────────────────────────────── */}
      {/* Per-generator UC stats from generators_t.status / start_up / shut_down.
          Hidden when no committable units exist. The heatmap visualises the
          binary on/off matrix — quickly answers "did the LP cycle this peaker
          a lot?" and "are min-up-time / min-down-time being respected?". */}
      {ucResults && ucResults.n_committable > 0 && ucResults.generators.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">Must start and stop (unit commitment) · {ucResults.n_committable}</h3>
            <button
              onClick={() => {
                if (!ucResults) return
                downloadCSV('results_unit_commitment.csv',
                  ['name', 'carrier', 'p_nom_MW', 'n_starts', 'n_shuts', 'hours_on', 'energy_MWh', 'cf_when_on_pct', 'uc_cost_EUR'],
                  ucResults.generators.map(g => [
                    g.name, g.carrier, g.p_nom_MW.toFixed(2),
                    g.n_starts, g.n_shuts, g.hours_on.toFixed(0),
                    g.energy_mwh.toFixed(2),
                    g.capacity_factor_when_on_pct.toFixed(2),
                    g.total_uc_cost_eur.toFixed(2),
                  ]),
                )
                toast.success(`Exported ${ucResults.generators.length} rows`)
              }}
              className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
            ><Download size={11} /> CSV</button>
          </div>
          {ucResults.note && (
            <p className="text-[10px] text-warn mb-2">{ucResults.note}</p>
          )}
          <div className="border border-border rounded overflow-auto max-h-64">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 720 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Generator</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Capacity (MW)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Starts</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Shuts</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Hours on</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="Energy dispatched / (capacity × hours on). The operational CF when the unit was committed.">CF when on</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="start-up cost × starts + shut-down cost × shut-downs">UC cost (€)</th>
                </tr>
              </thead>
              <tbody>
                {ucResults.generators.map((g, i) => (
                  <tr key={g.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                    <td className="px-2 py-1 font-mono text-[11px]">{g.name}</td>
                    <td className="px-2 py-1 text-[11px] text-muted">{g.carrier || '(blank)'}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{g.p_nom_MW.toLocaleString(undefined, { maximumFractionDigits: 1 })}</td>
                    <td className={`px-2 py-1 font-mono text-[11px] text-right ${g.n_starts > 10 ? 'text-warn font-semibold' : ''}`}>{g.n_starts}</td>
                    <td className={`px-2 py-1 font-mono text-[11px] text-right ${g.n_shuts > 10 ? 'text-warn font-semibold' : ''}`}>{g.n_shuts}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{g.hours_on.toFixed(0)}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{g.capacity_factor_when_on_pct.toFixed(1)} %</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{g.total_uc_cost_eur.toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {/* Status heatmap. Each row = one committable generator; each
              cell = one snapshot. Green = on, grey = off. Caps at 24 cells/row
              for visibility on the dashboard; full grid is in the CSV. */}
          {ucResults.status_grid && ucResults.status_grid.columns.length > 0 && (() => {
            const grid = ucResults.status_grid
            // Range-aware: slice the grid's index / data by the active
            // horizon filter so a per-period view shows that period's
            // commit pattern instead of the whole solve. The stride is
            // computed against the SLICED length so the displayed
            // density matches whatever window the user is looking at.
            const lastRow = grid.index.length - 1
            const rFrom = Math.max(0, Math.min(range.from, lastRow))
            const rTo   = Math.max(0, Math.min(range.to,   lastRow))
            const sliceLen = Math.max(0, rTo - rFrom + 1)
            const TARGET_COLS = 168  // ~ 1 week at hourly
            const stride = Math.max(1, Math.floor(sliceLen / TARGET_COLS))
            // Absolute indices into `grid.data` / `grid.index`, sampled
            // by stride within the range slice.
            const sampledIndices = Array.from(
              { length: Math.ceil(sliceLen / stride) },
              (_, i) => rFrom + i * stride,
            )
            return (
              <div className="mt-3">
                <p className="text-[10px] text-muted mb-1">
                  On/off timeline ({sliceLen} snapshot{sliceLen !== 1 ? 's' : ''} in view
                  {stride > 1 ? `, showing every ${stride}-th` : ''})
                </p>
                <div className="border border-border rounded overflow-auto">
                  <table className="text-[10px] font-mono" style={{ borderSpacing: 0 }}>
                    <tbody>
                      {grid.columns.map((gen, gi) => (
                        <tr key={gen}>
                          <td className="px-2 py-0.5 sticky left-0 bg-bg border-r border-border text-[10px] whitespace-nowrap" title={gen}>
                            {gen.length > 18 ? gen.slice(0, 16) + '…' : gen}
                          </td>
                          {sampledIndices.map(ti => {
                            const v = grid.data[ti]?.[gi] ?? 0
                            const bg = v > 0.5 ? 'var(--color-success)' : 'var(--color-border)'
                            return (
                              <td key={ti} title={`${grid.index[ti]}: ${v > 0.5 ? 'on' : 'off'}`}
                                  style={{ background: bg, width: 3, height: 12, padding: 0 }} />
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="text-[10px] text-muted mt-1">
                  Green = on, grey = off. Many short on-off cycles suggest tight min-up/min-down
                  time constraints or marginal economics — review the start-up cost and
                  minimum up time on those generators.
                </p>
              </div>
            )
          })()}
        </section>
      )}

      {/* ── Transmission losses summary ──────────────────────── */}
      {/* Always rendered when a solved network is available; shows zeros +
          hint when transmission_losses was off on the last run. The
          per-branch table only appears when there's data to show. */}
      {/* No branches, nothing to lose energy on: the Not applicable statement
          above already says so, and "turn on in Solver settings" would be a
          dead end. */}
      {!networkHasNoBranches && (
      <section>
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-h3 font-semibold text-text">Transmission losses</h3>
        </div>
        {lossesNotModelled ? (
          <ResultState state="not_modelled" reason="Transmission losses were not modelled in this run."
            action={{ label: 'Turn on in Solver settings', onClick: openSolverSettings }} />
        ) : (
          <div className="grid grid-cols-3 gap-2">
            <KPI label="Total energy lost"
              value={lossesData?.total_mwh != null ? `${lossesData.total_mwh.toLocaleString(undefined, { maximumFractionDigits: 2 })} MWh` : '—'} />
            <KPI label="Peak loss"
              value={lossesData?.peak_mw != null ? `${lossesData.peak_mw.toLocaleString(undefined, { maximumFractionDigits: 2 })} MW` : '—'} />
            <KPI label="% of demand"
              value={lossesData?.loss_pct_of_demand != null ? `${lossesData.loss_pct_of_demand.toFixed(3)} %` : '—'} />
          </div>
        )}
        {resultSource === 'ac_pf' && <LossHoursNote hours={lossesAcPf?.hours} />}
        {lossesData && lossesData.by_branch.length > 0 && (lossesData.total_mwh ?? 0) > 0 && (
          <div className="mt-2 border border-border rounded overflow-auto max-h-48">
            <table className="w-full text-xs border-collapse">
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Component</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Name</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Loss (MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Peak (MW)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Share</th>
                </tr>
              </thead>
              <tbody>
                {lossesData.by_branch.map(r => (
                  <tr key={`${r.component}-${r.name}`} className="border-b border-border last:border-b-0 hover:bg-panel">
                    <td className="px-2 py-1 text-muted">{r.component}</td>
                    <td className="px-2 py-1">{r.name}</td>
                    <td className="px-2 py-1 text-right font-mono">{r.loss_mwh.toLocaleString(undefined, { maximumFractionDigits: 3 })}</td>
                    <td className="px-2 py-1 text-right font-mono">{r.peak_mw.toLocaleString(undefined, { maximumFractionDigits: 3 })}</td>
                    <td className="px-2 py-1 text-right font-mono">{r.share_pct.toFixed(1)} %</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      )}

      {/* ── LP-modelled vs Real (AC PF) losses comparison ────── */}
      {/* Only when Stage 2 is available — without it there's no comparison
          to make. Shows side-by-side totals so the user sees at a glance
          how good the LP's loss approximation was vs the physical reality
          PyPSA's Newton-Raphson computed. */}
      {acPfAvailable && lossesLopf && lossesAcPf && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">Loss comparison — LP model vs AC PF</h3>
          <div className="grid grid-cols-2 gap-2">
            <div className="border border-border rounded p-2">
              <p className="text-[10px] text-muted uppercase tracking-wider mb-1">LOPF (LP approximation)</p>
              {lossesLopf.enabled && lossesLopf.total_mwh != null ? (
                <>
                  <p className="text-base font-mono text-text">{lossesLopf.total_mwh.toLocaleString(undefined, { maximumFractionDigits: 3 })} MWh</p>
                  <p className="text-[10px] text-muted">{(lossesLopf.loss_pct_of_demand ?? 0).toFixed(3)} % of demand · peak {(lossesLopf.peak_mw ?? 0).toFixed(3)} MW</p>
                </>
              ) : (
                <p className="text-[11px] text-muted italic">transmission_losses was off; LP modelled no losses.</p>
              )}
            </div>
            <div className="border border-border rounded p-2">
              <p className="text-[10px] text-muted uppercase tracking-wider mb-1">AC PF (real losses)</p>
              {lossesAcPf.total_mwh != null ? (
                <>
                  <p className="text-base font-mono text-text">{lossesAcPf.total_mwh.toLocaleString(undefined, { maximumFractionDigits: 3 })} MWh</p>
                  <p className="text-[10px] text-muted">{(lossesAcPf.loss_pct_of_demand ?? 0).toFixed(3)} % of demand · peak {(lossesAcPf.peak_mw ?? 0).toFixed(3)} MW</p>
                </>
              ) : <p className="text-base font-mono text-text">—</p>}
            </div>
          </div>
          {resultSource !== 'ac_pf' && <LossHoursNote hours={lossesAcPf.hours} />}
          {lossesLopf.enabled && lossesLopf.total_mwh != null && lossesAcPf.total_mwh != null && lossesAcPf.total_mwh > 0
            && (lossesAcPf.hours == null || lossesAcPf.hours.solved === lossesAcPf.hours.total) && (
            <p className="text-[10px] text-muted mt-1.5">
              Approximation error:{' '}
              <span className="font-mono">
                {((lossesLopf.total_mwh - lossesAcPf.total_mwh) / lossesAcPf.total_mwh * 100).toFixed(1)} %
              </span>{' '}
              ({lossesLopf.total_mwh > lossesAcPf.total_mwh ? 'over' : 'under'}-estimated by the LP)
            </p>
          )}
        </section>
      )}

      {/* ── AC Power Flow status section ──────────────────────── */}
      {/* Surface convergence + slack info from the dedicated /ac_pf/status
          endpoint. Hidden when Stage 2 hasn't run since the last solve. */}
      {acPfStatus?.available && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">AC Power Flow status</h3>
          <div className="grid grid-cols-4 gap-2">
            <KPI label="Snapshots converged" value={acPfText.kpi} />
            <KPI label="Slack bus" value={acPfStatus.slack_bus_used ?? '—'} />
            <KPI label="VOLL slacks stripped"
              value={`${(acPfStatus.stripped_voll_slacks ?? []).length}`} />
            <SeededByKPI seededBy={acPfStatus.seeded_by ?? []} />
          </div>
          {acPfText.note && (
            <p className="text-[11px] text-muted mt-2">{acPfText.note}</p>
          )}
          <FlowNotes notes={acPfStatus.notes} lossesModelled={lossesLopf?.enabled === true} />
          {/* List of non-converged snapshots — clickable to jump the canvas's
              snapshot picker there so the user can inspect the LP fallback. */}
          {(() => {
            // Prefer the period-aware `converged_list` (multi-period safe). The
            // legacy `converged_per_snapshot` dict can't disambiguate same-iso
            // entries from different periods — indexOf would always pick
            // period 0's row. The list carries `period` so we can match both.
            // Only a reported failure (`ok === false`) is listed; unknown
            // (`ok: null`, AA-12) is neither failed nor converged.
            const list = acPfStatus.converged_list ?? []
            const failedList: AcPfConvergenceRow[] = list.length > 0
              ? list.filter(r => r.ok === false)
              : Object.entries(acPfStatus.converged_per_snapshot ?? {})
                  .filter(([, ok]) => ok === false)
                  .map(([iso]) => ({ snapshot: iso, ok: false }))
            if (failedList.length === 0) {
              if ((acPfStatus.unknown_count ?? 0) > 0) return null
              return <p className="text-[11px] text-muted mt-2">All snapshots converged.</p>
            }
            // Build a lookup keyed by `period|iso` (or just iso for flat) so
            // the jump button finds the exact row in n.snapshots — multi-period
            // can't rely on indexOf alone because the same iso appears once
            // per period.
            const snapshots = snap?.snapshots ?? []
            const periodsArr = snap?.periods
            const keyForSnap = (iso: string, period: number | string | null | undefined) =>
              period == null ? iso : `${period}|${iso}`
            const snapIndexByKey = new Map<string, number>()
            for (let i = 0; i < snapshots.length; i++) {
              const p = periodsArr?.[i]
              snapIndexByKey.set(keyForSnap(snapshots[i], p ?? null), i)
            }
            return (
              <div className="mt-2 border border-border rounded p-2 max-h-32 overflow-auto">
                <p className="text-[10px] text-muted uppercase tracking-wider mb-1">
                  {failedList.length} non-converged snapshot{failedList.length === 1 ? '' : 's'}
                </p>
                <div className="flex flex-wrap gap-1">
                  {failedList.map((r, i) => {
                    const key = keyForSnap(r.snapshot ?? '', r.period ?? null)
                    const idx = snapIndexByKey.get(key) ?? -1
                    // A stored row whose time can't be read has no jump.
                    const stamp = r.snapshot == null ? 'unknown time' : shortStamp(r.snapshot)
                    const label = r.period != null ? `${r.period} · ${stamp}` : stamp
                    return (
                      <button
                        key={`${key}-${i}`}
                        onClick={() => idx >= 0 && setResultsSnapshotIdx(idx)}
                        disabled={idx < 0}
                        className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-danger/40 text-danger hover:bg-danger/10 disabled:opacity-40"
                        title={`Jump to snapshot ${r.snapshot ?? '(unknown time)'}${r.period != null ? ` (period ${r.period})` : ''}`}
                      >
                        {label}
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })()}
        </section>
      )}

      {/* ── Bus voltage (AC PF only) ──────────────────────────── */}
      {/* Only rendered when Stage 2 produced voltage data. LP stage leaves
          v_mag_pu at its default 1.0 for every bus, which would make this
          panel uninformative (and misleading) on a LOPF-only run. */}
      {acPfAvailable && busVoltageStats && busVoltageStats.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">Bus voltage · AC PF ({busVoltageStats.length})</h3>
            <button
              onClick={() => {
                if (!busVoltageStats) return
                downloadCSV('results_bus_voltage.csv',
                  ['name', 'carrier', 'v_nom_kV', 'min_pu', 'max_pu', 'mean_pu', 'note'],
                  busVoltageStats.map(b => [b.name, b.carrier, b.v_nom,
                    ...(b.assumed ? ['', '', ''] : [b.min.toFixed(5), b.max.toFixed(5), b.mean.toFixed(5)]), b.note]),
                )
                toast.success(`Exported ${busVoltageStats.length} rows`)
              }}
              className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
            ><Download size={11} /> CSV</button>
          </div>
          <div className="border border-border rounded overflow-auto max-h-64 mb-2">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 540 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Bus</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Nominal voltage (kV)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Min (p.u.)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Max (p.u.)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Mean (p.u.)</th>
                </tr>
              </thead>
              <tbody>
                {busVoltageStats.map((b, i) => {
                  if (b.assumed) return (
                    <tr key={b.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[11px]">{b.name}</td>
                      <td className="px-2 py-1 text-[11px] text-muted">{b.carrier}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{b.v_nom}</td>
                      <td colSpan={3} className="px-2 py-1 font-mono text-[11px] text-right text-muted">
                        {b.mean === 1 ? '1.0' : Number(b.mean.toFixed(4))} (assumed)
                      </td>
                    </tr>
                  )
                  const outOfBand = b.min < V_LOW || b.max > V_HIGH
                  return (
                    <tr key={b.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[11px]">
                        {b.name}{b.note && <span className="ml-1 font-sans text-[10px] text-danger">({b.note})</span>}
                      </td>
                      <td className="px-2 py-1 text-[11px] text-muted">{b.carrier}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{b.v_nom}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right ${b.min < V_LOW ? 'text-danger font-semibold' : ''}`}>{b.min.toFixed(4)}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right ${b.max > V_HIGH ? 'text-danger font-semibold' : ''}`}>{b.max.toFixed(4)}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right ${outOfBand ? 'text-warn' : ''}`}>{b.mean.toFixed(4)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {voltageChart && voltageChart.cols.length > 0 && (
            <ChartFrame className="mt-3" testId="bus-voltage-chart" title="Bus voltage over time"
              hint={voltageChart.busTotal > voltageChart.cols.length
                ? `top ${voltageChart.cols.length} of ${voltageChart.busTotal} buses by deviation from 1.0 p.u.` : undefined}
              right={
                <ChartActions
                  chartRef={voltageChartRef}
                  onExportCSV={() => {
                    const header = ['snapshot', ...voltageChart.cols]
                    downloadCSV('results_bus_voltage.csv', header,
                      voltageChart.rows.map(r =>
                        [r.snapshot, ...voltageChart.cols.map(c => r[c] ?? '')]))
                    toast.success('Exported')
                  }}
                  filename="results_bus_voltage"
                  report={(() => {
                    const busNote = voltageChart.busTotal > voltageChart.cols.length
                      ? `top ${voltageChart.cols.length} of ${voltageChart.busTotal} buses by deviation from 1.0 p.u.` : undefined
                    if (lfMode !== 'timeframe') {
                      const t = seasonalReportTable(voltageChart.rows, voltageChart.cols, lfMode)
                      return {
                        view: 'load-flow', figure: `bus_voltage_${lfMode}`, unit: 'p.u.',
                        columns: t.columns, rows: t.rows, panels: true,
                        note: [busNote, `averaged ${lfMode === 'weekly' ? 'week' : 'month'} per season`].filter(Boolean).join(' · '),
                      }
                    }
                    return {
                      view: 'load-flow', figure: 'bus_voltage_hourly', unit: 'p.u.',
                      columns: ['snapshot', ...voltageChart.cols],
                      rows: thinRows(voltageChart.rows).map(r => [r.snapshot, ...voltageChart.cols.map(c => r[c] ?? null)]),
                      rowsTotal: voltageChart.rows.length,
                      note: [busNote, thinNoteText(voltageChart.rows)].filter(Boolean).join(' · ') || undefined,
                    }
                  })()} />
              }>
              <div ref={voltageChartRef}>
                {lfMode !== 'timeframe' ? (
                  <SeasonalLineCardGrid
                    mode={lfMode}
                    rows={voltageChart.rows}
                    cols={voltageChart.cols}
                    colors={SERIES_COLOURS}
                    dashed
                    unit="p.u."
                    valueFormatter={(v: number) => `${v.toFixed(4)} p.u.`}
                    height={170}
                  />
                ) : (
                  <>
                  <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
                    <LineChart data={thinRows(voltageChart.rows)} margin={{ top: 18, right: 4, left: 0, bottom: 0 }}>
                      <CartesianGrid {...CHART_GRID} />
                      <XAxis dataKey="snapshot" tickFormatter={shortStamp} {...CHART_AXIS} {...timeAxis(thinRows(voltageChart.rows).length)} />
                      <YAxis {...CHART_AXIS} domain={['auto', 'auto']}
                        label={yAxisLabel('p.u.')} />
                      <RTooltip {...CHART_TOOLTIP} labelFormatter={shortStamp} formatter={(v: number) => `${v.toFixed(4)} p.u.`} />
                      <Legend {...CHART_LEGEND} />
                      {voltageChart.cols.map((c, i) => (
                        <Line key={c} type="monotone" dataKey={c} name={c}
                              stroke={SERIES_COLOURS[i % SERIES_TOKENS]} strokeDasharray={seriesDash(i + Math.floor(i / SERIES_TOKENS))}
                              strokeWidth={1.4} dot={false} />
                      ))}
                    </LineChart>
                  </ResponsiveContainer>
                  <ThinNote rows={voltageChart.rows} />
                  </>
                )}
              </div>
            </ChartFrame>
          )}
        </section>
      )}


      {acPfAvailable && lineReactiveStats && lineReactiveStats.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">Lines · reactive power · AC PF ({lineReactiveStats.length})</h3>
            <button
              onClick={() => {
                if (!lineReactiveStats) return
                downloadCSV('results_line_reactive.csv',
                  ['name', 'min_MVAr', 'max_MVAr', 'mean_MVAr'],
                  lineReactiveStats.map(l => [l.name, l.min.toFixed(3), l.max.toFixed(3), l.mean.toFixed(3)]),
                )
                toast.success(`Exported ${lineReactiveStats.length} rows`)
              }}
              className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
            ><Download size={11} /> CSV</button>
          </div>
          <div className="border border-border rounded overflow-auto max-h-64">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 480 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Line</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Min q0 (MVAr)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Max q0 (MVAr)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Mean q0 (MVAr)</th>
                </tr>
              </thead>
              <tbody>
                {lineReactiveStats.map((l, i) => (
                  <tr key={l.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                    <td className="px-2 py-1 font-mono text-[11px]">{l.name}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{l.min.toFixed(2)}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{l.max.toFixed(2)}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{l.mean.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {acPfAvailable && trafoReactiveStats && trafoReactiveStats.length > 0 && (
            <section>
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-h3 font-semibold text-text">Transformers · reactive power · AC PF ({trafoReactiveStats.length})</h3>
                <button
                  onClick={() => {
                    if (!trafoReactiveStats) return
                    downloadCSV('results_transformer_reactive.csv',
                      ['name', 'min_MVAr', 'max_MVAr', 'mean_MVAr'],
                      trafoReactiveStats.map(t => [t.name, t.min.toFixed(3), t.max.toFixed(3), t.mean.toFixed(3)]),
                    )
                    toast.success(`Exported ${trafoReactiveStats.length} rows`)
                  }}
                  className="flex items-center gap-1 text-[11px] text-muted hover:text-accent"
                ><Download size={11} /> CSV</button>
              </div>
              <div className="border border-border rounded overflow-auto max-h-64">
                <table className="w-full text-xs border-collapse" style={{ minWidth: 480 }}>
                  <thead className="sticky top-0 bg-bg-2 z-10">
                    <tr className="border-b border-border">
                      <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Transformer</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Min q0 (MVAr)</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Max q0 (MVAr)</th>
                      <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Mean q0 (MVAr)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trafoReactiveStats.map((t, i) => (
                      <tr key={t.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                        <td className="px-2 py-1 font-mono text-[11px]">{t.name}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{t.min.toFixed(2)}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{t.max.toFixed(2)}</td>
                        <td className="px-2 py-1 font-mono text-[11px] text-right">{t.mean.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

      {/* Bus marginal prices, per-bus tables, hourly price chart, price duration
          curve, and price drivers all live in the dedicated "Prices" tab now.
          Removing the duplicate sections from LoadFlow keeps this tab focused
          on the physical-network view (flows, voltages, losses). */}

      {/* Marginal price chart + duration curve moved to the dedicated
          "Prices" tab. Disabled via SHOW_RETIRED_SECTIONS (see top of file);
          the `priceChart` useMemo stays in the tree regardless. */}
      {SHOW_RETIRED_SECTIONS && priceChart && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-h3 font-semibold text-text">
              Hourly marginal price
              {priceView === 'per_bus' && priceChart.busTotal > priceChart.cols.length && (
                <span className="ml-2 text-[10px] font-normal text-muted">
                  (top {priceChart.cols.length} of {priceChart.busTotal} buses by mean)
                </span>
              )}
            </h3>
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded border border-border overflow-hidden text-[10px]"
                title="LP dual = raw shadow price of the power-balance constraint (PyPSA n.buses_t.marginal_price). Merit order = LP dual + curtailment cost subsidy added back at hours where a renewable was the marginal dispatch unit. Use Merit order to see the physical merit-order price without the curtailment-cost dispatch incentive.">
                <button onClick={() => setPriceSource('lp')}
                  className={`px-2 py-0.5 transition-colors ${priceSource === 'lp' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-accent'}`}>
                  LP dual
                </button>
                <button onClick={() => setPriceSource('merit')}
                  disabled={!priceChart.hasAdjusted}
                  className={`px-2 py-0.5 border-l border-border transition-colors disabled:opacity-50 ${priceSource === 'merit' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-accent'}`}>
                  Merit order
                </button>
              </div>
              <div className="inline-flex rounded border border-border overflow-hidden text-[10px]">
                <button onClick={() => setPriceView('avg')}
                  className={`px-2 py-0.5 transition-colors ${priceView === 'avg' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-accent'}`}>
                  Average
                </button>
                <button onClick={() => setPriceView('per_bus')}
                  className={`px-2 py-0.5 border-l border-border transition-colors ${priceView === 'per_bus' ? 'bg-accent text-white' : 'bg-bg text-muted hover:text-accent'}`}>
                  Per bus
                </button>
              </div>
            </div>
          </div>
          {/* Hint when negative-price hours exist on the LP-dual series.
              Tells the user the toggle exists; the merit-order series almost
              always lifts those hours back to 0 or positive. */}
          {priceSource === 'lp' && priceChart.negativeHours > 0 && (
            <div className="mb-2 text-[10px] text-muted italic">
              {priceChart.negativeHours} snapshot{priceChart.negativeHours === 1 ? '' : 's'} contain at least one
              negative-price bus. This is the LP shadow price; setting a curtailment cost on renewables
              subsidises their dispatch by that amount, which the LP dual reflects as a negative price when the
              renewable is marginal. Switch to <span className="font-medium">Merit order</span> to see prices
              without that subsidy.
            </div>
          )}
          <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
            <LineChart
              data={thinRows(priceView === 'avg' ? priceChart.avgRows : priceChart.perBusRows)}
              margin={{ top: 18, right: 4, left: 0, bottom: 0 }}
            >
              <CartesianGrid {...CHART_GRID} />
              <XAxis dataKey="snapshot" tickFormatter={shortStamp} {...CHART_AXIS} {...timeAxis(thinRows(priceView === 'avg' ? priceChart.avgRows : priceChart.perBusRows).length)} />
              <YAxis {...CHART_AXIS} label={yAxisLabel('€/MWh')} />
              <RTooltip {...CHART_TOOLTIP} labelFormatter={shortStamp} formatter={(v: number) => fmtPrice(v, 2)} />
              {priceView === 'per_bus' && priceChart.cols.length <= 8 && (
                <Legend {...CHART_LEGEND} />
              )}
              {priceView === 'avg' ? (
                <Line type="monotone" dataKey="avg" name="Average"
                      stroke={carrierColour('electricity')} strokeWidth={1.8} dot={false} />
              ) : (
                priceChart.cols.map((c, i) => (
                  <Line key={c} type="monotone" dataKey={c} name={c}
                        stroke={SERIES_COLOURS[i % SERIES_TOKENS]} strokeDasharray={seriesDash(i + Math.floor(i / SERIES_TOKENS))}
                        strokeWidth={1.2} dot={false} />
                ))
              )}
            </LineChart>
          </ResponsiveContainer>
          <ThinNote rows={priceView === 'avg' ? priceChart.avgRows : priceChart.perBusRows} />
        </section>
      )}

      {/* Price drivers table moved to the "Prices" tab. Disabled via
          SHOW_RETIRED_SECTIONS (see top of file). */}
      {SHOW_RETIRED_SECTIONS && priceTS && (
        <section>
          <div className="flex items-center gap-2 mb-2">
            <h3 className="text-h3 font-semibold text-text">Price drivers</h3>
            <label className="text-[10px] text-muted ml-2">|price| ≥</label>
            <input type="number" step="100" min={0}
              value={driverThreshold}
              onChange={e => setDriverThreshold(Math.max(0, Number(e.target.value) || 0))}
              className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] font-mono w-20" />
            <span className="text-[10px] text-muted">€/MWh</span>
            {priceDrivers && (
              <span className="text-[10px] text-muted ml-auto">
                {priceDrivers.total_above_threshold} cell{priceDrivers.total_above_threshold === 1 ? '' : 's'}
                {priceDrivers.truncated && ` (showing top ${priceDrivers.rows.length})`}
              </span>
            )}
          </div>
          <p className="text-[11px] text-muted mb-2">
            For every (bus, snapshot) above the threshold, the table shows the
            most-likely marginal generator and a tag pointing at the cause:
            <span className="ml-1 px-1 rounded bg-danger/10 text-danger font-mono text-[9px]">load_shedding</span>
            <span className="ml-1 px-1 rounded bg-warn/10 text-warn font-mono text-[9px]">thermal_peaker</span>
            <span className="ml-1 px-1 rounded bg-accent/10 text-accent font-mono text-[9px]">transmission</span>
            <span className="ml-1 px-1 rounded bg-muted/10 text-muted font-mono text-[9px]">unattributed</span>.
          </p>
          {!priceDrivers || priceDrivers.rows.length === 0 ? (
            <div className="border border-border rounded p-3 text-center text-[11px] text-muted">
              No cells above {fmtPrice(driverThreshold, 0)}.
            </div>
          ) : (
            <div className="border border-border rounded overflow-auto max-h-80">
              <table className="w-full text-xs border-collapse" style={{ minWidth: 720 }}>
                <thead className="sticky top-0 bg-bg-2 z-10">
                  <tr className="border-b border-border">
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Snapshot</th>
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Bus</th>
                    <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Price (€/MWh)</th>
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Marginal gen</th>
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                    <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Generator running cost</th>
                    <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Dispatch</th>
                    <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Diagnosis</th>
                  </tr>
                </thead>
                <tbody>
                  {priceDrivers.rows.map((r, i) => (
                    <tr key={i} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[10px]">{shortStamp(r.snapshot)}</td>
                      <td className="px-2 py-1 font-mono text-[11px]">{r.bus}</td>
                      <td className={`px-2 py-1 font-mono text-[11px] text-right font-semibold ${
                        r.price < 0 ? 'text-accent' : r.price > 1000 ? 'text-danger' : 'text-text'
                      }`}>{r.price.toFixed(2)}</td>
                      <td className="px-2 py-1 font-mono text-[10px] truncate" style={{ maxWidth: 180 }}
                        title={r.marginal_gen ?? ''}>
                        {r.marginal_gen ?? '—'}
                      </td>
                      <td className="px-2 py-1 text-[10px] text-muted">{r.carrier || '—'}</td>
                      <td className="px-2 py-1 font-mono text-[10px] text-right">{r.marginal_cost.toFixed(2)}</td>
                      <td className="px-2 py-1 font-mono text-[10px] text-right">{r.dispatch.toFixed(1)}</td>
                      <td className="px-2 py-1">
                        <span className={`px-1.5 py-0.5 rounded text-[9px] font-mono ${
                          r.diagnosis === 'load_shedding' ? 'bg-danger/10 text-danger' :
                          r.diagnosis === 'thermal_peaker' ? 'bg-warn/10 text-warn' :
                          r.diagnosis === 'transmission'   ? 'bg-accent/10 text-accent' :
                                                              'bg-muted/10 text-muted'
                        }`}>{r.diagnosis}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  )
}

type LossHours = NonNullable<Awaited<ReturnType<typeof resultsApi.getLosses>>>['hours']

/** Names the snapshots that the AC loss figures leave out, because the flow found no solution for them. */
function LossHoursNote({ hours }: { hours: LossHours }) {
  if (hours == null || hours.solved === hours.total) return null
  if (hours.solved === 0) {
    return <p className="text-[11px] text-danger mt-1.5">No loss figures: the AC power flow found no solution for any of the {hours.total} snapshots. Check the resistance, reactance and rated voltage of the lines and transformers.</p>
  }
  const left = hours.total - hours.solved
  const shown = hours.left_out.filter(h => h.snapshot != null).slice(0, 5)
    .map(h => h.period != null ? `${h.period} · ${shortStamp(h.snapshot!)}` : shortStamp(h.snapshot!))
  const more = left - shown.length
  return (
    <p className="text-[11px] text-danger mt-1.5">
      The AC figures cover {hours.solved} of {hours.total} snapshots. No solution
      for {shown.join(', ')}{shown.length === 0 ? `${left} snapshots` : more > 0 ? ` and ${more} more` : ''}.
    </p>
  )
}

const mw = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 })
/** As `mw`, with a minus sign: a machine that takes reactive power in gives a negative amount. */
const mvar = (v: number) => `${v < 0 ? '−' : ''}${mw(Math.abs(v))}`
/** The voltage band this page judges by, p.u. */
const V_LOW = 0.95, V_HIGH = 1.05
/** `v` in per unit, to three digits, or to as many as tell it from `other`. */
const pu = (v: number, other: number) => {
  let digits = 3
  while (digits < 6 && v.toFixed(digits) === other.toFixed(digits)) digits++
  return String(Number(v.toFixed(digits)))
}
const snapshotsText = (k: number) => `${k} ${k === 1 ? 'snapshot' : 'snapshots'}`

/** What the AC power flow did that the optimisation did not. */
const LIST_FOLD = 5

/** “A”, “B” and “C”; more than fit end in "and N more". */
const nameList = (names: readonly string[]): string => {
  const shown = names.slice(0, LIST_FOLD).map(quoted)
  if (names.length > LIST_FOLD) return `${shown.join(', ')} and ${names.length - LIST_FOLD} more`
  return shown.length > 1 ? `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}` : shown.join('')
}

const quoted = (name: string) => `“${name}”`

function FlowNotes({ notes, lossesModelled }: { notes?: AcPfNotes | null; lossesModelled: boolean }) {
  const [showAll, setShowAll] = useState(false)
  // Stored notes that lack a list read as a flow from before the notes existed.
  if (notes == null || ![notes.above_rating, notes.balancing, notes.without_generator, notes.single_buses].every(Array.isArray)) return null
  // A generator above its limit is one line, with what it adds to the plan.
  const above = new Set(notes.above_rating.map(g => g.generator))
  const beyond = notes.reactive?.beyond ?? []
  const outside = (v: number) => v < V_LOW || v > V_HIGH
  // The voltages outside the band come first, so that the fold can't hide one.
  const atLimit = [...(notes.reactive?.at_limit ?? [])].sort((a, b) => Number(outside(b.worst_pu)) - Number(outside(a.worst_pu)))
  const unsettled = notes.reactive?.unsettled ?? 0
  const sides = new Set([...beyond, ...atLimit].map(r => r.side))
  const reactiveRemedy = sides.size === 0 ? null
    : (unsettled > 0 ? `In ${snapshotsText(unsettled)} the app found no flow that keeps every machine within its reactive limits, so ${unsettled === 1 ? 'it is' : 'they are'} shown without the limits. ` : '')
      + (beyond.some(r => r.balances) ? 'The bus that balances the grid always holds its voltage, whatever its limits. ' : '')
      + (atLimit.length > 0 ? "If a voltage moves too far: correct the machine's limits if it can do more, or add equipment for reactive power there, "
        : 'If a machine can do more, correct its limits. Otherwise add equipment for reactive power there: ')
      + [...(sides.has('max') ? [`a capacitor where the voltage ${atLimit.length > 0 ? 'falls' : 'is too low'}`] : []),
        ...(sides.has('min') ? [`a reactor where ${sides.has('max') ? 'it' : 'the voltage'} ${atLimit.length > 0 ? 'rises' : 'is too high'}`] : [])].join(', ') + '.'
  const lines = [
    ...notes.above_rating.map(g => {
      const added = notes.balancing.find(b => b.generator === g.generator)?.max_mw ?? 0
      return {
        key: `above ${g.generator}`, tone: 'text-danger',
        text: `${quoted(g.generator)} runs above its limit in ${snapshotsText(g.hours)}: ${mw(g.worst_mw)} MW, limit ${mw(g.limit_mw)} MW. `
          + `It balances the network and also supplies the losses${added > 0 ? `, which add up to ${mw(added)} MW to the optimised plan` : ''}. `
          + (lossesModelled ? 'Give it a higher limit.'
            : 'Switch on transmission losses in the solver settings and solve again, or give it a higher limit.'),
      }
    }),
    ...beyond.map(r => {
      const most = r.side === 'max'
      const one = r.generators.length === 1
      return {
        key: `reactive ${r.bus}`, tone: 'text-danger',
        text: `The voltage at ${quoted(r.bus)} can't be held in ${snapshotsText(r.hours)}: ${nameList(r.generators)} would have to ${r.worst_mvar < 0 ? 'take in' : 'give'} ${mvar(Math.abs(r.worst_mvar))} Mvar${r.hours > 1 ? ' at worst' : ''}, and ${one ? 'its' : 'their'} ${most ? 'maximum' : 'minimum'} is ${mvar(r.limit_mvar)} Mvar, so the real voltage there is ${most ? 'lower' : 'higher'} than shown.`,
      }
    }),
    ...atLimit.map(r => {
      const most = r.side === 'max'
      return {
        key: `at limit ${r.bus} ${r.side}`, tone: outside(r.worst_pu) ? 'text-warn' : 'text-text',
        text: `The voltage at ${quoted(r.bus)} ${most ? 'falls' : 'rises'} to ${pu(r.worst_pu, r.set_pu)} p.u.${r.hours > 1 ? ' at worst' : ''} instead of ${pu(r.set_pu, r.worst_pu)} in ${snapshotsText(r.hours)}: ${nameList(r.generators)} ${r.generators.length === 1 ? 'stands at its' : 'stand at their'} ${most ? 'maximum' : 'minimum'} of ${mvar(r.limit_mvar)} Mvar.${outside(r.worst_pu) ? ` This is outside ${V_LOW} to ${V_HIGH} p.u.` : ''}`,
      }
    }),
    ...(reactiveRemedy ? [{ key: 'reactive remedy', tone: 'text-text', text: reactiveRemedy, always: true }] : []),
    ...(notes.unserved ? [{
      key: 'unserved', tone: 'text-muted',
      text: `The optimisation left load unserved in ${snapshotsText(notes.unserved.hours)}, up to ${mw(notes.unserved.peak_mw)} MW. ${notes.unserved.carried_mw > 0
        ? `The flow still carries up to ${mw(notes.unserved.carried_mw)} MW of it, because links take that power (an electrolyser, for example).`
        : 'The flow carries only the load that was served.'}`,
    }] : []),
    ...(notes.no_balance ? [{
      key: 'no balance', tone: 'text-muted',
      text: `In ${snapshotsText(notes.no_balance)} the optimisation's record is incomplete, so the app can't tell how much load it left unserved. The flow carries the whole load there. Solve the network again.`,
    }] : []),
    ...notes.balancing.filter(g => !above.has(g.generator)).map(g => ({
      key: `balancing ${g.generator}`, tone: 'text-muted',
      text: `${quoted(g.generator)} balances the flow: ${g.max_mw > 0 ? '+' : '−'}${mw(Math.abs(g.max_mw))} MW against the optimisation at most.`,
    })),
    ...notes.without_generator.map(p => ({
      key: `part ${p.bus}`, tone: 'text-muted',
      text: `The ${p.buses} buses around ${quoted(p.bus)} have no generator of their own. The flow balances them at ${quoted(p.bus)}${p.max_mw == null ? '.' : `, with up to ${mw(p.max_mw)} MW that the optimisation did not plan.`}`,
    })),
    ...(notes.reactive?.not_stated.length ? [{
      key: 'reactive limits', tone: 'text-muted',
      text: `No full reactive limits are stated for ${nameList(notes.reactive.not_stated)}. The flow holds the voltage there with as much reactive power as that takes. Enter a minimum and a maximum reactive power to have it checked.`,
    }] : []),
    ...(notes.single_buses.length > 0 ? [{
      key: 'single', tone: 'text-muted',
      text: `Only links reach ${notes.single_buses.slice(0, LIST_FOLD).map(quoted).join(', ')}${notes.single_buses.length > LIST_FOLD ? ` and ${notes.single_buses.length - LIST_FOLD} more` : ''}. The flow assumes the voltage there (1.0 p.u. unless the bus has a set point), it does not calculate it.`,
    }] : []),
  ]
  const shown = showAll ? lines : lines.filter((l, i) => i < LIST_FOLD || 'always' in l)
  return (
    <>
      {shown.map(l => <p key={l.key} className={`text-[11px] mt-2 ${l.tone}`}>{l.text}</p>)}
      {lines.length > shown.length && (
        <button type="button" className="text-[11px] text-accent mt-2 hover:underline" onClick={() => setShowAll(true)}>
          ({lines.length - shown.length} more) Show all
        </button>
      )}
    </>
  )
}

/** Seed tile: a count (names in the tooltip) so the value never outgrows its quarter-width tile. */
function SeededByKPI({ seededBy }: { seededBy: string[] }) {
  const n = seededBy.length
  if (n === 0) return <KPI label="Seeded by" value="Flat start" hint="No active phase-shifting transformer: the flow started flat." />
  return (
    <KPI label="Seeded by" value="Linear estimate" sub={`${n} phase-shifting ${n === 1 ? 'transformer' : 'transformers'}`}
      hint={`A linear power flow gave the starting point, because these transformers shift phase: ${seededBy.join(', ')}`} />
  )
}
