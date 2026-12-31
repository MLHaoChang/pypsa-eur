// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { carrierColour, CHART_HEIGHT, seriesDash } from '../../../components/charts/chartTheme'
import { safeMinMax } from '../../../utils/numeric'
import type { Axis, ChartFrameProps, ChartSeries } from '../../contracts'
import { axisTicks } from './axisTicks'
import { isValue, percentage } from './chartScale'
import { axisLabel, xLabel } from './ChartFrame'

function plotAxis(axis: Axis, values: number[]) {
  const { min, max } = safeMinMax(values)
  const ticks = axisTicks(axis.min ?? min, axis.max ?? max, 5)
  const low = axis.min ?? ticks[0] ?? min
  const high = axis.max ?? ticks[ticks.length - 1] ?? max
  const usableTicks = ticks.filter(tick => tick >= low && tick <= high)
  return {
    ticks: [...new Set([low, ...usableTicks, high])],
    at: (value: number) => percentage(value, low, high),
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

export function FramePlot({ x, y, series, marks = [] }: ChartFrameProps) {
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
  const yAt = (value: number) => 100 - yy.at(value)
  const colour = (s: ChartSeries, i: number) => s.carrier ? carrierColour(s.carrier, i)
    : s.role === 'key' ? 'var(--color-chosen)' : carrierColour(undefined, i)

  return (
    <div className="grid gap-2">
      <div className="flex gap-2 text-ui-small tabular-nums text-axis">
        <div className="relative min-w-ui-source shrink-0 text-right">
          {yy.ticks.map(tick => <span key={tick} className="absolute right-0 -translate-y-1/2"
            style={{ top: `${yAt(tick)}%` }}>{tick}</span>)}
        </div>
        <svg className="min-w-0 flex-1 overflow-hidden" style={{ height: CHART_HEIGHT.md }}
          viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {yy.ticks.map(tick => <path key={tick} d={`M0,${yAt(tick)}H100`} stroke="var(--color-line)"
            vectorEffect="non-scaling-stroke" />)}
          {marks.map((mark, i) => (mark.axis === 'x' ? xx : yy).includes(mark.value) && (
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
      </div>
      <div className="ms-ui-source flex justify-between gap-2 text-ui-small text-axis tabular-nums">
        {xx.ticks.map(tick => <span key={tick}>{xLabel(x.type, tick)}</span>)}
      </div>
      <p className="text-center text-ui-small text-axis">{axisLabel(x)}</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-ui-small">
        {series.map((s, i) => <li className="flex items-center gap-2" key={s.id}>
          <span className="inline-block w-4 border-b-2" aria-hidden style={{ borderColor: colour(s, i) }} />{s.label}
        </li>)}
        {marks.map((mark, i) => <li className="flex items-center gap-2" key={i}>
          <span className="inline-block w-4 border-b-2 border-dashed" aria-hidden />{mark.label}
        </li>)}
      </ul>
    </div>
  )
}
