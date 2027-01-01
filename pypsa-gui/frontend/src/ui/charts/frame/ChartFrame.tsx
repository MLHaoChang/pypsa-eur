// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import { chartWords } from '../../../texts/parts/charts'
import { Button } from '../../Button'
import { StatusWord } from '../../StatusWord'
import { FramePlot } from './FramePlot'
import { axisLabel, isValue, tableNumber } from './chartScale'
import { chartClock, type FrameChartProps } from './frameAxes'

/** Gives all chart drawings one figure, header, state and data disclosure. */
export function ChartFrame(props: FrameChartProps) {
  const { title, summary, period, x, y, y2, series, loading, empty, error, onRetry,
    outOfDate, onOpenTable, children, controls, timeZone } = props
  const [open, setOpen] = useState(false)
  const id = useId()
  const tableId = `${id}-table`
  const staleId = `${id}-stale`
  const titleId = `${id}-title`
  const summaryId = `${id}-summary`
  const hasPoints = series.some(s => s.points.some(p => isValue(p.x)))
  const hasData = series.some(s => s.points.some(p => isValue(p.x) && isValue(p.y)))
  const openHere = !onOpenTable && open
  const timeBounds = x.type === 'time' ? series.flatMap(s => {
    const first = s.points.find(p => isValue(p.x))
    const last = s.points[s.points.length - 1]
    return first && last ? [first.x, last.x] : []
  }).sort((a, b) => a - b) : []
  const clock = x.type === 'time' ? chartClock(timeZone, timeBounds) : undefined
  const xHeading = axisLabel(clock ? { ...x, unit: clock.timeZone } : x)
  const formatX = (value: number) => clock ? clock.format(value, true) : x.type === 'year' ? String(value) : tableNumber(value)

  return (
    <figure className="grid min-w-0 gap-3 rounded-ui-card border border-line bg-bg p-ui-card text-ui text-text"
      aria-labelledby={outOfDate ? `${titleId} ${staleId}` : titleId} aria-describedby={summaryId}>
      <figcaption className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={titleId} className="text-ui-h3 font-semibold wrap-anywhere">{title}</h3>
          <div className="flex flex-wrap gap-x-3 text-ui-small text-ink-600">
            <span>{axisLabel(y)}</span>
            {y2 && <span>{axisLabel(y2)}</span>}
            {period && <span>{period}</span>}
          </div>
          <p id={summaryId} className="sr-only">{summary}</p>
        </div>
        {(controls || hasPoints || onOpenTable) && (
          <div className="flex flex-wrap items-center gap-2">
            {controls}
            {(hasPoints || onOpenTable) && <Button
              label={openHere ? chartWords.hideTable : chartWords.showTable}
              expanded={onOpenTable ? undefined : open}
              controls={onOpenTable ? undefined : tableId}
              onClick={onOpenTable ?? (() => setOpen(current => !current))}
            />}
          </div>
        )}
      </figcaption>
      {outOfDate && <p id={staleId} className="flex flex-wrap items-baseline gap-2 text-ui-small">
        <StatusWord kind="outOfDate" word={chartWords.outOfDate} /> <span>{outOfDate}</span>
      </p>}
      {error && <div className="flex flex-wrap items-center gap-2 text-failed" role="alert">
        <span>{error}</span>
        {onRetry && <Button label={chartWords.retry} onClick={onRetry} />}
      </div>}
      {!error && loading && <p role="status">{chartWords.loading}</p>}
      {hasData && (children ?? <FramePlot {...props} clock={clock} xHeading={xHeading} />)}
      {!hasData && !error && !loading && <p>{empty}</p>}
      <div id={tableId} hidden={!openHere || !hasPoints} className="overflow-x-auto">
        {openHere && hasPoints && <table className="w-full text-left text-ui-table tabular-nums" aria-label={title}>
          <thead><tr className="border-b border-control">
            <th scope="col" className="p-2">{chartWords.series}</th>
            <th scope="col" className="p-2 text-right">{xHeading}</th>
            <th scope="col" className="p-2 text-right">{axisLabel(y)}</th>
          </tr></thead>
          <tbody>{series.map(s => s.points.map((p, i) => isValue(p.x) && (
            <tr key={`${s.id}-${i}`} className="border-b border-line">
              <th scope="row" className="p-2 font-normal">{s.label}</th>
              <td className="p-2 text-right">{formatX(p.x)}</td>
              <td className="p-2 text-right">{isValue(p.y) ? tableNumber(p.y) : chartWords.notCalculated}</td>
            </tr>
          )))}</tbody>
        </table>}
      </div>
    </figure>
  )
}
