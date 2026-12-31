// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { BarValue, ChartFrameProps, GoalBarProps } from '../../contracts'
import { axisTicks } from './axisTicks'
import { Bars } from './Bars'
import { ChartFrame } from './ChartFrame'
import { GoalBar } from './GoalBar'

const shown = (text: string | null) => ({ text, unit: 'h/yr' })
const goal: GoalBarProps = {
  label: 'Example reliability',
  goal: { value: 4.4, text: '4.4 h/yr' },
  better: 'lower',
  before: { label: 'Example before', value: 32.8, shown: shown('32.8'), verdict: 'notReached' },
  after: { label: 'Example after', value: 2.7, shown: shown('2.7'), verdict: 'reached' },
}

describe('axis ticks', () => {
  it('covers the domain with zero and round steps', () => {
    expect(axisTicks(0, 32.8, 5)).toEqual([0, 10, 20, 30, 40])
    expect(axisTicks(-0.45, 0.45, 5)).toEqual([-0.5, -0.25, 0, 0.25, 0.5])
  })

  it('keeps zero when no finite round step fits the range', () => {
    expect(axisTicks(-Number.MIN_VALUE, 2 * Number.MIN_VALUE, 10))
      .toEqual([-Number.MIN_VALUE, 0, 2 * Number.MIN_VALUE])
    expect(axisTicks(-Number.MAX_VALUE, Number.MAX_VALUE, 2))
      .toEqual([-Number.MAX_VALUE, 0, Number.MAX_VALUE])
  })

  it('handles equal endpoints, rejects nonfinite endpoints and covers extreme finite domains', () => {
    expect(axisTicks(7, 7, 5)).toContain(7)
    expect(axisTicks(0, 0, 5)).toContain(0)
    expect(axisTicks(NaN, 5, 5)).toEqual([])
    expect(axisTicks(5, Infinity, 5)).toEqual([])
    const extreme = axisTicks(-Number.MAX_VALUE, Number.MAX_VALUE, 5)
    expect(extreme.every(Number.isFinite)).toBe(true)
    expect(extreme.at(0)).toBe(-Number.MAX_VALUE)
    expect(extreme.at(-1)).toBe(Number.MAX_VALUE)
  })
})

