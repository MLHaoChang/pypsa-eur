// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Scatter, XAxis, YAxis } from 'recharts'
import { carrierColour, CHART_HEIGHT, seriesDash } from '../../../components/charts/chartTheme'
import { timeWords as words } from '../../../texts/parts/seriesOverTime'
import { joinFigure } from '../../../utils/format'
import { safeMinMax } from '../../../utils/numeric'
import type { SeriesOverTimeProps } from '../../contracts'
import { axisTicks } from '../frame/axisTicks'
import { chartNumber } from '../frame/chartScale'
import { calendarTicks, chartClock } from '../frame/frameAxes'
import type { TimeTrace } from './timeViews'

export type TimePlotSeries = { input: SeriesOverTimeProps['series'][number]; trace: TimeTrace }
const LIMIT_DASH = '4 4'
const AXIS_TICK = { fill: 'var(--color-axis)', className: 'text-ui-small tabular-nums' }

export function TimePlot({ curves, marks = [], view, form, xLabel, unit, timeZone, formatTick }: {
  curves: readonly TimePlotSeries[]
  marks?: SeriesOverTimeProps['marks']
  view: SeriesOverTimeProps['view']
  form?: SeriesOverTimeProps['form']
  xLabel: string
  unit: string
  timeZone: string
  formatTick: (x: number) => string
}) {
  const { min: left } = safeMinMax(curves.map(curve => curve.trace.bounds[0]))
  const { max: right } = safeMinMax(curves.map(curve => curve.trace.bounds[1]))
  const { min: low, max: high } = safeMinMax([
    ...curves.flatMap(({ trace }) => trace.points.flatMap(point => point.band ?? (point.y === null ? [] : [point.y]))),
    ...marks.map(mark => mark.value),
  ])
  const ticks = axisTicks(low, high, 5)
  const dateTicks = view === 'year' || view === 'week' ? calendarTicks(left, right, chartClock(timeZone, [left, right])) : undefined
  const leftNumber = ticks[0] ?? low
  const rightNumber = ticks[ticks.length - 1] ?? high
  const domainY = leftNumber === rightNumber ? [leftNumber - 1, rightNumber + 1] : [leftNumber, rightNumber]
  const type = form === 'steps' || view === 'sorted' ? 'stepAfter' : 'linear'
  const styled = curves.map(({ input, trace }, index) => {
    const dash = index === 4 ? `${seriesDash(1)} ${seriesDash(2)}` : seriesDash(index)
    const colour = carrierColour(input.carrier, index)
    const means = trace.points
    const extremes = means.flatMap(({ x, band, y, gap }, i) => {
      if (gap && band) {
        return band[0] === band[1] ? [{ x, y: band[1] }] : [{ x, y: band[0] }, { x, y: band[1] }]
      }
      return y !== null && means[i - 1]?.y == null && means[i + 1]?.y == null ? [{ x, y }] : []
    })
    return { input, trace, colour, dash, extremes }
  })

  return <div className="grid min-w-0 gap-1">
    <div aria-hidden style={{ height: CHART_HEIGHT.md }}>
      <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: CHART_HEIGHT.lg, height: CHART_HEIGHT.md }}>
        <ComposedChart>
          <CartesianGrid stroke="var(--color-line)" vertical={false} />
          <XAxis dataKey="x" type="number" domain={[left, right]} allowDataOverflow ticks={dateTicks} tickFormatter={formatTick}
            tick={AXIS_TICK} axisLine={{ stroke: 'var(--color-control)' }} tickLine={false} />
          <YAxis dataKey="y" type="number" domain={domainY} allowDataOverflow ticks={ticks} tickFormatter={chartNumber}
            tick={AXIS_TICK} axisLine={false} tickLine={false} />
          {marks.filter(mark => Number.isFinite(mark.value)).map((mark, index) =>
            <ReferenceLine key={index} y={mark.value} stroke="var(--color-text)" strokeDasharray={LIMIT_DASH} />)}
          {view === 'year' && styled.map(({ input, trace, colour }) => (
            <Area key={input.id} data={trace.points.map(point => ({ ...point, band: point.gap ? undefined : point.band }))}
              dataKey="band" type={type} fill={colour} fillOpacity={0.22} stroke="none"
              connectNulls={false} isAnimationActive={false} />
          ))}
          {styled.map(({ input, trace, colour, dash }) => <Line key={input.id} name={input.label}
            data={trace.points} dataKey="y" type={type} stroke={colour} strokeDasharray={dash} strokeWidth={2}
            dot={false} connectNulls={false} isAnimationActive={false} />)}
          {styled.map(({ input, extremes, colour }) => extremes.length > 0 &&
            <Scatter key={input.id} data={extremes} fill={colour} isAnimationActive={false} />)}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
    <p className="text-center text-ui-small text-axis">{xLabel}</p>
    <ul aria-label={words.legend} className="ui-focus flex flex-wrap gap-x-4 gap-y-1 text-ui-small" tabIndex={0}>
      {styled.map(({ input, colour, dash }) => <li className="flex items-center gap-2" key={input.id}>
        <svg aria-hidden viewBox="0 0 24 8" className="h-2 w-6">
          <path d="M0 4H24" fill="none" stroke={colour} strokeDasharray={dash} strokeWidth="2" />
        </svg>
        {input.label}
      </li>)}
      {marks.filter(mark => Number.isFinite(mark.value)).map((mark, index) => (
        <li key={index} className="flex items-center gap-2">
          <svg aria-hidden viewBox="0 0 24 8" className="h-2 w-6">
            <path d="M0 4H24" stroke="var(--color-text)" strokeDasharray={LIMIT_DASH} strokeWidth="2" />
          </svg>{mark.label}
          <span className="tabular-nums">{joinFigure({ value: chartNumber(mark.value), unit })}</span>
        </li>
      ))}
    </ul>
  </div>
}
