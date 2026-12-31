// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { averageDay, durationCurve, missingShare, reduce, totals, weekAround, type Series } from '../../../utils/seriesViews'
import type { SeriesOverTimeProps, SeriesView } from '../../contracts'

export const HOUR_MS = 3_600_000
const DAY_MS = 24 * HOUR_MS
export const WEEK_MS = 7 * DAY_MS

export type TimeSeriesInput = SeriesOverTimeProps['series'][number]
export type TimePoint = { x: number; y: number | null; band?: [number, number]; gap?: boolean }

export function prepareSeries(input: TimeSeriesInput) {
  let end = Date.parse(input.start)
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(input.start) || !Number.isFinite(end)) throw new RangeError()
  const hours = input.values.map(() => input.stepMinutes / 60)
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

export function selectedWeek(first: number, from?: string) {
  const date = from && /^\d{4}-\d{2}-\d{2}$/.test(from) ? Date.parse(`${from}T00:00:00Z`) : NaN
  return monday(Number.isFinite(date) && dateKey(date) === from ? date : first)
}

/** Attach gaps to the same index buckets used by the reducer. No curve bridges a bucket with a gap. */
export function overview(data: Series, count: number): TimePoint[] {
  const reduced = reduce(data, count)
  const n = reduced.t.length
  return reduced.t.map((x, i) => {
    const start = Math.floor(i * data.t.length / n)
    const end = Math.floor((i + 1) * data.t.length / n)
    const gap = data.v.indexOf(null, start) !== -1 && data.v.indexOf(null, start) < end
    const min = reduced.min[i]
    const max = reduced.max[i]
    return { x, y: gap ? null : reduced.mean[i], band: min !== null && max !== null ? [min, max] : undefined, gap }
  })
}

function weekData(data: Series, from: number): Series {
  const selected = weekAround(data, from)
  const to = from + WEEK_MS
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

export type TimeTrace = {
  points: TimePoint[]
  bounds: [number, number]
  rows: Series
}

export function timeView(source: PreparedSeries, view: SeriesView, count: number, from?: string, day = 'all'): TimeTrace {
  const { data, end } = source
  const first = data.t[0] ?? Date.parse(source.input.start)
  if (view === 'year') return { points: overview(data, count), bounds: [first, end], rows: data }
  if (view === 'week') {
    const week = selectedWeek(first, from)
    const rows = weekData(data, week)
    const points = rows.t.map((x, i) => ({ x, y: rows.v[i] }))
    if (points.length) {
      const last = points.length - 1
      points.push({ x: rows.t[last] + rows.hours![last] * HOUR_MS, y: rows.v[last] })
    }
    return { points, bounds: [week, week + WEEK_MS], rows }
  }
  if (view === 'day') {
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
