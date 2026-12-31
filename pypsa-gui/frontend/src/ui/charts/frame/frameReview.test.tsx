// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { ChartFrameProps, GoalBarProps } from '../../contracts'
import { axisTicks } from './axisTicks'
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
  expect(container.querySelector('[data-y2-tick]:last-child')?.getAttribute('style')).toBe('top: 0%;')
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
  expect(within(screen.getByRole('table')).getByRole('row', { name: /1 Jan 05:45 GMT\+05:30 0/ })).toBeTruthy()
})

it('keeps off-chart marks in the legend and uses the plotted dash samples', () => {
  const { container } = render(<ChartFrame {...base} y={{ ...base.y, max: 100 }}
    series={[...base.series, { ...base.series[0], id: 'b', label: 'Example alternate' }]}
    marks={[{ axis: 'y', value: 120, label: 'Example grid limit' }, { axis: 'y', value: 60, label: 'Example threshold' }]} />)
  expect(screen.getByText('Example grid limit').parentElement?.textContent).toContain('120 MW')
  expect(screen.getByText('Example grid limit').parentElement?.textContent).toContain('Outside the chart')
  expect(container.querySelectorAll('[data-plot-mark]')).toHaveLength(1)
  const [, secondLine] = container.querySelectorAll('[data-series-path]')
  const legend = screen.getByText('Example alternate').closest('li')?.querySelector('path')
  expect(legend?.getAttribute('stroke-dasharray')).toBe(secondLine.getAttribute('stroke-dasharray'))
  expect(legend?.getAttribute('stroke-dasharray')).not.toBe(container.querySelector('[data-plot-mark]')?.getAttribute('stroke-dasharray'))
})

