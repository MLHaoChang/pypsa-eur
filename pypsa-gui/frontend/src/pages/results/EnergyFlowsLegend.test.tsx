import { cloneElement, type ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { FlowSankeyChart, SeriesChart } from './EnergyFlowsTab'
import { sankeyData, seriesColour } from './energyFlows'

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
    const bands = [...document.querySelectorAll('.recharts-area-area')].slice(0, 4)
    expect(new Set(bands.map(b => b.getAttribute('fill-opacity'))).size).toBe(4)
  })
})

const row = (source: string, mwh: number) => ({ source, via: 'Direct', destination: 'IT load', mwh })

describe('the energy-flow diagram', () => {
  it('colours a carrier with no colour of its own as the Supply chart does, whatever the order of energy', () => {
    const supply = ['fuel cell', 'idle', 'waste']
    const nodes = sankeyData([row('waste', 500), row('fuel cell', 300), row('solar', 100)], supply).nodes
    for (const name of ['waste', 'fuel cell']) {
      expect(nodes.find(n => n.name === name)!.color).toBe(seriesColour('supply', name, supply.indexOf(name)))
    }
  })

  it('leaves no old link behind when new data holds two sources with equal energy', () => {
    const links = () => document.querySelectorAll('.ef-link').length
    const view = render(<FlowSankeyChart data={sankeyData([row('gas', 5), row('solar', 5)])} width={600} />)
    expect(links()).toBe(4)
    view.rerender(<FlowSankeyChart data={sankeyData([row('gas', 7), row('solar', 3)])} width={600} />)
    expect(links()).toBe(4)
  })
})
