// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { carrierColour, CHART_HEIGHT, seriesDash } from '../../../components/charts/chartTheme'
import { chartWords } from '../../../texts/parts/charts'
import { joinFigure } from '../../../utils/format'
import { safeMinMax } from '../../../utils/numeric'
import type { Axis, ChartSeries } from '../../contracts'
import { axisTicks } from './axisTicks'
import { chartNumber, isValue, percentage } from './chartScale'
import { calendarTicks, type chartClock, type FrameChartProps } from './frameAxes'

const MARK_DASH = '4 4'

function plotAxis(axis: Axis, values: number[], keepExtent = false) {
  const { min, max } = safeMinMax(values)
  const requestedLow = isValue(axis.min) ? axis.min : min
  const requestedHigh = isValue(axis.max) ? axis.max : max
  const ticks = axisTicks(requestedLow, requestedHigh, 5)
  const low = ticks.length && (keepExtent || isValue(axis.min)) ? requestedLow : ticks[0] ?? min
  const high = ticks.length && (keepExtent || isValue(axis.max)) ? requestedHigh : ticks[ticks.length - 1] ?? max
  const usableTicks = ticks.filter(tick => tick >= low && tick <= high)
  return {
    low, high, ticks: [...new Set([low, ...usableTicks, high])],
    // Keep off-scale points off the plot so its viewport clips the actual curve.
    at: (value: number) => Math.max(-1e6, Math.min(1e6, percentage(value, low, high))),
    includes: (value: number) => value >= low && value <= high,
  }
}

/** Missing points split the curve and its area into separate runs. */
function trace(series: ChartSeries, sx: (x: number) => number, sy: (y: number) => number, base: number) {
  const runs: [number, number][][] = []
  let run: [number, number][] = []
  for (const point of series.points) {
    if (isValue(point.x) && isValue(point.y)) run.push([sx(point.x), sy(point.y)])
    else if (run.length) {
      runs.push(run)
      run = []
    }
  }
  if (run.length) runs.push(run)
  const path = runs.map(points => {
    const [[firstX, firstY], ...rest] = points
    const segments = rest.map(([x, y]) => series.form === 'steps' ? `H${x}V${y}` : `L${x},${y}`).join('')
    const area = series.form === 'area' ? `L${points[points.length - 1][0]},${base}H${firstX}Z` : ''
    return `M${firstX},${firstY}${segments}${area}`
  }).join('')
  return { path, singles: runs.filter(points => points.length === 1).map(points => points[0]) }
}