it('groups ticks while retaining original table values', async () => {
  render(<ChartFrame {...base} series={[{ ...base.series[0], points: [
    { x: 2026, y: 0.30000000000000004 }, { x: 2030, y: 1e-8 }, { x: 2050, y: 1_000_000 },
  ] }]} />)
  expect(screen.getByText('1,000,000')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
  const table = screen.getByRole('table')
  expect(within(table).getByRole('row', { name: 'Example base 2026 0.30000000000000004' })).toBeTruthy()
  expect(within(table).getByRole('row', { name: 'Example base 2030 0.00000001' })).toBeTruthy()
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
  expect((range?.compareDocumentPosition(estimate!) ?? 0) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('leaves a missed verdict to the caller even when the estimate is favourable', () => {
  const { container } = render(<GoalBar {...goal} after={{ ...goal.after, verdict: 'notReached', range: [1, 6] }} />)
  expect(screen.getByText('Not reached')).toBeTruthy()
  expect(container.querySelector('[data-conflict], [data-goal-pass]')).toBeNull()
})

it('keeps binary multiplication noise out of the tick values', () => {
  expect(axisTicks(0, 0.7, 5)).toEqual([0, 0.2, 0.4, 0.6, 0.8])
})

it.each([[33, 32.9, 'reached'], [0.02, 0.1, 'notReached']] as const)(
  'keeps a bar of %s against %s in the same physically inset plot as the marker',
  (threshold, value, verdict) => {
    const { container } = render(<GoalBar {...goal}
      goal={{ value: threshold, text: String(threshold) }}
      before={{ label: 'Example baseline', value: threshold > 1 ? 33 : 100,
        shown: { text: 'Baseline', unit: 'h' }, verdict: 'notReached' }}
      after={{ ...goal.after, value, verdict }} />)
    const row = [...container.querySelectorAll('[data-plot-track]')][1]
    const bar = row.querySelector<HTMLElement>('[data-goal-value]')!
    const line = row.querySelector<HTMLElement>('[data-goal-line]')!
    expect(row.classList.contains('inset-x-1')).toBe(true)
    expect(line.style.left).toBe(`${line.dataset.position}%`)
    const delta = Number.parseFloat(bar.style.width) - Number.parseFloat(line.style.left)
    expect(Math.sign(delta)).toBe(verdict === 'reached' ? -1 : 1)
  },
)

it('draws step, area and isolated-point geometry in the right y direction', () => {
  const { container } = render(<ChartFrame {...base} y={{ ...base.y, min: 0, max: 100 }} series={[
    { ...base.series[0], form: 'steps', points: [{ x: 2026, y: 75 }, { x: 2050, y: 50 }] },
    { id: 'b', label: 'Area', form: 'area', points: [{ x: 2026, y: 25 }, { x: 2050, y: 50 }] },
    { id: 'c', label: 'Isolated', points: [{ x: 2026, y: 25 }, { x: 2038, y: null }, { x: 2050, y: 75 }] },
  ]} />)
  const lines = [...container.querySelectorAll('[data-series-path]')]
  expect(lines.map(path => path.getAttribute('d'))).toEqual(['M0,25H100V50', 'M0,75L100,50L100,100H0Z', 'M0,75M100,25'])
  expect(lines[1].getAttribute('fill')).not.toBe('none')
  expect(container.querySelectorAll('[data-series-point]')).toHaveLength(2)
})

it('widens free axes for their limits and stacks signed parts from zero', () => {
  const { container } = render(<>
    <ChartFrame {...base} marks={[{ axis: 'y', label: 'Example limit', value: 180 }]} />
    <Bars label="Example diverging stack" empty="No data" mark={{ value: 12, label: 'Example reference' }}
      bars={[{ id: 'a', label: 'Example total', value: 4, shown: { text: '4' }, parts: [
        { id: 'draw', label: 'Example draw', value: -4, shown: { text: '-4' } },
        { id: 'supply', label: 'Example supply', value: 8, shown: { text: '8' } },
      ] }]} />
  </>)
  expect(container.querySelector('[data-plot-mark]')).toBeTruthy()
  expect(screen.getByText('200')).toBeTruthy()
  const parts = [...container.querySelectorAll<HTMLElement>('[data-bar-part]')]
  expect(parts.map(part => [part.style.left, part.style.width])).toEqual([['0%', '25%'], ['25%', '50%']])
  const mark = container.querySelector<HTMLElement>('[data-bar-mark]')!
  expect(mark.style.left).toBe('100%')
  expect(mark.parentElement).toBe(parts[0].parentElement)
})

it('includes an uncertainty bound beyond both estimates in the shared goal scale', () => {
  const { container } = render(<GoalBar {...goal}
    before={{ ...goal.after, value: 32.8, shown: { text: '32.8', unit: 'h' } }}
    after={{ ...goal.after, range: [1, 80] }} />)
  // The scale runs from zero to 80 h, so the goal at 4.4 h is 5.5% in both rows.
  for (const line of container.querySelectorAll<HTMLElement>('[data-goal-line]')) {
    expect(Number(line.dataset.position)).toBeCloseTo(5.5, 5)
  }
  const band = container.querySelector<HTMLElement>('[data-goal-range]')!
  expect(Number.parseFloat(band.style.left) + Number.parseFloat(band.style.width)).toBeCloseTo(100, 5)
})


it('distinguishes repeated local timestamps across a daylight-saving transition', async () => {
  render(<ChartFrame {...base} timeZone="America/New_York" x={{ type: 'time', label: 'Time' }}
    series={[{ ...base.series[0], points: points('2025-11-02T05:30:00Z', '2025-11-02T06:30:00Z') }]} />)
  await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
  const table = within(screen.getByRole('table'))
  expect(table.getByRole('row', { name: 'Example base 2 Nov 01:30 GMT-04:00 0' })).toBeTruthy()
  expect(table.getByRole('row', { name: 'Example base 2 Nov 01:30 GMT-05:00 104' })).toBeTruthy()
})

it('anchors a percent-of-peak scale at zero for positive minima and constant loads', () => {
  const load = { ...base, y2: { label: 'Share of peak', unit: '%', min: 0, max: 100 } }
  const { container, rerender } = render(<ChartFrame {...load}
    series={[{ ...base.series[0], points: [{ x: 2026, y: 12 }, { x: 2050, y: 104 }] }]} />)
  const path = () => container.querySelector('[data-series-path]')?.getAttribute('d')
  // 12 / 104 = 11.53846% from the bottom, or 88.46154% from the top.
  expect(Number(path()?.match(/^M0,([^L]+)/)?.[1])).toBeCloseTo(88.46154, 4)
  expect(path()).toMatch(/L100,0$/)
  rerender(<ChartFrame {...load}
    series={[{ ...base.series[0], points: [{ x: 2026, y: 104 }, { x: 2050, y: 104 }] }]} />)
  expect(path()).toBe('M0,0L100,0')
  expect(container.querySelector('[data-y2-tick]:last-child')?.textContent).toBe('100')
})

it('requires a fixed primary extent for a nonzero secondary minimum', () => {
  const y2 = { label: 'Share of peak', unit: '%', min: 30, max: 100 }
  const { container, rerender } = render(<ChartFrame {...base} y2={y2} />)
  expect(container.querySelector('[data-y2-tick]')).toBeNull()
  rerender(<ChartFrame {...base} y={{ ...base.y, min: 0, max: 104 }} y2={y2} />)
  expect(container.querySelector('[data-y2-tick]')?.textContent).toBe('30')
})

it('shows the exact quantities in the data table even when the ticks are rounded', async () => {
  render(<ChartFrame {...base} series={[{ ...base.series[0], points: [
    { x: 2026, y: 1_234_567 }, { x: 2030, y: 1_234_568 }, { x: 2040, y: 1e-8 },
  ] }]} />)
  await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
  const table = within(screen.getByRole('table'))
  expect(table.getByRole('row', { name: 'Example base 2026 1,234,567' })).toBeTruthy()
  expect(table.getByRole('row', { name: 'Example base 2030 1,234,568' })).toBeTruthy()
  expect(table.getByRole('row', { name: 'Example base 2040 0.00000001' })).toBeTruthy()
})

it('preserves signed primary observations when a secondary percent scale would clip them', () => {
  const { container } = render(<ChartFrame {...base} y2={{ label: 'Share of peak', unit: '%', min: 0, max: 100 }}
    series={[{ ...base.series[0], points: [{ x: 2026, y: -12 }, { x: 2050, y: 104 }] }]} />)
  expect(container.querySelector('[data-y2-tick]')).toBeNull()
  const low = Number(container.querySelector('[data-series-path]')?.getAttribute('d')?.match(/^M0,([^L]+)/)?.[1])
  expect(low).toBeGreaterThan(50)
  expect(low).toBeLessThanOrEqual(100)
})
