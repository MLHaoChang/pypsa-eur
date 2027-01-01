// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useCallback, useMemo, useRef, useState } from 'react'
import { useElementWidth } from '../../../hooks/useElementWidth'
import { timeWords as words } from '../../../texts/parts/seriesOverTime'
import { Button } from '../../Button'
import { SelectBox, Tabs } from '../../Choice'
import type { SeriesOverTimeProps } from '../../contracts'
import { ChartFrame } from '../frame/ChartFrame'
import { SeriesFigures } from './SeriesFigures'
import { SeriesTable } from './SeriesTable'
import { TimePlot } from './TimePlot'
import { calendarDay, dateKey, DAY_MS, prepareSeries, selectedWeek, timeView, WEEK_MS,
  weekFromInput, weekInput, type PreparedSeries } from './timeViews'

const VIEWS = (['year', 'week', 'day', 'sorted'] as const).map(id => ({ id, label: words[id] }))
const DAY_OPTIONS = [
  { id: 'all', label: words.allDays },
  { id: 'weekday', label: words.weekday },
  { id: 'weekend', label: words.weekend },
]

function timeFormat(zone: string, options: Intl.DateTimeFormatOptions) {
  try { return new Intl.DateTimeFormat(undefined, { ...options, timeZone: zone }) }
  catch { return new Intl.DateTimeFormat(undefined, { ...options, timeZone: 'UTC' }) }
}

