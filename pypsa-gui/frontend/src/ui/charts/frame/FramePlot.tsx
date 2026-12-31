// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { carrierColour, CHART_HEIGHT, seriesDash } from '../../../components/charts/chartTheme'
import { joinFigure } from '../../../utils/format'
import { safeMinMax } from '../../../utils/numeric'
import type { Axis, ChartFrameProps, ChartSeries } from '../../contracts'
import { axisTicks } from './axisTicks'
import { axisLabel, isValue, percentage, xLabel } from './chartScale'

function plotAxis(axis: Axis, values: number[]) {
  const { min, max } = safeMinMax(values)
  const requestedLow = isValue(axis.min) ? axis.min : min
  const requestedHigh = isValue(axis.max) ? axis.max : max
  const ticks = axisTicks(requestedLow, requestedHigh, 5)
  const low = ticks.length && isValue(axis.min) ? axis.min : ticks[0] ?? min
  const high = ticks.length && isValue(axis.max) ? axis.max : ticks[ticks.length - 1] ?? max
  const usableTicks = ticks.filter(tick => tick >= low && tick <= high)
  return {
    ticks: [...new Set([low, ...usableTicks, high])],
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

export function FramePlot({ x, y, y2, series, marks = [] }: ChartFrameProps) {
  const xs: number[] = []
  const ys: number[] = []
  for (const s of series) for (const p of s.points) {
    if (!isValue(p.x)) continue
    xs.push(p.x)
    if (isValue(p.y)) ys.push(p.y)
  }
  for (const mark of marks) if (isValue(mark.value)) (mark.axis === 'x' ? xs : ys).push(mark.value)
  const xx = plotAxis(x, xs)
  const yy = plotAxis(y, ys)
  const secondary = y2 && isValue(y2.min) && isValue(y2.max) && y2.min < y2.max
    ? plotAxis(y2, [y2.min, y2.max]) : undefined
  const visibleMarks = marks.filter(mark => (mark.axis === 'x' ? xx : yy).includes(mark.value))
  const yAt = (value: number) => 100 - yy.at(value)
  const xTicks = x.type === 'year' ? xx.ticks.filter(Number.isInteger) : xx.ticks
  const colour = (s: ChartSeries, i: number) => s.carrier ? carrierColour(s.carrier, i)
    : s.role === 'key' ? 'var(--color-chosen)' : carrierColour(undefined, i)

  return (
    <div className="grid gap-2">
      <div className="flex gap-2 text-ui-small tabular-nums text-axis">
        <div className="relative min-w-ui-unit shrink-0 text-right">
          {yy.ticks.map(tick => <span key={tick} className="absolute right-0 -translate-y-1/2"
            style={{ top: `${yAt(tick)}%` }}>{tick}</span>)}
        </div>
        <svg className="min-w-0 flex-1 overflow-hidden" style={{ height: CHART_HEIGHT.md }}
          viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {yy.ticks.map(tick => <path key={tick} d={`M0,${yAt(tick)}H100`} stroke="var(--color-line)"
            vectorEffect="non-scaling-stroke" />)}
          {visibleMarks.map((mark, i) => (
            <path key={i} d={mark.axis === 'x' ? `M${xx.at(mark.value)},0V100` : `M0,${yAt(mark.value)}H100`}
              stroke="var(--color-text)" strokeDasharray={seriesDash(1)} vectorEffect="non-scaling-stroke" />
          ))}
          {series.map((s, i) => {
            const { path, singles } = trace(s, xx.at, yAt, yAt(0))
            return <g key={s.id} stroke={colour(s, i)}>
              <path data-series-path d={path} fill={s.form === 'area' ? colour(s, i) : 'none'}
                fillOpacity={s.form === 'area' ? 0.2 : undefined} strokeWidth={2}
                strokeDasharray={seriesDash(s.form === 'dashed' ? 1 : i)}
                vectorEffect="non-scaling-stroke" />
              {singles.map(([px, py], j) => <path key={j} d={`M${px},${py}h0`}
                strokeWidth={5} strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}
            </g>
          })}
        </svg>
        {secondary && <div className="relative min-w-ui-unit shrink-0">
          {secondary.ticks.map(tick => <span key={tick} className="absolute left-0 -translate-y-1/2"
            style={{ top: `${100 - secondary.at(tick)}%` }}>{tick}</span>)}
        </div>}
      </div>
      <div className="flex gap-2 text-ui-small text-axis tabular-nums">
        <div aria-hidden className="min-w-ui-unit shrink-0" />
        <div className="relative h-ui-tag-x flex-1">
          {xTicks.map((tick, i) => {
            const full = xLabel(x.type, tick)
            const compact = x.type === 'time' ? full.replace(/T(.{5}).*Z$/, ' $1') : full
            const align = i === 0 ? '' : i === xTicks.length - 1 ? '-translate-x-full' : '-translate-x-1/2'
            const narrow = i > 0 && i < xTicks.length - 1 ? 'hidden md:inline' : ''
            return <span key={tick} title={full} className={`absolute whitespace-nowrap ${align} ${narrow}`}
              style={{ left: `${xx.at(tick)}%` }}>{compact}</span>
          })}
        </div>
        {secondary && <div aria-hidden className="min-w-ui-unit shrink-0" />}
      </div>
      <p className="text-center text-ui-small text-axis">{axisLabel(x)}</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-ui-small">
        {series.map((s, i) => <li className="flex items-center gap-2" key={s.id}>
          <span className="inline-block w-4 border-b-2" aria-hidden style={{ borderColor: colour(s, i) }} />{s.label}
        </li>)}
        {visibleMarks.map((mark, i) => <li className="flex items-center gap-2" key={i}>
          <span className="inline-block w-4 border-b-2 border-dashed" aria-hidden />{mark.label}
          <span className="tabular-nums">{mark.axis === 'x' ? xLabel(x.type, mark.value)
            : joinFigure({ value: String(mark.value), unit: y.unit })}</span>
        </li>)}
      </ul>
    </div>
  )
}
