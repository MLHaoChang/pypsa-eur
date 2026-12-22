// Results → Load shape (site commercial UX A2): how the site's load and grid
// exchange are shaped in time — weekday × hour import and export heatmaps, a
// one-week profile with flagged intervals, monthly site energy and annual site
// energy per period. Computed server-side from the solved dispatch
// (services/results/load_shape.py). A group the network does not model, or the
// run cannot establish, is named and left out, never drawn as zero (ADR-0001).
import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  ResponsiveContainer, ComposedChart, AreaChart, Area, Bar, Line, XAxis, YAxis, CartesianGrid,
  Tooltip, ReferenceLine, Legend,
} from 'recharts'
import ResultState from '../../components/ResultState'
import { loadShapeApi, type HeatmapState, type LoadShapePayload } from '../../api/loadShape'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { useResultsFilter } from './filterContext'
import { useResultsViewRequest } from './useResultsViewRequest'
import WindowSlider, { useWindowRange } from './WindowSlider'
import {
  CHART_AXIS, timeAxis, thinRows, ThinNote, CHART_GRID, CHART_TOOLTIP, shortStamp, yAxisLabel,
  ChartFrame, CHART_HEIGHT, chartFigure, CHART_LEGEND, carrierColour, seriesDash,
} from './shared'
import {
  DAILY_COLOR, GROUP_COLOR, GROUP_LABEL, MONTH_STACK, WEEKDAYS, annualStack, cellTitle, fmtMw, fmtMwh, heatBackground, heatColor, ZERO_MAP_FILL, NO_SNAPSHOT_HATCH,
  heatMax, missingGroups, monthRows, periodLabel, socRows, weekRows,
} from './loadShape'
import { failedReadState } from '../../components/ResultState'

function Heatmap({ title, testId, heat, colour }: { title: string; testId: string; heat: HeatmapState; colour: string }) {
  if (heat.status !== 'ok') {
    return (
      <div data-testid={testId} className="space-y-1">
        <h4 className="text-[11px] font-semibold">{title}</h4>
        <ResultState state={heat.status === 'not_modelled' ? 'not_modelled' : 'unavailable'} reason={heat.reason} />
      </div>
    )
  }
  const max = heatMax(heat)
  return (
    <div data-testid={testId} className="space-y-1">
      <h4 className="text-[11px] font-semibold">{title}</h4>
      <div className="grid gap-px text-[9px]" style={{ gridTemplateColumns: '28px repeat(24, minmax(0, 1fr))' }}>
        <span />
        {Array.from({ length: 24 }, (_, h) => (
          <span key={h} className="text-center text-muted">{h % 3 === 0 ? h : ''}</span>
        ))}
        {WEEKDAYS.map((d, di) => (
          <div key={d} className="contents">
            <span className="text-muted pr-1 text-right leading-4">{d}</span>
            {heat.mean_mw[di].map((v, h) => (
              <span key={h} className="h-4 border border-border/40" data-cell={`${di}-${h}`}
                    data-value={v ?? ''} title={cellTitle(di, h, v, heat.snapshots[di][h])}
                    style={{ background: heatBackground(v, max, colour) }} />
            ))}
          </div>
        ))}
      </div>
      {/* The key: both ends of the scale and the hatch, in text (as the hour-by-day maps). */}
      {max <= 0 && (
        <p className="text-[10.5px] text-muted" data-testid={`${testId}-zero`}>
          {title} is 0 MW in every hour of this window.
        </p>
      )}
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-muted" data-heat-key="">
        {max <= 0 ? (
          <span className="flex items-center gap-1.5" data-testid={`${testId}-zero-key`}>
            <span aria-hidden className="h-2 w-4 rounded-sm border border-border" style={{ background: ZERO_MAP_FILL }} />
            <span className="font-mono tabular-nums">{fmtMw(0)}</span>
            <span>mean MW per weekday and hour</span>
          </span>
        ) : (
          <span className="flex items-center gap-1.5">
            <span className="font-mono tabular-nums">{fmtMw(0)}</span>
            <span aria-hidden className="h-2 w-24 rounded-sm border border-border"
              style={{ background: `linear-gradient(to right, ${heatColor(0, max, colour)}, ${heatColor(max, max, colour)})` }} />
            <span className="font-mono tabular-nums">{fmtMw(max)}</span>
            <span>mean MW per weekday and hour · stronger colour is higher</span>
          </span>
        )}
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="h-2 w-4 rounded-sm border border-border" style={{ background: NO_SNAPSHOT_HATCH }} />
          no snapshot
        </span>
      </p>
    </div>
  )
}

