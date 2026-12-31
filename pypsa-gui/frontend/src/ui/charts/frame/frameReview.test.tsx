// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { ChartFrameProps, GoalBarProps } from '../../contracts'
import { Bars } from './Bars'
import { ChartFrame } from './ChartFrame'
import { GoalBar } from './GoalBar'

const base: ChartFrameProps = {
  title: 'Example output', summary: 'Example forecast', empty: 'No example values',
  x: { type: 'year', label: 'Year' }, y: { label: 'Load', unit: 'MW' },
  series: [{ id: 'a', label: 'Example base', points: [{ x: 2026, y: 0 }, { x: 2050, y: 104 }] }],
}
const points = (a: string, b: string) => [{ x: Date.parse(a), y: 0 }, { x: Date.parse(b), y: 104 }]
const goal: GoalBarProps = {
  label: 'Example goal', better: 'lower', goal: { value: 4.4, text: '4.4 h' },
  after: { label: 'Example result', value: 2.7, shown: { text: '2.7', unit: 'h' }, verdict: 'notDecided' },
}

it('aligns a secondary scale with the actual primary range', () => {
  const { container } = render(<ChartFrame {...base} y2={{ label: 'Share', unit: '%', min: 0, max: 100 }} />)
  expect(container.querySelector('[data-series-path]')?.getAttribute('d')).toBe('M0,100L100,0')
  expect(screen.getByText('104').getAttribute('style')).toBe('top: 0%;')
  expect(screen.getByText('100').getAttribute('style')).toBe('top: 0%;')
})

it('limits a year axis to the data extent and labels whole years', () => {
  const { container } = render(<ChartFrame {...base} />)
  expect(container.querySelector('[data-series-path]')?.getAttribute('d')).toMatch(/^M0,.*L100,/)
  expect(screen.queryByText('2020')).toBeNull()
  expect(screen.getByText('2026')).toBeTruthy()
  expect(screen.getByText('2050')).toBeTruthy()
})

it('uses calendar ticks and readable table timestamps in the named zone', async () => {
  const { container, rerender } = render(<ChartFrame {...base} x={{ type: 'time', label: 'Time' }}
    series={[{ ...base.series[0], points: points('2030-01-01', '2030-12-31') }]} />)
  const ticks = [...container.querySelectorAll('[data-x-tick]')]
  expect(ticks.length).toBeGreaterThan(3)
  expect(ticks.every(tick => /^1 [A-Z][a-z]{2} 00:00$/.test(tick.textContent ?? ''))).toBe(true)
  expect(container.querySelector('[data-series-path]')?.getAttribute('d')).toMatch(/^M0,.*L100,/)
  expect(screen.getByText('Time (UTC)')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
  expect(within(screen.getByRole('table')).getByRole('row', { name: /1 Jan 00:00 0/ })).toBeTruthy()
  rerender(<ChartFrame {...base} timeZone="Asia/Kolkata" x={{ type: 'time', label: 'Time' }}
    series={[{ ...base.series[0], points: points('2030-01-01T00:15:00Z', '2030-01-01T17:15:00Z') }]} />)
  expect(screen.getAllByText('Time (Asia/Kolkata)')).toHaveLength(2)
  expect([...container.querySelectorAll('[data-x-tick]')].every(tick => /:00$/.test(tick.textContent ?? ''))).toBe(true)
  expect(within(screen.getByRole('table')).getByRole('row', { name: /1 Jan 05:45 0/ })).toBeTruthy()
})

it('keeps off-chart marks in the legend and uses the plotted dash samples', () => {
  const { container } = render(<ChartFrame {...base} y={{ ...base.y, max: 100 }}
    series={[...base.series, { ...base.series[0], id: 'b', label: 'Example alternate' }]}
    marks={[{ axis: 'y', value: 120, label: 'Example grid limit' }, { axis: 'y', value: 60, label: 'Example threshold' }]} />)
  expect(screen.getByText('Example grid limit').parentElement?.textContent).toContain('120 MW')
  expect(screen.getByText('Example grid limit').parentElement?.textContent).toContain('Outside the chart')
  expect(container.querySelectorAll('[data-plot-mark]')).toHaveLength(1)
  const [, secondLine] = container.querySelectorAll('[data-series-path]')
  const legend = screen.getByText('Example alternate').parentElement?.querySelector('path')
  expect(legend?.getAttribute('stroke-dasharray')).toBe(secondLine.getAttribute('stroke-dasharray'))
  expect(legend?.getAttribute('stroke-dasharray')).not.toBe(container.querySelector('[data-plot-mark]')?.getAttribute('stroke-dasharray'))
})

it('rounds and groups measured values without zeroing a nonzero reading', async () => {
  render(<ChartFrame {...base} series={[{ ...base.series[0], points: [
    { x: 2026, y: 0.30000000000000004 }, { x: 2030, y: 1e-8 }, { x: 2050, y: 1_000_000 },
  ] }]} />)
  expect(screen.getByText('1,000,000')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
  const table = screen.getByRole('table')
  expect(within(table).getByRole('row', { name: 'Example base 2026 0.3' })).toBeTruthy()
  expect(within(table).getByRole('row', { name: 'Example base 2030 1E-8' })).toBeTruthy()
  expect(within(table).getByRole('row', { name: 'Example base 2050 1,000,000' })).toBeTruthy()
})

it('keeps caller words for zero and missing values', () => {
  const { container } = render(<Bars label="Example bar" empty="No data" bars={[
    { id: 'a', label: 'Example zero', value: 0, shown: { text: '0.00', unit: 'MW' } },
    { id: 'b', label: 'Example missing', value: null, shown: { text: null, missing: 'notEntered' } },
    { id: 'c', label: 'Example remarks', value: null, shown: { text: 'Awaiting telemetry' } },
  ]} />)
  expect(screen.getByText('0.00 MW')).toBeTruthy()
  expect(screen.getByText('Not entered')).toBeTruthy()
  expect(screen.getByText('Awaiting telemetry')).toBeTruthy()
  expect(container.querySelectorAll('[data-bar-value]')).toHaveLength(1)
})

it('keeps the estimate above the uncertainty band and uses clear signed range wording', () => {
  const { container } = render(<GoalBar {...goal} after={{ ...goal.after, range: [-5.123456789, -3.123456789] }} />)
  expect(screen.getByText('−5.12346 to −3.12346 h')).toBeTruthy()
  const estimate = container.querySelector('[data-goal-estimate]')
  const range = container.querySelector('[data-goal-range]')
  expect(estimate).toBeTruthy()
  expect(range?.compareDocumentPosition(estimate!) && Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('leaves a missed verdict to the caller even when the estimate is favourable', () => {
  const { container } = render(<GoalBar {...goal} after={{ ...goal.after, verdict: 'notReached', range: [1, 6] }} />)
  expect(screen.getByText('Not reached')).toBeTruthy()
  expect(container.querySelector('[data-conflict], [data-goal-pass]')).toBeNull()
})
