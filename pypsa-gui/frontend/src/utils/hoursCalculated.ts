import { readableWindow } from './readableTime'

export interface TimeBase {
  stamps: string[]
  /** Solver weights, not necessarily elapsed time. */
  hours: number[]
  years?: number[]
  /** Actual elapsed hours, for irregular bins or a last interval of a different length. */
  stepHours?: number[]
}

export interface Coverage {
  kind: 'fullYear' | 'window' | 'sample' | 'empty'
  calculatedHours: number
  representedHours: number
  yearHours: number
  /** Fraction of the reference year (or longer calendar span) actually covered, from 0 to 1. */
  share: number
  /** The original first and last snapshot stamps in each window, both inclusive. */
  windows: { from: string; to: string }[]
  preview: boolean
  words: string
  short: string
}

const HOUR = 3600000
const DAY = 24 * HOUR
const WEEK = 168
const STEP_TOLERANCE = 1000
const count = new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 }).format
const longDay = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
}).format

export const coverageText = {
  empty: 'No hours calculated',
  full: 'Full year',
  preview: 'Preview: ',
  weighted: ', weighted to the year',
  represented: (hours: number) => ', representing ' + count(hours) + (hours === 1 ? ' hour' : ' hours'),
  stages: (n: number) => ', in each of ' + n + ' stages',
  omitted: (day: string) => ', missing ' + day,
  year: (year: number, hours: number) => 'Full year ' + year + ' (' + count(hours) + ' hours)',
  twelveMonths: (start: string, end: string, hours: number) =>
    'Twelve months, ' + start + ' to ' + end + ' (' + count(hours) + ' hours)',
  single: (start: string) => '1 sample from ' + start,
  sample: (n: number, weeks: boolean) => n + (weeks ? ' sample weeks' : ' sample windows'),
  window: (hours: number, start: string, end?: string) => (hours === WEEK ? '1 week' :
    count(hours) + (hours === 1 ? ' hour' : ' hours')) + (end ? ', ' + start + ' to ' + end : ' from ' + start),
  fraction: (actual: number, year: number) => ' (' + count(actual) + ' of ' + count(year) + ' hours)',
  short: (hours: number) => 'Preview: ' + count(hours) + ' h',
  reached: 'Reached',
  missed: 'Missed',
  qualifier: ' in the preview',
}

const words = coverageText

