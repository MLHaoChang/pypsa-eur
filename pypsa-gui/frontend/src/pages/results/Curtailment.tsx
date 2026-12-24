import { useMemo } from 'react'
import { CURTAILMENT_RATE } from './headlineWords'
import { useQuery } from '@tanstack/react-query'
import Kpi from '../../components/Kpi'
import ResultState from '../../components/ResultState'
import {
  ResponsiveContainer, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip,
} from 'recharts'
import { displayedResultsApi } from '../../api/displayedResults'
import { networkApi } from '../../api/network'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import type { Generator } from '../../api/types'
import {
  type TSPayload, type WeightCtx, weightedSum, aggregateTS,
  isRenewableCarrier, shortStamp, useWeightCtx, WindowCapBanner,
  CHART_GRID, CHART_AXIS, timeAxis, thinRows, ThinNote, CHART_TOOLTIP, yAxisLabel, chartFigure, ChartFrame, ChartZero, CHART_HEIGHT,
} from './shared'
import HourDayHeatmap from './HourDayHeatmap'
import { heatScale, hourDayGrid, spansPeriods, PICK_ONE_PERIOD } from './hourDay'
import { resolveRange, useResultsFilter } from './filterContext'
import { useResultsWindow } from '../../hooks/useResultsWindow'
import NotSolved from './NotSolved'
import CurtailmentByCause from './CurtailmentByCause'
import { failedReadState } from '../../components/ResultState'

// ── Curtailment result tab ──────────────────────────────────────────────────
// Standalone view of renewable-curtailment data the LP rejected (cost-
// feasible energy that wasn't dispatched, typically because the bus was
// transmission-bound or storage was full). Pulls the same /results/curtailment
// time series the Dispatch tab uses as an overlay, but here we surface it
// as a dedicated panel with per-carrier breakdown + time-series chart.

const ACCENT = 'var(--color-warn)'    // amber — matches the curtailment toggle in Dispatch

