// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect } from 'react'
import { yearText } from '../../../texts/parts/valueOverYears'
import { Button } from '../../Button'
import type { ValueOverYearsProps, YearPoint } from '../../contracts'
import { ChartFrame } from '../frame/ChartFrame'
import { hasValue } from './geometry'
import { useYearEdit } from './useYearEdit'
import { YearBoxes } from './YearBoxes'
import { YearPlot } from './YearPlot'
import { YearTable } from './YearTable'

export function ValueOverYears(props: ValueOverYearsProps) {
  const { label, unit, points, others = [], years, today, stageYears, limits, form, editableYears,
    onMove, readOnly, table, loading, empty, error, onRetry, outOfDate } = props
  const edit = useYearEdit(props)
  const heldWords = props.heldWords ?? yearText.kinds.heldConstant
  const allYears = [
    ...points.map(point => point.year), ...others.flatMap(series => series.points.map(point => point.x)),
    ...stageYears, today,
  ].filter((year): year is number => year !== undefined)
  const axisYears = allYears.filter(hasValue)
  const from = years?.from ?? (axisYears.length ? Math.min(...axisYears) : 0)
  const to = years?.to ?? (axisYears.length ? Math.max(...axisYears) : 0)
  const validAxis = Number.isFinite(from) && Number.isFinite(to) && from <= to
  const inAxis = (year: number) => validAxis && year >= from && year <= to
  const outside = [...new Set(allYears.filter(year => !inAxis(year)))].sort((a, b) => a - b)
  const axisError = !validAxis ? yearText.invalidAxis : outside.length ? yearText.outside(outside) : undefined
  const visibleStages = [...new Set(stageYears.filter(inAxis))]
  const canEdit = (point: YearPoint) => Boolean(onMove && !readOnly && hasValue(point.value) &&
    (editableYears === undefined || editableYears.includes(point.year)))
  const visiblePoints = points.filter(point => inAxis(point.year)).sort((a, b) => a.year - b.year)
  const plotPoints = visiblePoints.map(point => edit.draft?.year === point.year && canEdit(point)
    ? { ...point, value: edit.draft.value } : point)
  const other = others.map(series => ({ ...series,
    points: series.points.filter(point => inAxis(point.x)).sort((a, b) => a.x - b.x),
  }))
  const boxes = plotPoints.flatMap(point => canEdit(point) && hasValue(point.value)
    ? [{ year: point.year, value: point.value }] : [])
  const draftIsEditable = edit.draft && visiblePoints.some(point => point.year === edit.draft?.year && canEdit(point))
  useEffect(() => {
    if (edit.draft && !draftIsEditable) edit.discard()
  }, [draftIsEditable, edit])

  return (
    <>
      <ChartFrame title={label} summary={[label, visibleStages.length && yearText.stages(visibleStages)].filter(Boolean).join('. ')}
        period={validAxis && (axisYears.length || years) ? yearText.range(from, to) : undefined}
        x={{ type: 'year', label: yearText.year, min: from, max: to }} y={{ label: unit }}
        series={[{ id: 'used', label, points: plotPoints.map(({ year, value }) => ({ x: year, y: value })) }, ...other]}
        empty={empty} loading={loading} error={[error, axisError].filter(Boolean).join(' ') || undefined}
        onRetry={error ? onRetry : undefined} outOfDate={outOfDate}
        onOpenTable={points.length ? table.onToggle : undefined}
        controls={readOnly ? <span className="text-ui-small text-ink-600">{readOnly}</span> : undefined}
      >
        <YearPlot label={label} unit={unit} points={plotPoints} other={other} years={[from, to]}
          today={today !== undefined && inAxis(today) ? today : undefined} stageYears={visibleStages}
          form={form} limits={limits} canEdit={canEdit} edit={edit} heldWords={heldWords}
          pointsOnly={props.pointsOnly ?? yearText.pointsOnly} />
        {boxes.length > 0 && <YearBoxes label={label} unit={unit} points={boxes} edit={edit} limits={limits} />}
      </ChartFrame>
      {table.open && points.length > 0 && (
        <div className="grid gap-ui-field-x">
          <div className="justify-self-end"><Button label={yearText.hideTable} onClick={table.onToggle} /></div>
          <YearTable label={label} unit={unit} points={points} heldWords={heldWords} />
        </div>
      )}
    </>
  )
}