export function SeriesOverTime(props: SeriesOverTimeProps) {
  const { label, unit, series, timeZone, view, onView, from, onFrom, marks, form,
    empty, loading, error, onRetry, outOfDate, sumUnit } = props
  const [element, setElement] = useState<HTMLDivElement | null>(null)
  const [table, setTable] = useState(false)
  const [localDate, setLocalDate] = useState<{ date: string; from?: string }>()
  const [day, setDay] = useState('all')
  const tableTrigger = useRef<HTMLElement | null>(null)
  const width = useElementWidth(element)
  // Cap the total number of bins in overlays while preserving extrema inside each bin.
  const limit = Math.max(2, Math.min(240, Math.floor(600 / Math.max(1, series.length)), Math.floor((width ?? 120) * 2)))

  const { sources, invalid, incompatible, effectiveUnit } = useMemo(() => {
    const sources: PreparedSeries[] = []
    const invalid: string[] = []
    const units = [...new Set(series.map(input => input.unit ?? unit))]
    const incompatible = units.length > 1
      ? words.mixedUnits(units.join(', ')) : series.length > 5 ? words.max : undefined
    if (!incompatible) for (const input of series) {
      try { sources.push(prepareSeries(input)) }
      catch { invalid.push(input.label) }
    }
    return { sources, invalid, incompatible, effectiveUnit: units[0] ?? unit }
  }, [series, unit])

  const first = Math.min(...sources.map(source => source.data.t[0] ?? source.end))
  const controlledDate = from !== undefined && onFrom !== undefined
  const currentDate = !controlledDate && localDate?.from === from ? localDate?.date ?? from : from
  const startWeek = selectedWeek(Number.isFinite(first) ? first : 0, currentDate)
  const week = dateKey(startWeek)
  const changeDate = (date: string) => {
    if (!controlledDate) setLocalDate({ date, from })
    onFrom?.(date)
  }
  const requestedDay = calendarDay(from === undefined ? undefined : currentDate)
  const dayUnavailable = view === 'day' && requestedDay === undefined
    && sources.some(source => source.data.hours.some(hours => hours > 24))
  const dayDate = requestedDay === undefined ? undefined : dateKey(requestedDay)
  const viewDate = view === 'week' ? week : view === 'day' ? dayDate : undefined
  const curves = useMemo(() => dayUnavailable ? [] : sources.map(source => ({
    input: source.input, trace: timeView(source, view, limit, viewDate, day),
  })), [sources, view, limit, viewDate, day, dayUnavailable])
  const frameSeries = useMemo(() => curves.map(({ input, trace }) => ({
    id: input.id, label: input.label, points: trace.points.map(point => ({ x: point.x, y: point.y ?? point.band?.[1] ?? null })),
  })), [curves])
  const monthOptions = useMemo(() => {
    if (view !== 'day' || requestedDay !== undefined || dayUnavailable) return []
    const months = new Set<string>()
    for (const { data, end } of sources) {
      if (!data.t.length) continue
      const month = new Date(data.t[0])
      month.setUTCDate(1)
      month.setUTCHours(0, 0, 0, 0)
      for (; month.getTime() < end; month.setUTCMonth(month.getUTCMonth() + 1)) {
        months.add(dateKey(month.getTime()).slice(0, 7))
      }
    }
    return [...months].sort().map(month => ({ id: month, label: month }))
  }, [view, sources, requestedDay, dayUnavailable])
  const { clock, yearTick, weekTick, zone } = useMemo(() => {
    const clock = timeFormat(timeZone, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit',
      minute: '2-digit', hourCycle: 'h23', timeZoneName: 'shortOffset' })
    return {
      clock, zone: clock.resolvedOptions().timeZone,
      yearTick: timeFormat(timeZone, { month: 'short', day: 'numeric' }),
      weekTick: timeFormat(timeZone, { weekday: 'short', day: 'numeric' }),
    }
  }, [timeZone])
  const chronological = view === 'year' || view === 'week'
  const xLabel = chronological ? `${words.time} (${zone})` : view === 'day' ? `${words.hour} (UTC)` : `${words.percent} (%)`
  const clockText = useCallback((time: number) => zone === 'UTC'
    ? new Date(time).toISOString().replace('T', ' ').replace('Z', '') + ' UTC'
    : clock.format(time), [clock, zone])
  const formatX = (x: number) => {
    if (chronological) return clockText(x)
    if (view === 'sorted') return `${Number(x.toPrecision(8))}%`
    const minutes = Math.round(x * 60)
    return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
  }
  const formatTick = (x: number) => view === 'year' ? yearTick.format(x) : view === 'week' ? weekTick.format(x) : formatX(x)
  const problem = [error, incompatible, invalid.length ? words.invalid(invalid.join(', ')) : undefined,
    dayUnavailable ? words.dayLength : undefined].filter(Boolean).join(' ')
  const available = curves.some(curve => curve.trace.points.some(point => point.y !== null || point.band))
  const canOpenTable = available || curves.some(curve => curve.trace.rows.t.length > 0 && curve.trace.rows.v.some(value => value !== null))
  const hideTable = () => {
    setTable(false)
    tableTrigger.current?.focus()
  }

  return <div ref={setElement} className="grid min-w-0 gap-2">
    <Tabs label={words.views} options={VIEWS} value={view} onChange={onView}>
      <ChartFrame title={label} summary={words.viewSummary(words[view])}
        x={{ label: chronological ? words.time : xLabel, type: chronological ? 'time' : 'number' }}
        y={{ label: words.value, unit: effectiveUnit }} timeZone={chronological ? zone : undefined}
        series={canOpenTable ? frameSeries : []} loading={loading} empty={empty} error={problem || undefined}
        period={view === 'week' ? `${week} – ${dateKey(startWeek + WEEK_MS - DAY_MS)}` : view === 'day' ? dayDate : undefined}
        onRetry={error ? onRetry : undefined} outOfDate={outOfDate}
        onOpenTable={canOpenTable ? () => {
          if (!table && document.activeElement instanceof HTMLElement) tableTrigger.current = document.activeElement
          if (table) hideTable()
          else setTable(true)
        } : undefined}
        controls={view === 'week' ? <div className="flex flex-wrap items-center gap-2">
          <Button label={words.previousWeek} onClick={() => changeDate(dateKey(startWeek - WEEK_MS))} />
          <label className="flex flex-wrap items-center gap-2 text-ui-small">{words.weekOf}
            <input className="ui-focus min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x"
              type="week" value={weekInput(startWeek)} onChange={event => {
                const date = weekFromInput(event.target.value)
                if (date) changeDate(date)
              }} />
          </label>
          <Button label={words.nextWeek} onClick={() => changeDate(dateKey(startWeek + WEEK_MS))} />
        </div> : view === 'day' && requestedDay !== undefined ? <label className="flex flex-wrap items-center gap-2 text-ui-small">
          {words.date}
          <input className="ui-focus min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x"
            type="date" value={dayDate} onChange={event => { if (event.target.value) changeDate(event.target.value) }} />
        </label> : view === 'day' && requestedDay === undefined ? <SelectBox label={words.averageDay} value={day}
          options={[...DAY_OPTIONS, ...monthOptions]} onChange={setDay} /> : undefined}>
        <TimePlot curves={curves} view={view} form={form} marks={marks} xLabel={xLabel}
          unit={effectiveUnit} timeZone={zone} formatTick={formatTick} />
        {(view === 'week' || view === 'day') && (
          <p className="text-ui-small font-semibold">{words.wholeSeries}</p>
        )}
        <SeriesFigures sources={sources} unit={effectiveUnit} sumUnit={effectiveUnit === unit ? sumUnit : undefined} formatTime={clockText} />
      </ChartFrame>
      {table && canOpenTable && <SeriesTable key={view} label={label} xLabel={xLabel} unit={effectiveUnit} formatX={formatX}
        sources={curves.map(({ input, trace }) => ({ label: input.label, data: trace.rows }))} onClose={hideTable} />}
    </Tabs>
  </div>
}