export default function Curtailment() {
  const currentProject = useUIStore(s => s.currentProject)
  const filter = useResultsFilter()
  // Positional bounds for the active Horizon filter, resolved against the
  // SNAPSHOT INDEX (not a results payload) — same hook Dispatch uses so the
  // per-snapshot queries below can be windowed before any payload exists.
  const { win, winValid, fetchRange } = useResultsWindow(currentProject)
  // A5.2: curtailment and its plants' dispatch as one bound view (one solve, one
  // binding), so a chat navigation can prove the figures shown.
  const { data: displayed, isError, error: readError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'curtailment', win.from, win.to),
    queryFn: () => displayedResultsApi.curtailment(fetchRange),
    enabled: winValid,
  })
  const curtailTS = displayed?.data.curtailment
  const gensTS = displayed?.data.generators
  const { data: generators = [], isSuccess: generatorsLoaded } = useQuery({ queryKey: nk(currentProject, 'generators'), queryFn: networkApi.getGenerators })
  // WeightCtx + timeline assembled by the shared hook (fetches /snapshots +
  // /investmentPeriods) — same recipe as the Dispatch tab so the per-period ×
  // snapshot-weight scaling of the curtailment KPI matches.
  const { weightCtx, refIndex, refPeriods } = useWeightCtx(curtailTS as TSPayload | null)
  const { from, to } = resolveRange(refIndex, filter, refPeriods)
  // One object per window, not per render: the memos below key on it, and the
  // app re-renders this tab every few seconds while it polls.
  const range = useMemo(() => ({ from, to }), [from, to])

  // Per-carrier curtailment energy: each renewable generator's curtailment
  // column is summed by carrier so multi-carrier networks (e.g. solar + wind)
  // get separate rows.
  const carrierEnergy = useMemo(() => {
    const ts = curtailTS as TSPayload | null
    if (!ts) return null
    const byCarrier = new Map<string, number>()
    const carrierByName = new Map<string, string>()
    for (const g of generators as Generator[]) carrierByName.set(g.name, (g.carrier ?? '').toLowerCase() || 'unspecified')
    for (const col of ts.columns) {
      if (!carrierByName.has(col)) continue
      const carrier = carrierByName.get(col)!
      const single = new Set([col])
      const e = weightedSum(ts, single, weightCtx, range, 'generators') ?? 0
      byCarrier.set(carrier, (byCarrier.get(carrier) ?? 0) + e)
    }
    return Array.from(byCarrier.entries())
      .filter(([, v]) => Math.abs(v) > 0)
      .sort(([, a], [, b]) => b - a)
  }, [curtailTS, generators, weightCtx, range])

  // Aggregated time series (sum across all renewable columns).
  const renewableNames = useMemo(() => {
    const out = new Set<string>()
    for (const g of generators as Generator[]) {
      if (isRenewableCarrier(g.carrier ?? '')) out.add(g.name)
    }
    return out
  }, [generators])
  const aggSeries = useMemo(() => aggregateTS(
    curtailTS as TSPayload | null, renewableNames, range,
  ), [curtailTS, renewableNames, range])
  // The same curtailed power by calendar day and hour of day: which hours of
  // the day, and which days, the renewables were turned down.
  const curtailMap = useMemo(() => {
    if (!aggSeries) return null
    const grid = hourDayGrid(aggSeries.map(r => r.snapshot), aggSeries.map(r => r.value))
    return { grid, scale: heatScale([grid], true) }
  }, [aggSeries])

  // The chart element is kept while the series is the same: a full year is
  // 8760 x-axis ticks, and Recharts measures every one of them on each render.
  const overTime = useMemo(() => aggSeries && (
    <ResponsiveContainer width="100%" height={CHART_HEIGHT.lg}>
      <AreaChart data={thinRows(aggSeries)} margin={{ top: 18, right: 40, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="curtGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor={ACCENT} stopOpacity={0.4} />
            <stop offset="95%" stopColor={ACCENT} stopOpacity={0.05} />
          </linearGradient>
        </defs>
        <CartesianGrid {...CHART_GRID} />
        <XAxis dataKey="snapshot" tickFormatter={shortStamp} {...CHART_AXIS} {...timeAxis(thinRows(aggSeries).length)} />
        <YAxis {...CHART_AXIS} label={yAxisLabel('Curtailment (MW)')} />
        <Tooltip {...CHART_TOOLTIP}
          labelFormatter={shortStamp}
          formatter={(v: number) => [`${v.toFixed(1)} MW`, 'curtailed']} />
        <Area type="monotone" dataKey="value"
          stroke={ACCENT} fill="url(#curtGrad)" strokeWidth={1.6} dot={false} />
      </AreaChart>
    </ResponsiveContainer>
  ), [aggSeries])

  // Totals: curtailment energy + percent vs (curtailed + delivered) using
  // the renewable generators' supply for the denominator. Comes from the
  // Dispatch tab's same formula so the two views stay reconciled.
  const totals = useMemo(() => {
    const curt = weightedSum(curtailTS as TSPayload | null, renewableNames, weightCtx, range, 'generators') ?? 0
    const delivered = weightedSum(gensTS as TSPayload | null, renewableNames, weightCtx, range, 'generators') ?? 0
    const potential = curt + delivered
    const pct = potential > 0 ? (curt / potential) * 100 : 0
    return { curt, delivered, pct }
  }, [curtailTS, gensTS, renewableNames, weightCtx, range])

  // A failed read is not "not run yet" (rulings ai, aa): the error toast says why.
  if (isError && !curtailTS) {
    return (
      <div className="p-6" data-testid="curtailment-error">
        <ResultState state={failedReadState(readError)} reason="The curtailment could not be read. Try again in a moment." />
      </div>
    )
  }
  if (!curtailTS) {
    return (
      <NotSolved what="Curtailment" />
    )
  }

  const periodLabel = filter.selectedPeriod != null ? `period ${filter.selectedPeriod}` : 'horizon'

  // Result states (UX overhaul S2). With no renewable generator there is
  // nothing that could be curtailed: say so rather than print 0.0 MWh. With
  // renewables and nothing curtailed, the 0 is a computed result and says
  // what makes it zero.
  const noRenewables = generatorsLoaded && renewableNames.size === 0
  const nothingCurtailed = !noRenewables && totals.curt === 0
  const tileState = nothingCurtailed
    ? { state: 'zero' as const, basis: 'all available renewable energy used' }
    : {}

  return (
    <div data-testid="results-view-curtailment" className="flex flex-col h-full overflow-auto p-4 gap-4 results-scroll-clear [&>*]:shrink-0"
      data-result-tab="curtailment" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
      {/* Truncated-window banner — see FIX 1 secondary in the
          results-tabs-window final review: a narrow-but-wide window can
          still hit the server's MAX_RESPONSE_VALUES cap. */}
      <WindowCapBanner payloads={[curtailTS as TSPayload | null, gensTS as TSPayload | null]} />
      <header>
        <h3 className="text-h3 font-semibold text-text">
          Renewable curtailment
          <span className="ml-2 text-[10px] font-normal text-muted">{periodLabel}</span>
        </h3>
        <p className="text-[11px] text-muted mt-1">
          Σ max(availability × optimised capacity − output, 0) — energy the LP rejected over the renewable
          generation envelope.
        </p>
      </header>

      {noRenewables ? (
        <ResultState state="not_applicable" reason="This network has no renewable generators, so nothing can be curtailed." />
      ) : (<>
      {/* KPI strip */}
      <div className="grid grid-cols-3 gap-3">
        <Kpi label="Curtailed energy" value={fmtEnergy(totals.curt)}
             hint="Σ curtailed MW × snapshot_weighting × period_years over renewable generators."
             {...tileState} />
        <Kpi label="Delivered renewable" value={fmtEnergy(totals.delivered)}
             hint="Σ renewable dispatch over the same range, for context." />
        <Kpi label={CURTAILMENT_RATE} value={`${totals.pct.toFixed(2)} %`}
             hint="curtailed ÷ (curtailed + delivered)."
             {...tileState} />
      </div>

      {/* Per-carrier table */}
      <section className="rounded-card border border-border bg-bg overflow-hidden">
        <header className="px-4 py-2.5 border-b border-border bg-bg-2">
          <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">By carrier</span>
        </header>
        <div className="p-3">
          {carrierEnergy && carrierEnergy.length > 0 ? (
            <table className="w-full text-[11.5px]">
              <thead>
                <tr className="border-b border-border text-muted">
                  <th className="text-left  py-1 font-medium">Carrier</th>
                  <th className="text-right py-1 font-medium">Energy</th>
                  <th className="text-right py-1 font-medium">Share</th>
                </tr>
              </thead>
              <tbody>
                {carrierEnergy.map(([c, e]) => (
                  <tr key={c} className="border-b border-border/40">
                    <td className="py-1 text-text font-mono">{c}</td>
                    <td className="py-1 text-right font-mono text-text">{fmtEnergy(e)}</td>
                    <td className="py-1 text-right font-mono text-muted">
                      {totals.curt > 0 ? `${((e / totals.curt) * 100).toFixed(1)} %` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-[11px] text-muted py-2">
              No per-carrier curtailment in the current range — the LP dispatched every available MW.
            </p>
          )}
        </div>
      </section>

      {/* Per-plant split by cause (IPP ticket 05): horizon-wide, not windowed */}
      <CurtailmentByCause />

      {/* Time series — aggregated curtailment over renewables */}
      <ChartFrame testId="curtailment-over-time-frame" title="Curtailment over time" hint={`aggregated MW · ${periodLabel}`}>
        {nothingCurtailed ? (
          <ChartZero>No curtailment in this range: all available renewable energy was used.</ChartZero>
        ) : aggSeries && aggSeries.length > 0 ? (
          <>{overTime}<ThinNote rows={aggSeries} /></>
        ) : (
          <ChartZero>No curtailment time series for the selected range.</ChartZero>
        )}
      </ChartFrame>

      {curtailMap && (
        <HourDayHeatmap
          title="Curtailment by hour and day"
          figure={curtailMap.scale && curtailMap.scale.max > 0
            ? chartFigure(`${curtailMap.scale.max.toFixed(1)} MW`, 'highest hour') : undefined}
          hint="curtailed renewable power in each hour"
          grid={curtailMap.grid} scale={curtailMap.scale}
          colour="var(--color-warn)"
          format={v => `${v.toFixed(1)} MW`}
          csv="curtailment_MW" filename="curtailment_hour_by_day"
          unavailable={spansPeriods(refPeriods, range.from, range.to) ? PICK_ONE_PERIOD : null} />
      )}
      </>)}
    </div>
  )
}

function fmtEnergy(mwh: number): string {
  if (!Number.isFinite(mwh)) return '—'
  const a = Math.abs(mwh)
  if (a >= 1e6) return `${(mwh / 1e6).toFixed(2)} TWh`
  if (a >= 1e3) return `${(mwh / 1e3).toFixed(2)} GWh`
  return `${mwh.toFixed(1)} MWh`
}
