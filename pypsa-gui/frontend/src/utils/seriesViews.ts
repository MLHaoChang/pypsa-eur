// Chart data for ascending UTC epoch milliseconds. Each step's weight is its length in hours.
import { safeMinMax } from './numeric'

export type Series = { t: number[]; v: (number | null)[]; hours?: number[] }

type ReducedSeries = { t: number[]; min: (number | null)[]; max: (number | null)[]; mean: (number | null)[] }
type DayGrouping = 'all' | 'month' | 'weekdayWeekend'

const HOUR_MS = 3_600_000
const DAY_MS = 24 * HOUR_MS
const MAX_DATE_MS = 8.64e15

function validate({ t, v, hours }: Series): void {
  if (t.length !== v.length || (hours && t.length !== hours.length)) {
    throw new RangeError(`Series lengths must agree (t=${t.length}, v=${v.length}, hours=${hours?.length ?? 'omitted'}).`)
  }
  for (let i = 0; i < t.length; i++) {
    const time = t[i]
    if (!Number.isFinite(time) || Math.abs(time) > MAX_DATE_MS) {
      throw new RangeError(`Series timestamp at index ${i} must be a valid UTC epoch millisecond.`)
    }
    if (i > 0 && time < t[i - 1]) {
      throw new RangeError(`Series timestamps must be ascending (index ${i}).`)
    }
    if (v[i] !== null && !Number.isFinite(v[i])) {
      throw new RangeError(`Series value at index ${i} must be finite or null.`)
    }
    if (hours && (!Number.isFinite(hours[i]) || hours[i] <= 0)) {
      throw new RangeError(`Series hours at index ${i} must be finite and positive.`)
    }
  }
}

/** Equal-sized index buckets, anchored at their first timestamp. Missing values carry no weight in the mean. */
export function reduce(series: Series, maxPoints: number): ReducedSeries {
  validate(series)
  if (!Number.isInteger(maxPoints) || maxPoints < 2) {
    throw new RangeError('Reduction requires an integer maxPoints of at least 2.')
  }
  const { t, v, hours } = series
  if (t.length <= maxPoints) {
    return { t: t.slice(), min: v.slice(), max: v.slice(), mean: v.slice() }
  }

  const result: ReducedSeries = { t: [], min: [], max: [], mean: [] }
  for (let bucket = 0; bucket < maxPoints; bucket++) {
    const from = Math.floor(bucket * t.length / maxPoints)
    const to = Math.floor((bucket + 1) * t.length / maxPoints)
    const values: number[] = []
    let energy = 0
    let observedHours = 0
    for (let i = from; i < to; i++) {
      const value = v[i]
      if (value === null) continue
      const weight = hours?.[i] ?? 1
      values.push(value)
      energy += value * weight
      observedHours += weight
    }
    const { min, max } = safeMinMax(values)
    result.t.push(t[from])
    result.min.push(values.length ? min : null)
    result.max.push(values.length ? max : null)
    result.mean.push(observedHours ? energy / observedHours : null)
  }
  return result
}

/** Selects by step start, including fromMs and excluding toMs. Durations are preserved. */
export function slice(series: Series, fromMs: number, toMs: number): Series {
  validate(series)
  const { t, v, hours } = series
  const first = t.findIndex(time => time >= fromMs)
  const last = t.findIndex(time => time >= toMs)
  const from = first === -1 ? t.length : first
  const to = last === -1 ? t.length : last
  return { t: t.slice(from, to), v: v.slice(from, to), ...(hours && { hours: hours.slice(from, to) }) }
}

/** Selects the Monday-to-Monday UTC week containing ms. */
export function weekAround(series: Series, ms: number): Series {
  const weekday = new Date(ms).getUTCDay()
  if (Number.isNaN(weekday)) throw new RangeError('Week requires a valid UTC epoch millisecond.')
  const monday = (Math.floor(ms / DAY_MS) - (weekday + 6) % 7) * DAY_MS
  return slice(series, monday, monday + 7 * DAY_MS)
}

function dayKey(date: Date, by: DayGrouping): string {
  if (by === 'month') return date.toISOString().split('T')[0].slice(0, -3)
  if (by === 'weekdayWeekend') {
    const weekday = date.getUTCDay()
    return weekday === 0 || weekday === 6 ? 'weekend' : 'weekday'
  }
  return 'all'
}

