import { describe, expect, it } from 'vitest'
import { averageDay, durationCurve, missingShare, reduce, slice, totals, weekAround, type Series } from './seriesViews'

const HOUR = 3_600_000
const start = Date.UTC(2024, 0, 1)
const handChecked: Series = {
  t: [0, 1, 2, 4].map(h => start + h * HOUR),
  v: [1, 3, 5, 7],
  hours: [1, 1, 2, 4],
}

describe('seriesViews', () => {
  it('uses step lengths for energy, mean and both sides of exact duration boundaries', () => {
    expect(totals(handChecked)).toEqual({
      energy: 42, peak: 7, peakAt: handChecked.t[3], low: 1, mean: 5.25, missingHours: 0,
    })
    const curve = durationCurve(handChecked)
    expect(curve).toHaveLength(101)
    expect(curve[0]).toEqual({ pct: 0, value: 7 })
    expect(curve[50]).toEqual({ pct: 50, value: 7 })
    expect(curve[51]).toEqual({ pct: 51, value: 5 })
    expect(curve[75]).toEqual({ pct: 75, value: 5 })
    expect(curve[76]).toEqual({ pct: 76, value: 3 })
    expect(curve[100]).toEqual({ pct: 100, value: 1 })
  })

  it('keeps the higher value at a 7% boundary without rounding the target up', () => {
    const curve = durationCurve({ t: [start, start + 7 * HOUR], v: [200, 0], hours: [7, 93] })
    expect(curve[7]).toEqual({ pct: 7, value: 200 })
    expect(curve[8]).toEqual({ pct: 8, value: 0 })
  })

  it('preserves the extrema in every bucket and the energy at every reduction size', () => {
    const length = 137
    const series: Series = {
      t: Array.from({ length }, (_, i) => start + i * HOUR),
      v: Array.from({ length }, (_, i) => 3 + (i * 13) % 53),
      hours: Array.from({ length }, (_, i) => (i % 7 + 1) / 4),
    }
    series.v[17] = 800
    series.v[123] = -200
    const energy = totals(series).energy
    if (energy === null) throw new Error("Expected energy for the populated series")
    for (let points = 2; points <= length; points++) {
      const result = reduce(series, points)
      expect(result.t).toHaveLength(points)
      let reducedEnergy = 0
      for (let bucket = 0; bucket < points; bucket++) {
        const from = Math.floor(bucket * length / points)
        const to = Math.floor((bucket + 1) * length / points)
        const values = series.v.slice(from, to) as number[]
        const hours = series.hours!.slice(from, to).reduce((a, b) => a + b)
        expect(result.t[bucket]).toBe(series.t[from])
        expect(result.min[bucket]).toBe(Math.min(...values))
        expect(result.max[bucket]).toBe(Math.max(...values))
        reducedEnergy += result.mean[bucket]! * hours
      }
      expect(Math.abs(reducedEnergy - energy) / Math.abs(energy)).toBeLessThan(1e-9)
    }
  })

  it('uses observed hours in mixed buckets and reports missing hours separately', () => {
    const series = {
      t: [0, 1, 2, 3, 4, 5],
      v: [null, null, null, null, 0, 20],
      hours: [1, 2, 1, 2, 1, 3],
    }
    expect(reduce(series, 2)).toEqual({
      t: [0, 3], min: [null, 0], max: [null, 20], mean: [null, 15],
    })
    expect(totals(series)).toEqual({ energy: 60, peak: 20, peakAt: 5, low: 0, mean: 15, missingHours: 6 })
    expect(missingShare(series)).toBe(0.6)
    expect(durationCurve(series, 5)).toEqual([
      { pct: 0, value: 20 }, { pct: 25, value: 20 }, { pct: 50, value: 20 },
      { pct: 75, value: 20 }, { pct: 100, value: 0 },
    ])
  })

  it('leaves short series values and all input arrays intact', () => {
    const series = { t: [0, 1, 2], v: [9, null, -4], hours: [1, 2, 3] }
    const snapshot = { t: [...series.t], v: [...series.v], hours: [...series.hours] }
    Object.freeze(series.t)
    Object.freeze(series.v)
    Object.freeze(series.hours)
    expect(reduce(series, 10)).toEqual({
      t: snapshot.t, min: snapshot.v, max: snapshot.v, mean: snapshot.v,
    })
    reduce(series, 2)
    slice(series, 0, 2)
    weekAround(series, 0)
    averageDay(series)
    durationCurve(series)
    totals(series)
    missingShare(series)
    expect(series).toEqual(snapshot)
  })

  it('slices by the start of UTC steps and includes Monday across a year change', () => {
    const t = ['2025-12-28T23:00Z', '2025-12-29T00:00Z', '2026-01-01T00:00Z', '2026-01-04T23:00Z', '2026-01-05T00:00Z'].map(Date.parse)
    const series = { t, v: [0, 1, 2, 3, 4], hours: [1, 2, 3, 4, 5] }
    const week = { t: t.slice(1, 4), v: [1, 2, 3], hours: [2, 3, 4] }
    expect(slice(series, t[1], t[4])).toEqual(week)
    expect(weekAround(series, t[2])).toEqual(week)
    expect(weekAround(series, t[3])).toEqual(week)
    expect(weekAround(series, t[4])).toEqual({ t: [t[4]], v: [4], hours: [5] })
    expect(slice({ t, v: series.v }, t[0], t[1])).toEqual({ t: [t[0]], v: [0] })
    expect(slice(series, t[4] + 1, Infinity)).toEqual({ t: [], v: [], hours: [] })
  })

  it('groups 15-minute and hourly values by UTC hour, calendar month and weekday', () => {
    const t = [start, start + HOUR / 4, start + 2 * HOUR, Date.UTC(2024, 0, 6), Date.UTC(2024, 1, 1)]
    const series = { t, v: [2, 10, null, 6, 20], hours: [0.25, 0.25, 1, 1, 1] }
    const hourly = (atMidnight: number) => [atMidnight, ...Array<null>(23).fill(null)]
    expect(averageDay(series)).toEqual([{ key: 'all', hourly: hourly(11.6) }])
    expect(averageDay(series, { by: 'month' })).toEqual([
      { key: '2024-01', hourly: hourly(6) },
      { key: '2024-02', hourly: hourly(20) },
    ])
    expect(averageDay(series, { by: 'weekdayWeekend' })).toEqual([
      { key: 'weekday', hourly: hourly(46 / 3) },
      { key: 'weekend', hourly: hourly(6) },
    ])
  })

  it('splits a daily step over its UTC hours, including across a weekend boundary', () => {
    const t = [Date.UTC(2024, 0, 5, 12)]
    const results = averageDay({ t, v: [9], hours: [24] }, { by: 'weekdayWeekend' })
    expect(results).toHaveLength(2)
    expect(results[0]).toEqual({ key: 'weekday', hourly: [...Array(12).fill(null), ...Array(12).fill(9)] })
    expect(results[1]).toEqual({ key: 'weekend', hourly: [...Array(12).fill(9), ...Array(12).fill(null)] })
  })

  it('uses real weekly and monthly hours and refuses them only in averageDay', () => {
    const weekly = { t: [start, start + 168 * HOUR, start + 336 * HOUR], v: [1, 9, 4], hours: [168, 168, 48] }
    expect(totals(weekly).energy).toBe(1872)
    expect(durationCurve(weekly, 5).map(row => row.value)).toEqual([9, 9, 4, 1, 1])
    expect(() => averageDay(weekly)).toThrow(RangeError)
    const monthly = {
      t: [start, Date.UTC(2024, 1, 1), Date.UTC(2024, 2, 1)],
      v: [2, 8, 6],
      hours: [31 * 24, 29 * 24, 31 * 24],
    }
    expect(reduce(monthly, 2).mean).toEqual([2, (8 * 696 + 6 * 744) / 1440])
    expect(totals(monthly).energy).toBe(11_520)
    expect(() => averageDay(monthly)).toThrow(/24 hours/i)
  })

  it('handles an empty series, a single point and an all-missing series', () => {
    const empty = { t: [], v: [] }
    expect(reduce(empty, 2)).toEqual({ t: [], min: [], max: [], mean: [] })
    expect(averageDay(empty)).toEqual([])
    expect(durationCurve(empty)).toEqual([])
    expect(missingShare(empty)).toBe(0)
    expect(totals(empty)).toEqual({ energy: null, peak: null, peakAt: null, low: null, mean: null, missingHours: 0 })

    const one = { t: [start], v: [-5] }
    expect(totals(one)).toEqual({ energy: -5, peak: -5, peakAt: start, low: -5, mean: -5, missingHours: 0 })
    expect(averageDay(one)[0].hourly).toEqual([-5, ...Array(23).fill(null)])
    expect(durationCurve(one, 2)).toEqual([{ pct: 0, value: -5 }, { pct: 100, value: -5 }])

    const missing = { t: [start], v: [null], hours: [2] }
    expect(durationCurve(missing)).toEqual([])
    expect(missingShare(missing)).toBe(1)
    expect(totals(missing)).toEqual({ energy: null, peak: null, peakAt: null, low: null, mean: null, missingHours: 2 })
  })

  it('keeps the first timestamp of tied peaks', () => {
    expect(totals({ t: [start, start + HOUR], v: [8, 8] }).peakAt).toBe(start)
  })

  it('checks lengths and order at each public entry point', () => {
    const views = [
      (s: Series) => reduce(s, 2), (s: Series) => slice(s, 0, 2),
      (s: Series) => weekAround(s, 0), averageDay, durationCurve, totals, missingShare,
    ]
    for (const view of views) {
      const mismatched = { t: [0, 1], v: [9], hours: [1, 1, 1] }
      expect(() => view(mismatched)).toThrow(RangeError)
      expect(() => view(mismatched)).toThrow(/t=2.*v=1.*hours=3/)
      expect(() => view({ t: [1, 0], v: [9, 10] })).toThrow(/ascending/i)
    }
    expect(() => reduce(handChecked, 1)).toThrow(RangeError)
    expect(() => reduce(handChecked, 2.1)).toThrow(RangeError)
    expect(() => durationCurve(handChecked, 0)).toThrow(RangeError)
  })

  it('reduces a full year in the time budget and also accepts every leap-year hour', () => {
    const year = (length: number): Series => ({
      t: Array.from({ length }, (_, i) => start + i * HOUR),
      v: Array.from({ length }, (_, i) => i % 24),
    })
    const series = year(8760)
    const began = performance.now()
    for (let run = 0; run < 20; run++) {
      expect(reduce(series, 500).t).toHaveLength(500)
    }
    const averageMs = (performance.now() - began) / 20
    console.info(`8,760 hours reduced to 500 in ${averageMs.toFixed(2)} ms on average (20 runs)`)
    expect(averageMs).toBeLessThan(200)
    const leapYear = year(8784)
    expect(totals(leapYear).energy).toBe(366 * 24 * 11.5)
    expect(reduce(leapYear, 500).t).toHaveLength(500)
  })
})

it('distinguishes an observed zero from an entire gap of unequal steps', () => {
  const t = [start, start + HOUR]
  const hours = [1, 4]
  expect(totals({ t, hours, v: [null, null] })).toEqual({
    energy: null, peak: null, peakAt: null, low: null, mean: null, missingHours: 5,
  })
  expect(totals({ t, hours, v: [null, 0] })).toEqual({
    energy: 0, peak: 0, peakAt: t[1], low: 0, mean: 0, missingHours: 1,
  })
})