describe('goal bar', () => {
  it('uses one scale for both rows and preserves the caller verdict', () => {
    const { container } = render(<GoalBar {...goal} />)
    const lines = [...container.querySelectorAll<HTMLElement>('[data-goal-line]')]
    expect(lines).toHaveLength(2)
    // 4.4 h/yr / 32.8 h/yr = 0.134146… of either row's width.
    for (const line of lines) expect(Number(line.dataset.position)).toBeCloseTo(13.4146, 3)
    expect(screen.getByText('Not reached')).toBeTruthy()
    expect(screen.getByText('Reached')).toBeTruthy()
    expect(container.querySelectorAll('[data-goal-pass]')).toHaveLength(1)
  })

  it.each([
    ['notReached', 'Not reached'],
    ['notDecided', 'Not decided'],
    ['noGoal', 'No goal'],
  ] as const)('keeps %s even at a favourable number', (verdict, word) => {
    const { container } = render(<GoalBar {...goal} before={undefined}
      goal={verdict === 'noGoal' ? null : goal.goal}
      after={{ ...goal.after, verdict, range: verdict === 'notDecided' ? [1, 6] : undefined }} />)
    expect(screen.getByText(word)).toBeTruthy()
    expect(container.querySelector('[data-goal-pass], [data-goal-tick]')).toBeNull()
    if (verdict === 'notDecided') {
      expect(container.querySelector('[data-goal-range]')).toBeTruthy()
      expect(screen.getByText('1–6 h/yr')).toBeTruthy()
    }
  })

  it('honours higher-is-better, flags conflicts and suppresses pass colour and a tick', () => {
    const { container, rerender } = render(<GoalBar {...goal} before={undefined} better="higher"
      after={{ ...goal.after, value: 5.2, shown: shown('5.2') }} />)
    expect(container.querySelector('[data-goal-pass]')).toBeTruthy()
    expect(container.querySelector('[data-conflict]')).toBeNull()
    rerender(<GoalBar {...goal} before={undefined} better="higher" />)
    expect(container.querySelector('[data-conflict]')).toBeTruthy()
    expect(container.querySelector('[data-goal-pass], [data-goal-tick]')).toBeNull()
    expect(screen.getByText('2.7 h/yr')).toBeTruthy()
    expect(screen.getByText('Verdict conflicts with the figures')).toBeTruthy()
    rerender(<GoalBar {...goal} before={undefined} better={undefined} />)
    expect(container.querySelector('[data-conflict]')).toBeNull()
    expect(container.querySelector('[data-goal-pass]')).toBeTruthy()
    rerender(<GoalBar {...goal} before={undefined} after={{ ...goal.after, range: [1, 6] }} />)
    expect(container.querySelector('[data-conflict]')).toBeNull()
  })

  it('flags a lower-is-better reached verdict only above the limit', () => {
    const warning = 'Verdict conflicts with the figures'
    const { container, rerender } = render(<GoalBar {...goal} before={undefined}
      after={{ ...goal.after, value: 4.4, shown: shown('4.4') }} />)
    expect(screen.queryByText(warning)).toBeNull()
    expect(container.querySelector('[data-goal-pass]')).toBeTruthy()
    expect(container.querySelector('[data-goal-tick]')).toBeTruthy()

    // 0.01 h/yr above the limit makes the same caller verdict contradictory.
    rerender(<GoalBar {...goal} before={undefined}
      after={{ ...goal.after, value: 4.41, shown: shown('4.41') }} />)
    expect(screen.getByText('4.41 h/yr')).toBeTruthy()
    expect(screen.getByText(warning)).toBeTruthy()
    expect(container.querySelector('[data-conflict]')).toBeTruthy()
    expect(container.querySelector('[data-goal-pass], [data-goal-tick]')).toBeNull()
  })

  it('draws a real zero separately from a missing estimate', () => {
    const { container } = render(<GoalBar {...goal}
      before={{ ...goal.before!, value: null, shown: shown(null), verdict: 'notDecided' }}
      after={{ ...goal.after, value: 0, shown: shown('0.0') }} />)
    expect(screen.getByText('Not calculated')).toBeTruthy()
    expect(screen.getByText('0.0 h/yr')).toBeTruthy()
    const values = container.querySelectorAll<HTMLElement>('[data-goal-value]')
    expect(values).toHaveLength(1)
    expect(values[0].style.width).toBe('0%')
  })

  it('names stale figures and removes the pass treatment', () => {
    const { container } = render(<GoalBar {...goal} outOfDate="Inputs changed" />)
    const figure = screen.getByRole('figure', { name: 'Example reliability Out of date Inputs changed' })
    expect(within(figure).getByText('2.7 h/yr')).toBeTruthy()
    expect(container.querySelector('[data-goal-pass], [data-goal-tick]')).toBeNull()
  })
})

const bar = (label: string, value: number | null): BarValue => ({
  id: label, label, value, shown: shown(value === null ? null : String(value)),
})

describe('bars', () => {
  it('shares a zero baseline and distinguishes negative, zero and missing', () => {
    const { container } = render(<Bars label="Example battery" empty="No readings"
      bars={[bar('Example charge', -5), bar('Example discharge', 15), bar('Example none', null), bar('Example idle', 0)]}
      mark={{ value: 5, label: 'Example base' }} />)
    const widths = [...container.querySelectorAll<HTMLElement>('[data-bar-value]')].map(el => el.style.width)
    expect(widths).toEqual(['25%', '75%', '0%'])
    expect([...container.querySelectorAll<HTMLElement>('[data-zero-line]')].map(el => el.style.left))
      .toEqual(['25%', '25%', '25%'])
    expect(screen.getByText('Not calculated')).toBeTruthy()
    expect(screen.getByText('0 h/yr')).toBeTruthy()
    expect(screen.getByText('Example base')).toBeTruthy()
  })

  it('shows stacked parts in the same units and lets the reader open a row', async () => {
    const onOpen = vi.fn()
    const parts = [
      { ...bar('Example grid', 3), value: 3, carrier: 'grid' },
      { ...bar('Example wind', 7), value: 7, carrier: 'wind' },
    ]
    const { container } = render(<Bars label="Example supply" empty="No readings"
      bars={[{ ...bar('Example total', 10), parts, onOpen }, bar('Example other', 20)]} />)
    expect([...container.querySelectorAll<HTMLElement>('[data-bar-part]')].map(el => el.style.width))
      .toEqual(['15%', '35%'])
    expect(screen.getByText('3 h/yr')).toBeTruthy()
    expect(screen.getByText('7 h/yr')).toBeTruthy()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(onOpen).toHaveBeenCalledOnce()
  })
})

