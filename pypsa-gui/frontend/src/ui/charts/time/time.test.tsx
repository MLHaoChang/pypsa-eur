// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { SeriesOverTimeProps } from '../../contracts'
import { SeriesOverTime } from './SeriesOverTime'
import { SmallCurve } from './SmallCurve'
import { prepareSeries, timeView } from './timeViews'

const start = '2024-01-01T00:00:00Z'
const raw = (values: readonly (number | null)[], overrides: Partial<SeriesOverTimeProps['series'][number]> = {}) => ({
  id: 'a', label: 'Example wind', start, stepMinutes: 60, values, ...overrides,
})
const props: SeriesOverTimeProps = {
  label: 'Example output', unit: 'MW', series: [raw([1, null, 3, 5])], timeZone: 'UTC',
  view: 'year', onView: vi.fn(), empty: 'No example values', sumUnit: 'MWh',
}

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

it('shows source figures, a stale reason, and a virtual table with the same numeric source', async () => {
  const user = userEvent.setup()
  render(<SeriesOverTime {...props} outOfDate="Example inputs changed" />)
  const frame = screen.getByRole('figure', { name: 'Example output Out of date Example inputs changed' })
  expect(within(frame).getByText('1 h')).toBeTruthy()
  expect(screen.queryByText('9 MWh')).toBeNull()
  await user.click(within(frame).getByRole('button', { name: 'Show data table' }))
  const data = screen.getByRole('table', { name: 'Example output' })
  expect(within(data).getByRole('row', { name: /2024-01-01.*Not calculated/ })).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Hide data table' }))
  expect(screen.queryByRole('table')).toBeNull()
})

it('refuses mixed units and reports a malformed duration without displaying a sum', () => {
  const { rerender } = render(<SeriesOverTime {...props}
    series={[raw([1]), raw([2], { id: 'b', unit: 'kW' })]} />)
  expect(screen.getByRole('alert').textContent).toMatch(/MW.*kW/)
  expect(screen.queryByText('1 MWh')).toBeNull()
  rerender(<SeriesOverTime {...props} series={[raw([1, 2], { hours: [1] })]} />)
  expect(screen.getByRole('alert').textContent).toContain('Example wind')
  expect(screen.queryByText('3 MWh')).toBeNull()
})

it('shows loading, honest empty text and retry while keeping earlier values', async () => {
  const retry = vi.fn()
  const { rerender } = render(<SeriesOverTime {...props} series={[]} loading />)
  expect(screen.getByRole('status').textContent).toContain('Loading chart')
  rerender(<SeriesOverTime {...props} series={[raw([null, null])]} />)
  expect(screen.getByText(props.empty)).toBeTruthy()
  expect(screen.queryByText('0 MW')).toBeNull()
  rerender(<SeriesOverTime {...props} error="Example could not refresh" onRetry={retry} />)
  expect(screen.getByRole('alert').textContent).toContain('Example could not refresh')
  expect(screen.getByText('5 MW')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(retry).toHaveBeenCalledOnce()
})

it('switches views from the tablist and asks for the neighbouring week', async () => {
  const onView = vi.fn()
  const onFrom = vi.fn()
  const user = userEvent.setup()
  const { rerender } = render(<SeriesOverTime {...props} onView={onView} onFrom={onFrom} />)
  const year = screen.getByRole('tab', { name: 'Year' })
  year.focus()
  await user.keyboard('{ArrowRight}')
  expect(onView).toHaveBeenCalledWith('week')
  rerender(<SeriesOverTime {...props} view="week" from="2024-01-01" onView={onView} onFrom={onFrom} />)
  await user.click(screen.getByRole('button', { name: 'Previous week' }))
  expect(onFrom).toHaveBeenCalledWith('2023-12-25')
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