/** Use UTC as a coordinate system for wall time. Never apply an offset from the stamp. */
function wallTime(stamp: string): number {
  const match = /^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(:\d\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?$/.exec(stamp)
  if (match) {
    const time = Date.parse(match[1] + 'T' + match[2] + (match[3] ?? '') + 'Z')
    if (Number.isFinite(time) && new Date(time).toISOString().startsWith(match[1])) return time
  }
  throw new RangeError('Invalid snapshot timestamp')
}

function day(time: number): string {
  const stamp = new Date(time).toISOString()
  return readableWindow(stamp, stamp).split(',')[0]
}

/**
 * One calendar per stage. Stamps mark the beginning of each time step.
 * Without explicit durations, treat each observation as at most one hour
 * or the shortest observed gap for finer data. Pass stepHours for coarser
 * and irregular intervals. Even regularly spaced weights may be samples.
 */
export function describe({ stamps, hours, years, stepHours }: TimeBase): Coverage {
  if (stamps.length !== hours.length) throw new RangeError('Timestamp and hours lengths differ')
  if (stepHours && stepHours.length !== stamps.length) throw new RangeError('Step duration lengths differ')
  if (!stamps.length) {
    return { kind: 'empty', calculatedHours: 0, representedHours: 0, yearHours: 0, share: 0,
      windows: [], preview: true, words: words.empty, short: words.empty }
  }

  const times = stamps.map(wallTime)
  const firstDate = new Date(times[0])
  const year = firstDate.getUTCFullYear()
  const start = Date.UTC(year, 0, 1)
  const end = Date.UTC(year + 1, 0, 1)
  const firstMonth = firstDate.getUTCMonth()
  const monthStart = Date.UTC(year, firstMonth, 1)
  const twelveMonthEnd = Date.UTC(year + 1, firstMonth, 1)
  let stride = times.length === 1 ? HOUR : Infinity
  let representedHours = 0
  for (let i = 0; i < times.length; i++) {
    if (!Number.isFinite(hours[i]) || hours[i] <= 0) throw new RangeError('Step hours must be finite and positive')
    representedHours += hours[i]
    if (i > 0) {
      const gap = times[i] - times[i - 1]
      if (gap <= 0) throw new RangeError('Timestamps must be in strictly increasing order')
      stride = Math.min(stride, gap)
    }
  }
  if (!Number.isFinite(representedHours)) throw new RangeError('Total hours must be finite')

  const interval = Math.min(stride, HOUR)
  const spans: { first: number; last: number; until: number }[] = []
  for (let i = 0; i < times.length; i++) {
    const prior = spans[spans.length - 1]
    const elapsed = stepHours ? stepHours[i] * HOUR : interval
    const until = times[i] + elapsed
    if (!Number.isFinite(elapsed) || until <= times[i]) throw new RangeError('Step duration must be positive')
    if (!Number.isFinite(new Date(until).getTime())) throw new RangeError('Step end is outside the supported date range')
    const gap = prior ? times[i] - prior.until : Infinity
    if (gap < -STEP_TOLERANCE) throw new RangeError('Overlapping time steps')
    if (prior && gap <= STEP_TOLERANCE) {
      prior.last = i
      prior.until = Math.max(prior.until, until)
    } else {
      spans.push({ first: i, last: i, until })
    }
  }
  const finalSpan = spans[spans.length - 1]
  // Align a rounded final step with the year boundary or the end of twelve whole months.
  const boundaries = times[0] === monthStart && firstMonth !== 0 ? [end, twelveMonthEnd] : [end]
  const boundary = boundaries.find(value =>
    value > times[finalSpan.last] && Math.abs(finalSpan.until - value) <= STEP_TOLERANCE)
  if (boundary !== undefined) finalSpan.until = boundary
  const full = spans.length === 1 && times[0] === monthStart && finalSpan.until === twelveMonthEnd
  const durations = spans.map(span => (span.until - times[span.first]) / HOUR)
  const calculatedHours = durations.reduce((a, b) => a + b, 0)
  const lastCovered = Math.ceil(finalSpan.until) - 1
  const lastYear = new Date(lastCovered).getUTCFullYear()
  const crossesYear = lastYear !== year
  const calendarHours = (end - start) / HOUR
  const yearHours = full ? (twelveMonthEnd - monthStart) / HOUR
    : calculatedHours > calendarHours ? (Date.UTC(lastYear + 1, 0, 1) - start) / HOUR : calendarHours
  const isolated = times.length === 1 && !stepHours
  const kind = full ? 'fullYear' : spans.length === 1 && !isolated ? 'window' : 'sample'
  let detail: string
  if (full) {
    detail = crossesYear ? words.twelveMonths(longDay(times[0]), longDay(lastCovered), yearHours)
      : words.year(year, yearHours)
  } else {
    const firstDayLabel = day(times[0])
    const lastDayLabel = crossesYear ? day(lastCovered) : undefined
    const label = isolated ? words.single(firstDayLabel)
      : kind === 'window' ? words.window(calculatedHours, firstDayLabel, lastDayLabel)
      : words.sample(spans.length, durations.every(h => h === WEEK)) +
        (lastDayLabel ? ', ' + firstDayLabel + ' to ' + lastDayLabel : '')
    detail = words.preview + label + words.fraction(calculatedHours, yearHours)
    if (!crossesYear && yearHours === 8784 && calculatedHours === 8760) {
      const missing = [start, ...spans.map(s => s.until)].find((t, i) =>
        t % DAY === 0 && (i < spans.length ? times[spans[i].first] : end) - t === DAY)
      if (missing !== undefined) detail += words.omitted(day(missing))
    }
  }
  if (Math.abs(calculatedHours - representedHours) > 0.01) {
    detail += Math.abs(representedHours - yearHours) <= 0.01 ? words.weighted : words.represented(representedHours)
  }
  if (years && years.length > 1) detail += words.stages(years.length)
  return { kind, calculatedHours, representedHours, yearHours, share: calculatedHours / yearHours,
    windows: spans.map(s => ({ from: stamps[s.first], to: stamps[s.last] })), preview: !full,
    words: detail, short: full ? words.full : words.short(calculatedHours) }
}

export function verdictWord(reached: boolean, result: Coverage): string {
  return (reached ? words.reached : words.missed) + (result.preview ? words.qualifier : '')
}