const frame: ChartFrameProps = {
  title: 'Example demand', summary: 'Example demand at three planning stages',
  x: { label: 'Planning year', type: 'year' },
  y: { label: 'Demand', unit: 'MW' }, period: '2030–2040', empty: 'No readings',
  series: [{ id: 'demand', label: 'Example forecast', points: [{ x: 2030, y: 12.75 }, { x: 2035, y: null }, { x: 2040, y: 15 }] }],
}

describe('chart frame', () => {
  it('exposes the figure and its keyboard-toggleable table from the same series', async () => {
    const { container } = render(<ChartFrame {...frame} />)
    const figure = screen.getByRole('figure', { name: frame.title })
    expect(within(figure).getByText('Demand (MW)')).toBeTruthy()
    expect(within(figure).getByText('2030–2040')).toBeTruthy()
    expect(container.querySelector('[data-series-path]')?.getAttribute('d')?.match(/M/g)).toHaveLength(2)
    const button = within(figure).getByRole('button', { name: 'Show data table' })
    await userEvent.tab()
    expect(document.activeElement).toBe(button)
    await userEvent.keyboard('{Enter}')
    expect(button.getAttribute('aria-expanded')).toBe('true')
    const table = within(figure).getByRole('table', { name: 'Example demand' })
    expect(within(table).getByRole('row', { name: 'Example forecast 2030 12.75' })).toBeTruthy()
    expect(within(table).getByRole('row', { name: 'Example forecast 2035 Not calculated' })).toBeTruthy()
    expect(within(table).getByRole('row', { name: 'Example forecast 2040 15' })).toBeTruthy()
    await userEvent.keyboard(' ')
    expect(within(figure).queryByRole('table')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it('aligns ticks and keeps clipped source values in the table', async () => {
    const { container } = render(<ChartFrame {...frame} x={{ ...frame.x, min: 2031, max: 2041 }} />)
    const tick = screen.getByText('2035') as HTMLElement
    // 2035 sits four years into the ten-year plotting window.
    expect(tick.style.left).toBe('40%')
    expect(container.querySelector('[data-series-path]')?.getAttribute('d')).toMatch(/^M-10,/)
    await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
    expect(screen.getByRole('row', { name: 'Example forecast 2030 12.75' })).toBeTruthy()
  })

  it('supports a replacement drawing, controls, a delegated table, and stale status', async () => {
    const onOpenTable = vi.fn()
    const { container } = render(<ChartFrame {...frame} onOpenTable={onOpenTable}
      outOfDate="Inputs changed" controls={<button type="button">Example controls</button>}>
      <p>Example drawing</p>
    </ChartFrame>)
    const figure = screen.getByRole('figure', { name: 'Example demand Out of date Inputs changed' })
    expect(within(figure).getByText('Example drawing')).toBeTruthy()
    expect(within(figure).getByRole('button', { name: 'Example controls' })).toBeTruthy()
    expect(container.querySelector('[data-series-path]')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Show data table' }))
    expect(onOpenTable).toHaveBeenCalledOnce()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('keeps older curves on error, makes retry actionable, and takes error ahead of empty', async () => {
    const onRetry = vi.fn()
    const { container, rerender } = render(<ChartFrame {...frame} error="Read failed" onRetry={onRetry} />)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Read failed')
    const plot = container.querySelector('[data-series-path]')!
    expect(alert.compareDocumentPosition(plot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    await userEvent.click(within(alert).getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledOnce()
    rerender(<ChartFrame {...frame} series={[]} error="Read failed" onRetry={onRetry} />)
    expect(screen.getByRole('alert').textContent).toContain('Read failed')
    expect(screen.queryByText('No readings')).toBeNull()
    expect(container.querySelector('[data-series-path]')).toBeNull()
    rerender(<ChartFrame {...frame} series={[]} />)
    expect(screen.getByText('No readings')).toBeTruthy()
    rerender(<ChartFrame {...frame} series={[]} loading />)
    expect(screen.getByRole('status').textContent).toBe('Loading chart')
    expect(screen.queryByText('No readings')).toBeNull()
  })
})
