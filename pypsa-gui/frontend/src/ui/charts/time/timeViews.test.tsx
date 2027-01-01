// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render } from '@testing-library/react'
import { expect, it } from 'vitest'
import type { SeriesOverTimeProps } from '../../contracts'
import { SmallCurve } from './SmallCurve'
import { prepareSeries, timeView } from './timeViews'

const start = '2024-01-01T00:00:00Z'
const raw = (values: readonly (number | null)[], overrides: Partial<SeriesOverTimeProps['series'][number]> = {}) => ({
  id: 'a', label: 'Example wind', start, stepMinutes: 60, values, ...overrides,
})

it('preserves an isolated peak when it reduces a leap year and when it draws the small curve', () => {
  const values = Array<number>(8784).fill(10)
  values[4321] = 100
  const source = prepareSeries(raw(values))
  const chart = timeView(source, 'year', 80)
  expect(chart.points.length).toBeLessThanOrEqual(80)
  expect(chart.points.some(point => point.band?.[1] === 100)).toBe(true)
  expect(source.figures.peak).toBe(100)
  expect(source.figures.peakAt).toBe(Date.parse('2024-06-29T01:00:00Z'))
  expect(source.end - source.data.t[0]).toBe(8784 * 3_600_000)
  const { container } = render(<SmallCurve label="Example leap-year weather" values={values} />)
  expect(container.querySelector('[data-small-peak="100"]')).toBeTruthy()
  expect(container.querySelectorAll('[data-small-point]').length).toBeLessThanOrEqual(60)
})

it('uses actual hours for weighted totals and percentage of observed hours', () => {
  const source = prepareSeries(raw([1, 3, 5, 7], { hours: [1, 1, 2, 4] }))
  // In MWh: 1×1 + 3×1 + 5×2 + 7×4 = 42. The value 7 occupies the first four of eight hours.
  expect(source.figures.energy).toBe(42)
  expect(source.figures.mean).toBe(5.25)
  expect(timeView(source, 'sorted', 120).points.find(p => p.x === 50)?.y).toBe(7)
  expect(timeView(source, 'sorted', 120).points.find(p => p.x === 51)?.y).toBe(5)
  expect(source.data.t.map(time => (time - Date.parse(start)) / 3_600_000)).toEqual([0, 1, 2, 4])
})

it('uses the actual step endpoints and clips samples at the Monday crossing the year', () => {
  const source = prepareSeries(raw([2, 4, 6], { start: '2023-12-31T23:30:00Z', hours: [0.25, 1, 168] }))
  const view = timeView(source, 'week', 120, '2024-01-01')
  expect(view.points.map(p => [new Date(p.x).toISOString(), p.y])).toEqual([
    ['2024-01-01T00:00:00.000Z', 4],
    ['2024-01-01T00:45:00.000Z', 6],
    ['2024-01-08T00:00:00.000Z', 6],
  ])
  expect(view.bounds).toEqual([Date.parse(start), Date.parse('2024-01-08T00:00:00Z')])
})

it('preserves gaps in each view and omits the incomplete sum', () => {
  const source = prepareSeries(raw([10, null, 20, 10]))
  expect(timeView(source, 'year', 2).points[0]).toMatchObject({ y: null, band: [10, 10] })
  expect(timeView(source, 'week', 120).points[1].y).toBeNull()
  expect(timeView(source, 'day', 120).points[1].y).toBeNull()
  const sorted = timeView(source, 'sorted', 120).points
  expect(sorted.at(-1)).toMatchObject({ x: 100, y: null })
  expect(sorted.find(p => p.x === 75)?.y).toBe(10)
  expect(source.figures.missingHours).toBe(1)
  expect(source.sum).toBeNull()
})

it('bins an average day by month and separately by weekday and weekend', () => {
  const source = prepareSeries(raw([4, 10, 13, 22], {
    start: '2024-01-05T00:00:00Z', hours: [24, 24, 24, 24],
  }))
  // Fri and Mon average (4 + 22) / 2 = 13; Sat and Sun (10 + 13) / 2 = 11.5.
  expect(timeView(source, 'day', 120, undefined, 'weekday').points[0].y).toBe(13)
  expect(timeView(source, 'day', 120, undefined, 'weekend').points[0].y).toBe(11.5)
  expect(timeView(source, 'day', 120, undefined, '2024-01').points[0].y).toBe(12.25)
})

it('prepares all views of five full-year series within the test time budget', () => {
  const full = Array.from({ length: 5 }, (_, index) => prepareSeries(raw(
    Array.from({ length: 8760 }, (_, hour) => hour % 24 + index), { id: String(index) },
  )))
  const t = performance.now()
  for (const view of ['year', 'week', 'day', 'sorted'] as const) {
    expect(full.map(source => timeView(source, view, 400))).toHaveLength(5)
  }
  expect((performance.now() - t) / 4).toBeLessThan(1500)
})

it('shows the selected UTC day at its actual sub-hour timestamps', () => {
  const source = prepareSeries(raw([2, 4, 6], { hours: [0.25, 0.5, 1] }))
  const trace = timeView(source, 'day', 80, '2024-01-01')
  expect(trace.points).toEqual([{ x: 0, y: 2 }, { x: 0.25, y: 4 }, { x: 0.75, y: 6 }, { x: 1.75, y: 6 }])
  expect(trace.rows.hours).toEqual([0.25, 0.5, 1])
  expect(trace.bounds).toEqual([0, 24])
})

it('places quarter-hour and hourly readings on the same actual time scale', () => {
  const quarter = prepareSeries(raw([4, 4, 4, 4], { stepMinutes: 15 }))
  const hour = prepareSeries(raw([4]))
  const first = Date.parse(start)
  expect(quarter.data.t.map(t => (t - first) / 60_000)).toEqual([0, 15, 30, 45])
  expect(hour.end).toBe(quarter.end)
  expect(quarter.sum).toBe(4)
  expect(hour.sum).toBe(4)
})