function Missing({ status }: { status: LoadShapePayload['series_status'] }) {
  const gone = missingGroups(status)
  if (!gone.length) return null
  return (
    <ul className="text-[11px] text-muted list-disc pl-4" data-testid="ls-missing">
      {gone.map(g => (
        <li key={g.key} data-testid={`ls-missing-${g.key}`}>
          {g.label}: {g.kind === 'not_modelled' ? 'not modelled' : 'not available for this run'}
          {g.reason ? ` — ${g.reason}` : ''}
        </li>
      ))}
    </ul>
  )
}

export default function LoadShapeTab() {
  const currentProject = useUIStore(s => s.currentProject)
  const filter = useResultsFilter()
  const shellPeriod = typeof filter.selectedPeriod === 'number' ? filter.selectedPeriod
    : filter.selectedPeriod != null && filter.selectedPeriod !== 'all' && !Number.isNaN(Number(filter.selectedPeriod))
      ? Number(filter.selectedPeriod) : null
  const [localPeriod, setLocalPeriod] = useState<number | null>(null)
  const period = shellPeriod ?? localPeriod
  const [week, setWeek] = useState(0)
  const [annualPeriod, setAnnualPeriod] = useState<number | null | undefined>(undefined)
  const { drag, range, setDrag, clear, whole } = useWindowRange()
  // AA 33: a chat navigation opens the period, window and week it names. A pinned
  // Horizon period is moved to it, so the shell and the tab show one period.
  useResultsViewRequest('loadshape', request => {
    // No period named: a pin is kept (UX 38) and the tab opens on it; its view
    // then differs from the ACK's first period, so the chat says "opened".
    if (request.period != null && shellPeriod != null && filter.controls) filter.controls.setSelectedPeriod(request.period)
    setLocalPeriod(request.period)
    if (request.window) setDrag(request.window)
    else clear()
    setWeek(request.week)
  })

  // A5.2: the bound view, so a chat navigation can prove the load shape shown.
  const { data: displayed, isFetched, isError, error: readError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'loadshape', period, range?.[0], range?.[1], week),
    queryFn: () => loadShapeApi.displayed({ period, from: range?.[0], to: range?.[1], week }),
    placeholderData: keepPreviousData,
  })
  const data = displayed?.data

  // A failed read is not "not run yet" (rulings ai, aa): the error toast says why.
  if (isError && !data) {
    return (
      <div className="p-6" data-testid="ls-error">
        <ResultState state={failedReadState(readError)} reason="The load shape could not be read. Try again in a moment." />
      </div>
    )
  }
  if (!data) {
    if (!isFetched) return null
    return (
      <div className="p-6">
        <ResultState state="not_run"
          reason="The load shape is read from the solved dispatch. Run a solve to see it." />
      </div>
    )
  }
  if (data.status !== 'ok') {
    return (
      <div className="p-6" data-testid="ls-unavailable"
        data-result-tab="loadshape" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
        <ResultState state="unavailable" reason={data.reason ?? 'The load shape could not be established for this run.'} />
      </div>
    )
  }

  const win = data.window!
  const periods = data.periods.filter((p): p is number => p != null)
  const weekView = data.week
  const wk = weekView?.status === 'ok' ? weekRows(weekView) : null
  const soc = weekView?.status === 'ok' ? socRows(weekView) : null
  const annual = (data.annual ?? [])
  const annualRow = annual.find(r => r.period === (annualPeriod === undefined ? data.period : annualPeriod)) ?? annual[0]

  return (
    <div className="space-y-4 p-3" data-testid="ls-view"
       data-result-tab="loadshape" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        {periods.length > 1 && shellPeriod == null && (
          <label>
            Period{' '}
            <select value={data.period ?? ''} onChange={e => { setLocalPeriod(Number(e.target.value)); setWeek(0); clear() }}>
              {periods.map(p => <option key={p} value={p}>{periodLabel(p)}</option>)}
            </select>
          </label>
        )}
        <span className="text-muted">{periodLabel(data.period)}</span>
      </div>
      <Missing status={data.series_status} />

      <ChartFrame testId="ls-heatmaps" title="Import and export by weekday and hour" bodyClassName="p-3 space-y-2">
        <WindowSlider testId="ls-window" snapshots={win.snapshots} from={win.from} to={win.to}
                      start={win.start} end={win.end} drag={drag} setDrag={setDrag} whole={whole} />
        <div className="grid gap-4 md:grid-cols-2">
          {/* The export token is written out: Tailwind only emits a theme variable it finds as a literal in the source. */}
          <Heatmap title="Grid import" testId="ls-heat-import" heat={data.heatmaps!.import} colour={carrierColour('grid')} />
          <Heatmap title="Export" testId="ls-heat-export" heat={data.heatmaps!.export} colour="var(--color-carrier-link-out)" />
        </div>
      </ChartFrame>

      <ChartFrame testId="ls-week" title="Profile snapshot"
        figure={wk ? chartFigure(fmtMw(wk.rows.reduce((a, r) => Math.max(a, ...wk.keys.map(k => Math.abs(Number(r[k]) || 0))), 0)), 'peak') : undefined}
        right={weekView?.status === 'ok' && (
            <span className="flex items-center gap-1 text-[11px]">
              <button type="button" aria-label="Previous week" disabled={weekView.selected <= 0}
                      onClick={() => setWeek(weekView.selected - 1)}>‹</button>
              <select aria-label="Week" data-testid="ls-week-select" value={weekView.selected}
                      onChange={e => setWeek(Number(e.target.value))}>
                {weekView.weeks.map((w, i) => <option key={w.key} value={i}>{w.key} · {shortStamp(w.start)}</option>)}
              </select>
              <button type="button" aria-label="Next week" disabled={weekView.selected >= weekView.weeks.length - 1}
                      onClick={() => setWeek(weekView.selected + 1)}>›</button>
            </span>
          )}>
        {weekView?.status === 'ok' && wk ? (
          <>
            <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
              <ComposedChart data={thinRows(wk.rows)} margin={{ top: 18, right: 40, left: 0, bottom: 0 }}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis dataKey="t" {...CHART_AXIS} minTickGap={40} tickFormatter={shortStamp} {...timeAxis(thinRows(wk.rows).length)} />
                <YAxis {...CHART_AXIS} label={yAxisLabel('MW')} />
                <Tooltip {...CHART_TOOLTIP} />
                {/* A line swatch, so the key shows each series' dash as well as its colour. */}
                <Legend {...CHART_LEGEND} iconType={undefined} iconSize={16} />
                <Bar dataKey="flag" name="Flagged interval" legendType="square" fill="var(--color-danger)" fillOpacity={0.12} barSize={6} isAnimationActive={false} />
                {wk.keys.map((k, i) => (
                  <Line key={k} type="monotone" dataKey={k} name={GROUP_LABEL[k]} dot={false} stroke={GROUP_COLOR[k]}
                        legendType="plainline" strokeDasharray={seriesDash(i)} strokeWidth={1.5} isAnimationActive={false} />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
            <ThinNote rows={wk.rows} />
            <p className="text-[11px] text-muted" data-testid="ls-flags">
              {weekView.flag_basis.length
                ? `Flagged: ${weekView.flag_basis.join('; ')} — ${weekView.flagged.length} of ${weekView.index.length} intervals this week.`
                : 'No flag can be established for this run (no connection capacity and no lost-load record).'}
            </p>
            {soc ? (
              <ResponsiveContainer width="100%" height={CHART_HEIGHT.sm}>
                <AreaChart data={thinRows(soc)} margin={{ top: 18, right: 40, left: 0, bottom: 0 }}>
                  <CartesianGrid {...CHART_GRID} />
                  <XAxis dataKey="t" {...CHART_AXIS} minTickGap={40} tickFormatter={shortStamp} {...timeAxis(thinRows(soc).length)} />
                  <YAxis {...CHART_AXIS} label={yAxisLabel('Battery SoC, MWh')} />
                  <Tooltip {...CHART_TOOLTIP} />
                  <Area type="monotone" dataKey="soc" name={GROUP_LABEL.battery_soc} stroke={carrierColour('storage')} fill={carrierColour('storage')}
                        fillOpacity={0.25} isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            ) : null}
            {soc ? <ThinNote rows={soc} /> : null}
          </>
        ) : (
          <ResultState state="unavailable" reason={weekView?.status === 'unavailable' ? weekView.reason : 'No week to show.'} />
        )}
      </ChartFrame>

      {data.monthly?.status === 'ok' ? (
        <ChartFrame testId="ls-monthly" title="Monthly site energy">
          <>
            <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}>
              <ComposedChart data={monthRows(data.monthly.months)} margin={{ top: 18, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid {...CHART_GRID} />
                <XAxis dataKey="month" {...CHART_AXIS} />
                <YAxis yAxisId="e" {...CHART_AXIS} label={yAxisLabel('MWh per month')} />
                <YAxis yAxisId="d" orientation="right" {...CHART_AXIS} label={yAxisLabel('MWh per day')} />
                <Tooltip {...CHART_TOOLTIP} />
                {/* Each series' own swatch: a square for a bar, a line for the daily line. */}
                <Legend {...CHART_LEGEND} iconType={undefined} iconSize={12} />
                {MONTH_STACK.map(k => (
                  <Bar key={k} yAxisId="e" stackId="m" dataKey={k} name={GROUP_LABEL[k]} fill={GROUP_COLOR[k]} legendType="square"
                       isAnimationActive={false} />
                ))}
                <Line yAxisId="d" type="monotone" dataKey="daily" name="Daily generation" stroke={DAILY_COLOR}
                      legendType="plainline" dot={false} strokeWidth={1.5} isAnimationActive={false} />
                {data.monthly.average_daily_generation_mwh != null && (
                  <ReferenceLine yAxisId="d" y={data.monthly.average_daily_generation_mwh} stroke={DAILY_COLOR}
                                 strokeDasharray="4 3" />
                )}
              </ComposedChart>
            </ResponsiveContainer>
            <p className="text-[11px] text-muted" data-testid="ls-daily-average">
              Average daily generation {fmtMwh(data.monthly.average_daily_generation_mwh)} per day.
            </p>
          </>
        </ChartFrame>
      ) : (
        // One line, not an empty chart frame: on a representative-week run this is always the answer.
        <p className="text-[11px] text-muted" data-testid="ls-monthly">
          <span className="font-semibold">Monthly site energy:</span> not available for this run —{' '}
          {data.monthly?.status === 'unavailable' ? data.monthly.reason : 'not established'}.
        </p>
      )}

      <section className="space-y-2" data-testid="ls-annual">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-h3 font-semibold">Annual site energy</h3>
          {annual.length > 1 && (
            <label className="text-[11px]">
              Year{' '}
              <select aria-label="Year" data-testid="ls-year" value={annualRow?.period ?? ''}
                      onChange={e => setAnnualPeriod(Number(e.target.value))}>
                {annual.map(r => <option key={r.period ?? 'y'} value={r.period ?? ''}>{periodLabel(r.period)}</option>)}
              </select>
            </label>
          )}
        </div>
        {annualRow?.status === 'ok' ? (() => {
          const st = annualStack(annualRow)
          return (
            <div className="space-y-1" data-testid="ls-annual-stack">
              <div className="flex h-6 w-full overflow-hidden rounded border border-border">
                {st.segments.map(s => (
                  <span key={s.key} title={`${s.label}: ${fmtMwh(s.mwh)}`} data-segment={s.key}
                        style={{ width: `${st.total > 0 ? (100 * s.mwh) / st.total : 0}%`, background: s.color }} />
                ))}
              </div>
              <ul className="flex flex-wrap gap-x-4 text-[11px]">
                {st.segments.map(s => (
                  <li key={s.key} data-testid={`ls-annual-${s.key}`} className="flex items-center gap-1">
                    <span aria-hidden className="h-2 w-2 rounded-sm" style={{ background: s.color }} />
                    {s.label}: {fmtMwh(s.mwh)}
                  </li>
                ))}
                <li data-testid="ls-annual-export">Export: {st.export == null ? 'not modelled' : fmtMwh(st.export)}</li>
                <li data-testid="ls-annual-excess">Excess: {st.excess == null ? 'not modelled' : fmtMwh(st.excess)}</li>
                <li data-testid="ls-annual-load">Load served: {fmtMwh(st.load)}</li>
              </ul>
              {st.notModelled.length > 0 && (
                <p className="text-[11px] text-muted">Not modelled here: {st.notModelled.join(', ')}.</p>
              )}
            </div>
          )
        })() : (
          <ResultState state="unavailable" reason={annualRow?.status === 'unavailable' ? annualRow.reason : 'Not available.'} />
        )}
      </section>
    </div>
  )
}
