import { cloneElement, type ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { SeriesChart } from './EnergyFlowsTab'

// jsdom has no size, so the chart is given one here to draw its legend.
vi.mock('recharts', async importOriginal => ({
  ...await importOriginal<typeof import('recharts')>(),
  ResponsiveContainer: ({ children }: { children: ReactElement<{ width: number; height: number }> }) => cloneElement(children, { width: 600, height: 300 }),
}))

describe('the legend under Supply and Demand by carrier', () => {
  it('tells loads of one colour apart by the fill of their marks, dashed once the strengths repeat', () => {
    const series = Object.fromEntries(['A', 'B', 'C', 'D', 'E'].map(k => [k, [1, 2]]))
    render(<SeriesChart title="Demand" series={series} index={['2030-07-01T00:00', '2030-07-01T01:00']} />)
    const marks = [...screen.getByTestId('ef-legend-demand').querySelectorAll('rect')]
    expect(new Set(marks.map(m => m.getAttribute('fill'))).size).toBe(1)
    expect(new Set(marks.slice(0, 4).map(m => m.getAttribute('fill-opacity'))).size).toBe(4)
    expect(marks.map(m => m.getAttribute('stroke-dasharray'))).toEqual([null, null, null, null, '4 3'])
  })
})