/**
 * UTC hourly averages, with month keys in YYYY-MM form or weekday/weekend keys.
 * Sub-hour steps belong to their starting hour. Longer steps up to one day
 * contribute to each hour they cover.
 */
export function averageDay(
  series: Series,
  opts?: { by?: DayGrouping },
): { key: string; hourly: (number | null)[] }[] {
  validate(series)
  const { t, v, hours } = series
  const by = opts?.by ?? 'all'
  const groups = new Map<string, { energy: number[]; observedHours: number[] }>()

  function add(time: number, value: number | null, weight: number): void {
    const date = new Date(time)
    const key = dayKey(date, by)
    let group = groups.get(key)
    if (!group) {
      group = { energy: Array(24).fill(0), observedHours: Array(24).fill(0) }
      groups.set(key, group)
    }
    if (value !== null) {
      const hour = date.getUTCHours()
      group.energy[hour] += value * weight
      group.observedHours[hour] += weight
    }
  }

  for (let i = 0; i < t.length; i++) {
    const weight = hours?.[i] ?? 1
    if (weight > 24) {
      throw new RangeError(`Average day requires steps of at most 24 hours (index ${i} is ${weight} hours).`)
    }
    const time = t[i]
    if (weight < 1 || (weight === 1 && time % HOUR_MS === 0)) {
      add(time, v[i], weight)
      continue
    }

    const end = time + weight * HOUR_MS
    for (let cursor = time; cursor < end;) {
      const nextHour = (Math.floor(cursor / HOUR_MS) + 1) * HOUR_MS
      const next = Math.min(end, nextHour)
      add(cursor, v[i], (next - cursor) / HOUR_MS)
      cursor = next
    }
  }
  return Array.from(groups, ([key, { energy, observedHours }]) => ({
    key,
    hourly: energy.map((sum, hour) => observedHours[hour] ? sum / observedHours[hour] : null),
  }))
}

/** Sample the descending curve over 0–100% of observed hours. At an exact boundary, use the higher value. */
export function durationCurve(series: Series, points = 101): { pct: number; value: number }[] {
  validate(series)
  if (!Number.isInteger(points) || points < 1) {
    throw new RangeError('Duration curve requires a positive integer points count.')
  }
  const observed: { value: number; hours: number }[] = []
  for (let i = 0; i < series.v.length; i++) {
    const value = series.v[i]
    if (value !== null) observed.push({ value, hours: series.hours?.[i] ?? 1 })
  }
  if (!observed.length) return []

  observed.sort((a, b) => b.value - a.value)
  const observedHours = observed.reduce((sum, step) => sum + step.hours, 0)
  let step = 0
  let coveredHours = observed[0].hours
  const intervals = Math.max(points - 1, 1)
  return Array.from({ length: points }, (_, i) => {
    const target = i * observedHours / intervals
    while (coveredHours < target && step < observed.length - 1) {
      step++
      coveredHours += observed[step].hours
    }
    return { pct: i * 100 / intervals, value: observed[step].value }
  })
}

/** Fraction of all step hours with a missing value, from zero to one. */
export function missingShare(series: Series): number {
  validate(series)
  let missingHours = 0
  let totalHours = 0
  for (let i = 0; i < series.v.length; i++) {
    const weight = series.hours?.[i] ?? 1
    totalHours += weight
    if (series.v[i] === null) missingHours += weight
  }
  return totalHours ? missingHours / totalHours : 0
}

/** Energy is value × hours. With no observations, only missingHours has a numeric value. */
export function totals(series: Series): {
  energy: number | null
  peak: number | null
  peakAt: number | null
  low: number | null
  mean: number | null
  missingHours: number
} {
  validate(series)
  const values: number[] = []
  let energy = 0
  let observedHours = 0
  let missingHours = 0
  for (let i = 0; i < series.v.length; i++) {
    const value = series.v[i]
    const weight = series.hours?.[i] ?? 1
    if (value === null) {
      missingHours += weight
    } else {
      values.push(value)
      energy += value * weight
      observedHours += weight
    }
  }
  if (values.length === 0) {
    return { energy: null, peak: null, peakAt: null, low: null, mean: null, missingHours }
  }
  const { min: low, max: peak } = safeMinMax(values)
  const peakAt = series.t[series.v.indexOf(peak)]
  const mean = energy / observedHours
  return { energy, peak, peakAt, low, mean, missingHours }
}
