// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef, useState } from 'react'
import { carrierColour, CHART_HEIGHT, seriesDash } from '../../../components/charts/chartTheme'
import { yearText } from '../../../texts/parts/valueOverYears'
import type { ChartSeries, ValueOverYearsProps, YearPoint } from '../../contracts'
import { axisTicks } from '../frame/axisTicks'
import { curvePath, hasValue, rangeBand, yearLines } from './geometry'
import { yearEditStep, yearScale } from './scale'
import type { useYearEdit } from './useYearEdit'

interface PlotProps {
  label: string
  unit: string
  points: readonly YearPoint[]
  other: readonly ChartSeries[]
  years: readonly [number, number]
  today?: number
  stageYears: readonly number[]
  form?: ValueOverYearsProps['form']
  limits?: ValueOverYearsProps['limits']
  canEdit: (point: YearPoint) => boolean
  edit: ReturnType<typeof useYearEdit>
  heldWords: string
  pointsOnly: string
}

const HEIGHT = CHART_HEIGHT.lg
// Coordinates in the SVG drawing, with room around the plot for tick labels.
const TOP = 20
const BOTTOM = HEIGHT - 30
const LEFT = 64
const RIGHT_INSET = 32
const tickFormat = new Intl.NumberFormat('en', { maximumSignificantDigits: 8 })
const stroke = 'var(--color-chosen)'
const heldDash = seriesDash(1)