export function FramePlot({ x, y, y2, series, marks = [], clock, xHeading }: FrameChartProps & {
  clock?: ReturnType<typeof chartClock>
  xHeading: string
}) {
  const xs: number[] = []
  const ys: number[] = []
  for (const s of series) for (const p of s.points) {
    if (!isValue(p.x)) continue
    xs.push(p.x)
    if (isValue(p.y)) ys.push(p.y)
  }
  const primaryFixed = isValue(y.min) && isValue(y.max) && y.min < y.max
  const dataBounds = safeMinMax(ys)
  const inferZero = !isValue(y.min) && y2?.min === 0 && dataBounds.min >= 0
    && (isValue(y.max) ? y.max : dataBounds.max) > 0
  const secondary = y2 && isValue(y2.min) && isValue(y2.max) && y2.min < y2.max && (primaryFixed || inferZero)
    ? plotAxis(y2, [y2.min, y2.max], true) : undefined
  const numericMarks = marks.filter(mark => isValue(mark.value))
  for (const mark of numericMarks) {
    if (mark.axis === 'x' && x.type === 'number') xs.push(mark.value)
    if (mark.axis === 'y' && !secondary) ys.push(mark.value)
  }
  const xx = plotAxis(x, xs, x.type !== 'number')
  const yy = plotAxis(secondary && inferZero ? { ...y, min: 0 } : y, ys, !!secondary)
  const inPlot = (mark: typeof numericMarks[number]) => (mark.axis === 'x' ? xx : yy).includes(mark.value)
  const yAt = (value: number) => 100 - yy.at(value)
  const xTicks = clock ? calendarTicks(xx.low, xx.high, clock) : x.type === 'year' ? xx.ticks.filter(Number.isInteger) : xx.ticks
  const formatX = (value: number) => clock ? clock.format(value) : x.type === 'year' ? String(value) : chartNumber(value)
  const colour = (s: ChartSeries, i: number) => s.carrier ? carrierColour(s.carrier, i)
    : s.role === 'key' ? 'var(--color-chosen)' : carrierColour(undefined, i)
  const dash = (s: ChartSeries, i: number) => seriesDash(s.form === 'dashed' ? i || 1 : i)

  return (
    <div className="grid gap-2">
      <div className="flex gap-2 text-ui-small tabular-nums text-axis">
        <div className="relative min-w-ui-unit shrink-0 text-right">
          {yy.ticks.map(tick => <span key={tick} className="absolute right-0 -translate-y-1/2"
            style={{ top: `${yAt(tick)}%` }}>{chartNumber(tick)}</span>)}
        </div>
        <svg className="min-w-0 flex-1 overflow-hidden" style={{ height: CHART_HEIGHT.md }}
          viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {yy.ticks.map(tick => <path key={tick} d={`M0,${yAt(tick)}H100`} stroke="var(--color-line)"
            vectorEffect="non-scaling-stroke" />)}
          {numericMarks.filter(inPlot).map((mark, i) => (
            <path data-plot-mark key={i} d={mark.axis === 'x' ? `M${xx.at(mark.value)},0V100` : `M0,${yAt(mark.value)}H100`}
              stroke="var(--color-text)" strokeDasharray={MARK_DASH} vectorEffect="non-scaling-stroke" />
          ))}
          {series.map((s, i) => {
            const { path, singles } = trace(s, xx.at, yAt, yAt(0))
            return <g key={s.id} stroke={colour(s, i)}>
              <path data-series-path d={path} fill={s.form === 'area' ? colour(s, i) : 'none'}
                fillOpacity={s.form === 'area' ? 0.2 : undefined} strokeWidth={2}
                strokeDasharray={dash(s, i)}
                vectorEffect="non-scaling-stroke" />
              {singles.map(([px, py], j) => <path data-series-point key={j} d={`M${px},${py}h0`}
                strokeWidth={5} strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}
            </g>
          })}
        </svg>
        {secondary && <div className="relative min-w-ui-unit shrink-0">
          {secondary.ticks.map(tick => <span data-y2-tick key={tick} className="absolute left-0 -translate-y-1/2"
            style={{ top: `${100 - secondary.at(tick)}%` }}>{chartNumber(tick)}</span>)}
        </div>}
      </div>
      <div className="flex gap-2 text-ui-small text-axis tabular-nums">
        <div aria-hidden className="min-w-ui-unit shrink-0" />
        <div className="relative h-ui-tag-x flex-1">
          {xTicks.map((tick, i) => {
            const at = xx.at(tick)
            const align = at === 0 ? '' : at === 100 ? '-translate-x-full' : '-translate-x-1/2'
            const narrow = i > 0 && i < xTicks.length - 1 ? 'hidden md:inline' : ''
            return <span data-x-tick key={tick} className={`absolute whitespace-nowrap ${align} ${narrow}`}
              style={{ left: `${at}%` }}>{formatX(tick)}</span>
          })}
        </div>
        {secondary && <div aria-hidden className="min-w-ui-unit shrink-0" />}
      </div>
      <p className="text-center text-ui-small text-axis">{xHeading}</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-ui-small">
        {series.map((s, i) => <li className="flex items-center gap-2" key={s.id}>
          <svg aria-hidden viewBox="0 0 24 8" className="h-2 w-6">
            <path d="M0 4H24" stroke={colour(s, i)} strokeDasharray={dash(s, i)} strokeWidth="2" />
          </svg>{s.label}
        </li>)}
        {numericMarks.map((mark, i) => <li className="flex items-center gap-2" key={i}>
          <svg aria-hidden viewBox="0 0 24 8" className="h-2 w-6">
            <path d="M0 4H24" stroke="var(--color-text)" strokeDasharray={MARK_DASH} strokeWidth="2" />
          </svg>{mark.label}
          <span className="tabular-nums">{mark.axis === 'x' ? formatX(mark.value)
            : joinFigure({ value: chartNumber(mark.value), unit: y.unit })}</span>
          {!inPlot(mark) && <span className="text-ink-600">{chartWords.outside}</span>}
        </li>)}
      </ul>
    </div>
  )
}
