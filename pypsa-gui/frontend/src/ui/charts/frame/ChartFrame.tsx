// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import { chartWords } from '../../../texts/parts/charts'
import { Button } from '../../Button'
import { StatusWord } from '../../StatusWord'
import type { Axis, ChartFrameProps } from '../../contracts'
import { FramePlot } from './FramePlot'
import { isValue } from './chartScale'

export function axisLabel({ label, unit }: Axis) {
  return unit ? `${label} (${unit})` : label
}

export function xLabel(type: ChartFrameProps['x']['type'], value: number) {
  if (type !== 'time') return String(value)
  const time = new Date(value)
  return Number.isFinite(time.getTime()) ? time.toISOString() : String(value)
}

/** Gives all chart drawings one figure, header, state and data disclosure. */
export function ChartFrame(props: ChartFrameProps) {
  const { title, summary, period, x, y, y2, series, loading, empty, error, onRetry,
    outOfDate, onOpenTable, children, controls } = props
  const [open, setOpen] = useState(false)
  const id = useId()
  const tableId = `${id}-table`
  const staleId = `${id}-stale`
  const titleId = `${id}-title`
  const summaryId = `${id}-summary`
  const hasPoints = series.some(s => s.points.some(p => isValue(p.x)))
  const hasData = series.some(s => s.points.some(p => isValue(p.x) && isValue(p.y)))
  const openHere = !onOpenTable && open
  const xHeading = x.type === 'time' ? axisLabel({ ...x, unit: x.unit ?? chartWords.utc }) : axisLabel(x)

  return (
    <figure className="grid min-w-0 gap-3 rounded-ui-card border border-line bg-bg p-ui-card text-ui text-text"
      aria-labelledby={outOfDate ? `${titleId} ${staleId}` : titleId} aria-describedby={summaryId}>
      <figcaption className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={titleId} className="text-ui-h3 font-semibold wrap-anywhere">{title}</h3>
          <p className="text-ui-small text-ink-600">{[axisLabel(y), y2 && axisLabel(y2), period].filter(Boolean).join(' · ')}</p>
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
      {hasData && (children ?? <FramePlot {...props} />)}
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
              <td className="p-2 text-right">{xLabel(x.type, p.x)}</td>
              <td className="p-2 text-right">{isValue(p.y) ? String(p.y) : chartWords.notCalculated}</td>
            </tr>
          )))}</tbody>
        </table>}
      </div>
    </figure>
  )
}