export function YearPlot({ label, unit, points, other, years, today, stageYears, form, limits, canEdit, edit,
  heldWords, pointsOnly }: PlotProps) {
  const ref = useRef<SVGSVGElement>(null)
  const instructionsId = useId()
  const [width, setWidth] = useState(800)
  useEffect(() => {
    const svg = ref.current
    if (!svg || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > LEFT + RIGHT_INSET) setWidth(entry.contentRect.width)
    })
    observer.observe(svg)
    return () => observer.disconnect()
  }, [])

  const values = [
    0, limits?.min, limits?.max,
    ...points.flatMap(({ value, low, high }) => [value, low, high]),
    ...other.flatMap(series => series.points.map(point => point.y)),
  ].filter(hasValue)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const yTicks = axisTicks(min, min === max ? min + 1 : max, 6)
  const suggestedStep = yearEditStep(yTicks)
  const right = width - RIGHT_INSET
  const yRange = [yTicks[0], yTicks.at(-1)!] as const
  const scale = yearScale(years, yRange, [LEFT, right], [TOP, BOTTOM])
  const xTicks = [years[0]]
  for (const year of axisTicks(...years, Math.min(9, Math.round(width / 95)))) {
    if (Number.isInteger(year) && year > years[0] && year < years[1] &&
      scale.toX(year) - scale.toX(xTicks.at(-1)!) >= 54 && right - scale.toX(year) >= 54) xTicks.push(year)
  }
  if (years[1] !== years[0]) xTicks.push(years[1])

  const noPublished = points.some(p => hasValue(p.value)) && !points.some(p => p.kind === 'published' && hasValue(p.value))
  const paths = noPublished ? [] : yearLines(points, scale, form)
  const band = rangeBand(points, scale, form)
  const heldPoint = paths.some(path => path.held) ? points.find(p => p.kind === 'heldConstant' && hasValue(p.value)) : undefined
  const editAvailable = points.some(canEdit)

  return (
    <>
      {editAvailable && <p id={instructionsId} className="sr-only">{yearText.instructions}</p>}
      <svg ref={ref} viewBox={`0 0 ${width} ${HEIGHT}`} width="100%" height={HEIGHT}
        role="group" aria-label={label}
        className={`block overflow-visible text-ui-small tabular-nums ${editAvailable ? 'touch-none' : ''}`}>
        {yTicks.map(value => (
          <g key={value} aria-hidden="true">
            <line x1={LEFT} x2={right} y1={scale.toY(value)} y2={scale.toY(value)} stroke="var(--color-line)" />
            <text x={LEFT - 8} y={scale.toY(value)} dominantBaseline="middle" textAnchor="end"
              fill="var(--color-axis)">{tickFormat.format(value)}</text>
          </g>
        ))}
        {xTicks.map(year => (
          <text key={year} x={scale.toX(year)} y={HEIGHT - 5} textAnchor="middle" fill="var(--color-axis)">{year}</text>
        ))}
        {band && <path d={band} fill="var(--color-chosen-tint)" data-year-band="" />}
        {today !== undefined && (
          <g>
            <line x1={scale.toX(today)} x2={scale.toX(today)} y1={TOP} y2={BOTTOM}
              stroke="var(--color-axis)" strokeDasharray={heldDash} />
            <text x={scale.toX(today)} y={TOP - 6} textAnchor={today === years[1] ? 'end' : 'middle'}
              fill="var(--color-text)">{yearText.today}</text>
          </g>
        )}
        {stageYears.map(year => (
          <line key={year} data-stage-year={year} x1={scale.toX(year)} x2={scale.toX(year)}
            y1={BOTTOM} y2={BOTTOM + 8} stroke="var(--color-passed)" strokeWidth={3}><title>{year}</title></line>
        ))}
        {other.map((series, i) => {
          const colour = carrierColour(series.carrier, i)
          const dash = series.form === 'dashed' ? heldDash : seriesDash(i + 1)
          const d = curvePath(series.points, scale, (series.form ?? form) === 'steps' ? 'steps' : 'line')
          return <g key={series.id} data-source-line={series.id}>
            <title>{series.label}</title>
            <path d={d} fill="none" stroke={colour} strokeDasharray={dash} />
            {series.points.map(({ x, y }, index) => hasValue(y) &&
              !hasValue(series.points[index - 1]?.y) && !hasValue(series.points[index + 1]?.y)
              ? <circle key={index} cx={scale.toX(x)} cy={scale.toY(y)} r={3} fill={colour} /> : null)}
          </g>
        })}
        {paths.map(({ held, d }) => (
          <path key={d} data-year-line={held ? 'held' : 'solid'} d={d} fill="none" stroke={stroke}
            strokeWidth={2} strokeDasharray={held ? heldDash : undefined} />
        ))}
        {heldPoint && (
          <text x={scale.toX(heldPoint.year)} y={Math.max(TOP + 14, scale.toY(heldPoint.value!) - 12)}
            textAnchor={scale.toX(heldPoint.year) > width / 2 ? 'end' : 'start'} fill="var(--color-text)"
            stroke="var(--color-bg)" strokeWidth={3} paintOrder="stroke">{heldWords}</text>
        )}
        {points.map(point => {
          const { year, kind, value } = point
          if (!hasValue(value)) return null
          const editable = canEdit(point)
          const words = kind === 'heldConstant' ? heldWords : yearText.kinds[kind]
          const visibleMark = noPublished || kind === 'published' || kind === 'measured' || kind === 'yours' || editable
          const x = scale.toX(year)
          const y = scale.toY(value)
          const title = <title>{`${year}: ${value} ${unit} (${words})`}</title>
          return (
            <g key={year}>
              {kind === 'assumed'
                ? <path data-year={year} data-kind={kind} d={`M ${x} ${y - 5} l 5 5 -5 5 -5 -5 Z`}
                    fill="var(--color-bg)" stroke={stroke} strokeWidth={2} aria-hidden={editable}>{title}</path>
                : <circle data-year={year} data-kind={kind} cx={x} cy={y} r={visibleMark ? 4 : 0}
                    fill={kind === 'published' ? 'var(--color-bg)' : stroke} stroke={stroke}
                    strokeWidth={2} aria-hidden={editable || !visibleMark}>{title}</circle>}
              {editable && <circle cx={x} cy={y} r={11} fill="transparent" stroke="transparent"
                className="cursor-ns-resize focus-visible:stroke-ring"
                role="slider" tabIndex={0} aria-label={yearText.edit(label, year)}
                aria-describedby={instructionsId} aria-orientation="vertical"
                aria-valuemin={Math.min(value, limits?.min ?? yRange[0])}
                aria-valuemax={Math.max(value, limits?.max ?? yRange[1])}
                aria-valuenow={value} aria-valuetext={`${value} ${unit}`}
                onPointerDown={e => edit.pointerDown(e, year, value, scale, HEIGHT, suggestedStep)}
                onPointerMove={edit.pointerMove}
                onPointerUp={e => edit.pointerEnd(e, true)}
                onPointerCancel={e => edit.pointerEnd(e, false)}
                onLostPointerCapture={e => edit.pointerEnd(e, false)}
                onBlur={() => edit.finishYear(year, true)}
                onKeyDown={e => {
                  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
                    e.preventDefault()
                    edit.arrow(year, value, e.key, e.shiftKey, suggestedStep)
                  } else if (e.key === 'Enter' || e.key === 'Escape') {
                    e.preventDefault()
                    if (e.key === 'Escape') {
                      e.stopPropagation()
                      edit.finish(false)
                    } else edit.finishYear(year, true)
                  }
                }}
              />}
            </g>
          )
        })}
      </svg>
      {noPublished && <p className="text-ui-small text-ink-600">{pointsOnly}</p>}
      {other.length > 0 && (
        <ul className="flex flex-wrap gap-ui-field-x text-ui-small">
          {other.map((series, i) => (
            <li key={series.id} className="inline-flex items-center gap-2">
              <svg viewBox="0 0 32 8" aria-hidden="true" className="w-ui-control">
                <line x2={32} y1={4} y2={4} stroke={carrierColour(series.carrier, i)}
                  strokeDasharray={series.form === 'dashed' ? heldDash : seriesDash(i + 1)} />
              </svg>
              {series.label}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
