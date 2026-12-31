// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { averageDay, durationCurve, missingShare, reduce, slice, totals, weekAround, type Series } from '../../../utils/seriesViews'
import type { SeriesOverTimeProps, SeriesView } from '../../contracts'

export const HOUR_MS = 3_600_000
export const DAY_MS = 24 * HOUR_MS
export const WEEK_MS = 7 * DAY_MS

export type TimeSeriesInput = SeriesOverTimeProps['series'][number]
export type TimePoint = { x: number; y: number | null; band?: [number, number]; gap?: boolean }

export function prepareSeries(input: TimeSeriesInput) {
  let end = Date.parse(input.start)
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(input.start) || !Number.isFinite(end)) throw new RangeError()
  if (input.hours && input.hours.length !== input.values.length) throw new RangeError()
  const hours = input.hours ? [...input.hours] : input.values.map(() => input.stepMinutes / 60)
  const t = hours.map(weight => {
    const time = end
    end += weight * HOUR_MS
    return time
  })
  const data = { t, v: [...input.values], hours }
  const figures = totals(data)
  if (!Number.isFinite(new Date(end).getTime())) throw new RangeError()
  return { input, data, figures, end, sum: figures.missingHours ? null : figures.energy }
}
export type PreparedSeries = ReturnType<typeof prepareSeries>

export function dateKey(ms: number) {
  return new Date(ms).toISOString().split('T')[0]
}

export function monday(ms: number) {
  return (Math.floor(ms / DAY_MS) - (new Date(ms).getUTCDay() + 6) % 7) * DAY_MS
}

export function calendarDay(from?: string) {
  const date = from && /^\d{4}-\d{2}-\d{2}$/.test(from) ? Date.parse(`${from}T00:00:00Z`) : NaN
  return Number.isFinite(date) && dateKey(date) === from ? date : undefined
}

export function selectedWeek(first: number, from?: string) {
  return monday(calendarDay(from) ?? first)
}

export function weekInput(start: number) {
  const year = new Date(start + 3 * DAY_MS).getUTCFullYear()
  const first = monday(Date.parse(`${String(year).padStart(4, '0')}-01-04T00:00:00Z`))
  return `${year}-W${String((start - first) / WEEK_MS + 1).padStart(2, '0')}`
}

export function weekFromInput(value: string) {
  const match = /^(\d{4})-W(\d{2})$/.exec(value)
  if (match) {
    const start = monday(Date.parse(`${match[1]}-01-04T00:00:00Z`)) + (Number(match[2]) - 1) * WEEK_MS
    if (weekInput(start) === value) return dateKey(start)
  }
}

/** Attach gaps to the same index buckets used by the reducer. No curve bridges a bucket with a gap. */
export function overview(data: Series, count: number): TimePoint[] {
  const reduced = reduce(data, count)
  const n = reduced.t.length
  return reduced.t.map((x, i) => {
    const start = Math.floor(i * data.t.length / n)
    const end = Math.floor((i + 1) * data.t.length / n)
    let gap = false
    for (let j = start; !gap && j < end; j++) gap = data.v[j] === null
    const min = reduced.min[i]
    const max = reduced.max[i]
    return { x, y: gap ? null : reduced.mean[i], band: min !== null && max !== null ? [min, max] : undefined, gap }
  })
}

function windowData(data: Series, selected: Series, from: number, to: number): Series {
  const hours = selected.hours ?? []
  const first = data.t.findIndex(t => t >= from)
  const preceding = first === -1 ? data.t.length - 1 : first - 1
  const precedingEnd = data.t[preceding] + (data.hours?.[preceding] ?? 1) * HOUR_MS
  if (preceding >= 0 && precedingEnd > from) {
    selected.t.unshift(from)
    selected.v.unshift(data.v[preceding])
    hours.unshift((precedingEnd - from) / HOUR_MS)
  }
  for (let i = 0; i < hours.length; i++) hours[i] = Math.min(hours[i], (to - selected.t[i]) / HOUR_MS)
  return { ...selected, hours }
}

function windowPoints(rows: Series): TimePoint[] {
  const points = rows.t.map((x, i) => ({ x, y: rows.v[i] }))
  const last = points.length - 1
  if (last >= 0) points.push({ x: rows.t[last] + (rows.hours?.[last] ?? 1) * HOUR_MS, y: rows.v[last] })
  return points
}

export type TimeTrace = {
  points: TimePoint[]
  bounds: [number, number]
  rows: Series
}

export function timeView(source: PreparedSeries, view: SeriesView, count: number, from?: string, day = 'all'): TimeTrace {
  const { data, end } = source
  const first = data.t[0] ?? Date.parse(source.input.start)
  if (view === 'year') {
    const points = overview(data, Math.max(2, count - 1))
    if (points.length && points.length < count) points.push({ ...points[points.length - 1], x: end })
    return { points, bounds: [first, end], rows: data }
  }
  if (view === 'week') {
    const week = selectedWeek(first, from)
    const to = week + WEEK_MS
    const rows = windowData(data, weekAround(data, week), week, to)
    return { points: windowPoints(rows), bounds: [week, to], rows }
  }
  if (view === 'day') {
    const date = calendarDay(from)
    if (date !== undefined) {
      const to = date + DAY_MS
      const rows = windowData(data, slice(data, date, to), date, to)
      const hour = (ms: number) => (ms - date) / HOUR_MS
      return {
        points: windowPoints(rows).map(point => ({ ...point, x: hour(point.x) })),
        bounds: [0, 24],
        rows: { ...rows, t: rows.t.map(hour) },
      }
    }
    const by = day === 'all' ? 'all' : day === 'weekday' || day === 'weekend' ? 'weekdayWeekend' : 'month'
    const v = averageDay(data, { by }).find(group => group.key === day)?.hourly ?? []
    const t = v.map((_, hour) => hour)
    return { points: t.map((x, i) => ({ x, y: v[i] })), bounds: [0, 23], rows: { t, v } }
  }
  const observed = (1 - missingShare(data)) * 100
  const points: TimePoint[] = durationCurve(data).map(({ pct, value }) => ({ x: pct * observed / 100, y: value }))
  if (observed < 100 && points.length) points.push({ x: 100, y: null })
  return { points, bounds: [0, 100], rows: { t: points.map(p => p.x), v: points.map(p => p.y) } }
}
