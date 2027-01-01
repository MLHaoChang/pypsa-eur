// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { SeriesOverTimeProps } from '../../contracts'
import { SeriesOverTime } from './SeriesOverTime'

const start = '2024-01-01T00:00:00Z'
const raw = (values: readonly (number | null)[], overrides: Partial<SeriesOverTimeProps['series'][number]> = {}) => ({
  id: 'a', label: 'Example wind', start, stepMinutes: 60, values, ...overrides,
})
const props: SeriesOverTimeProps = {
  label: 'Example output', unit: 'MW', series: [raw([1, null, 3, 5])], timeZone: 'UTC',
  view: 'year', onView: vi.fn(), empty: 'No example values', sumUnit: 'MWh',
}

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

it.each(['year', 'week', 'day', 'sorted'] as const)('keeps all-missing %s series empty', (view) => {
  render(<SeriesOverTime {...props} view={view} series={[raw([null, null])]} />)
  expect(screen.getByText(props.empty)).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Show data table' })).toBeNull()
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


it('uses an explicitly shared per-series unit', () => {
  render(<SeriesOverTime {...props} series={[raw([2, 7], { unit: 'kW' })]} />)
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByText('7 kW')).toBeTruthy()
  expect(screen.queryByText('9 MWh')).toBeNull()
  expect(screen.queryByText('Sum')).toBeNull()
})

it('uses a dedicated limit dash and keeps the number in the keyboard-reachable legend', () => {
  render(<SeriesOverTime {...props} series={[raw([1, 3]), raw([2, 4], { id: 'b', label: 'Example solar' })]}
    marks={[{ value: 5, label: 'Example limit' }]} />)
  const legend = screen.getByRole('list', { name: 'Series legend' })
  const limit = within(legend).getByText('Example limit').closest('li')!
  const second = within(legend).getByText('Example solar').closest('li')!
  expect(legend.tabIndex).toBe(0)
  expect(within(limit).getByText('5 MW')).toBeTruthy()
  expect(limit.querySelector('path')?.getAttribute('stroke-dasharray'))
    .not.toBe(second.querySelector('path')?.getAttribute('stroke-dasharray'))
})

it('navigates locally with an initial week or with an optional observer callback', async () => {
  const onFrom = vi.fn()
  const { rerender } = render(<SeriesOverTime {...props} view="week" from="2024-01-01" />)
  await userEvent.click(screen.getByRole('button', { name: 'Next week' }))
  expect(screen.getByText('2024-01-08 – 2024-01-14')).toBeTruthy()
  rerender(<SeriesOverTime {...props} view="week" onFrom={onFrom} />)
  await userEvent.click(screen.getByRole('button', { name: 'Previous week' }))
  expect(onFrom).toHaveBeenCalledExactlyOnceWith('2023-12-25')
  expect(screen.getByText('2023-12-25 – 2023-12-31')).toBeTruthy()
})

it.each(['week', 'day'] as const)('labels the full-series figures below the %s view', (view) => {
  const values = [1, 1, 1, 1, 1, 1, 1, 9]
  render(<SeriesOverTime {...props} view={view} from="2024-01-01"
    series={[raw(values, { stepMinutes: 1440 })]} />)
  const chart = screen.getByRole('figure', { name: 'Example output' })
  expect(within(chart).getByText('Whole series')).toBeTruthy()
  expect(within(chart).getByText('384 MWh')).toBeTruthy()
})

it.each(['year', 'sorted'] as const)('does not add the partial-view caption below the %s view', (view) => {
  render(<SeriesOverTime {...props} view={view} />)
  expect(screen.queryByText('Whole series')).toBeNull()
})
