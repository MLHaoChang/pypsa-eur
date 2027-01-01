// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ChartFrameProps } from '../../contracts'

const HOUR = 3_600_000
const DAY = 24 * HOUR

/** Local extension until the shared contracts can carry the time zone. */
export type FrameChartProps = ChartFrameProps & { timeZone?: string }

export function chartClock(requested: string | undefined, dates: readonly number[]) {
  let timeZone = 'UTC'
  try {
    new Intl.DateTimeFormat('en', { timeZone: requested ?? 'UTC' })
    timeZone = requested ?? 'UTC'
  }
  catch { /* An invalid zone does not make a valid UTC timestamp unreadable. */ }
  const year = new Intl.DateTimeFormat('en-GB', { timeZone, year: 'numeric' })
  const years = dates.filter(ms => Number.isFinite(new Date(ms).getTime()))
  const includeYear = years.length > 1 && year.format(years[0]) !== year.format(years[years.length - 1])
  const date = new Intl.DateTimeFormat('en-GB', {
    timeZone, day: 'numeric', month: 'short', year: includeYear ? 'numeric' : undefined,
  })
  const time = new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
  const offsetFormat = new Intl.DateTimeFormat('en-GB', { timeZone, timeZoneName: 'longOffset' })
  const offsetName = (ms: number) => offsetFormat.formatToParts(ms).find(part => part.type === 'timeZoneName')?.value
  return {
    timeZone,
    format(ms: number, withOffset = false) {
      if (!Number.isFinite(new Date(ms).getTime())) return String(ms)
      const label = `${date.format(ms)} ${time.format(ms)}`
      return withOffset && timeZone !== 'UTC' ? `${label} ${offsetName(ms)}` : label
    },
    offset(ms: number) {
      if (timeZone === 'UTC') return 0
      const zone = offsetName(ms)
      const parsed = /^GMT([+-])(\d{2}):(\d{2})/.exec(zone ?? '')
      return parsed ? (parsed[1] === '-' ? -1 : 1) * (Number(parsed[2]) * 60 + Number(parsed[3])) * 60_000 : 0
    },
  }
}

function calendarMonths(from: number, to: number) {
  const start = new Date(from)
  const end = new Date(to)
  const month = start.getUTCFullYear() * 12 + start.getUTCMonth()
  const last = end.getUTCFullYear() * 12 + end.getUTCMonth()
  const wanted = Math.max(1, Math.ceil((last - month) / 4))
  const step = [1, 2, 3, 4, 6, 12].find(value => value >= wanted) ?? Math.ceil(wanted / 12) * 12
  const ticks: number[] = []
  for (let index = month; index <= last; index += step) {
    const date = new Date(0)
    date.setUTCFullYear(Math.floor(index / 12), index % 12, 1)
    ticks.push(date.getTime())
  }
  return ticks
}

export function calendarTicks(min: number, max: number, clock: ReturnType<typeof chartClock>) {
  if (![min, max].every(time => Number.isFinite(new Date(time).getTime()))) return []
  const from = min + clock.offset(min)
  const to = max + clock.offset(max)
  if (from > to) return [min]
  const span = to - from
  let civil: number[]
  if (span >= 120 * DAY) civil = calendarMonths(from, to)
  else {
    const units = span > 2 * DAY ? [DAY, 2 * DAY, 3 * DAY, 7 * DAY, 14 * DAY, 28 * DAY, 30 * DAY]
      : [HOUR, 2 * HOUR, 3 * HOUR, 4 * HOUR, 6 * HOUR, 8 * HOUR, 12 * HOUR]
    const step = units.find(unit => unit >= span / 4) ?? units[units.length - 1]
    const first = Math.ceil(from / step) * step
    civil = Array.from({ length: Math.floor((to - first) / step) + 1 }, (_, i) => first + i * step)
  }
  const ticks = civil.flatMap(wall => {
    if (!Number.isFinite(new Date(wall).getTime())) return []
    let utc = wall - clock.offset(wall)
    if (!Number.isFinite(new Date(utc).getTime())) return []
    utc = wall - clock.offset(utc)
    // Leave the right edge to the data; an end-aligned label there can crowd the preceding tick.
    return utc >= min && utc < max && utc + clock.offset(utc) === wall ? [utc] : []
  })
  return ticks.length ? [...new Set(ticks)].sort((a, b) => a - b) : [min]
}
