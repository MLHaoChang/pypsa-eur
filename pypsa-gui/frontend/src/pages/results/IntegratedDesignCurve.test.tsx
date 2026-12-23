// Cost against reliability prints and draws what the backend says; which design is beaten is not decided here.
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import examples from './__fixtures__/integratedDesign.json'
import type { DesignCurve, IntegratedDesign } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'
import { IntegratedDesignCurve, axisOf, dotsOf } from './IntegratedDesignCurve'

const all = examples as unknown as Record<string, IntegratedDesign>
const curve = (name: string) => all[name].answer!.curve!
const show = (c: DesignCurve, current = true) => render(<IntegratedDesignCurve curve={c} current={current} />)
const rows = () => [...screen.getByTestId('design-curve-table').querySelectorAll('tbody tr')]
const cells = (row: Element) => [...row.children].map(c => c.textContent)

beforeEach(() => useUIStore.setState({ uiMode: 'guided' }))
afterEach(cleanup)

describe('IntegratedDesignCurve', () => {
  it.each(Object.keys(all).filter(k => all[k].answer?.curve))('lists every design of the backend: %s', name => {
    const c = curve(name)
    useUIStore.setState({ uiMode: 'expert' })
    const { container } = show(c)
    expect(rows()).toHaveLength(c.sets.length)
    for (const x of [c.count, ...c.notes, c.goals.rows[0].more]) expect(container.textContent).toContain(x)
    c.sets.forEach((s, i) => {
      const p = c.goals.rows[0].points[i]
      for (const x of [s.name, s.tag, s.cost, s.breaks, p.value, p.range, p.word]) expect(rows()[i].textContent).toContain(x)
    })
    expect(container.textContent).not.toMatch(/undefined|null|NaN|\[object/)
  })

  it('opens the table on request, and at once for the expert', () => {
    show(curve('curve'))
    expect(screen.queryByTestId('design-curve-table')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Show as table' }))
    expect(cells(rows()[3])).toEqual(['Gas engine', '€ 6.2 m', '2.2', '1.9 to 2.6', 'reached', '“Island limits”'])
    fireEvent.click(screen.getByRole('button', { name: 'Hide table' }))
    expect(screen.queryByTestId('design-curve-table')).toBeNull()
    cleanup()
    useUIStore.setState({ uiMode: 'expert' })
    show(curve('curve'))
    expect(rows()).toHaveLength(9)
  })

  it('explains only the marks that are on the chart', () => {
    show(curve('curve'))
    expect(screen.getByTestId('design-curve-key').textContent).toBe(
      'This designother designshollow: another design costs no more and is at least as reliablebreaks a rule of the projectwhiskers: the range of the figure')
    cleanup()
    show(curve('no_price'))
    const key = screen.getByTestId('design-curve-key').textContent
    expect(key).toContain('costs more than drawn: a price is missing')
    expect(key).not.toContain('breaks a rule')
  })

  it('draws no design without a figure, and says so when too few are left', () => {
    const c = structuredClone(curve('not_judged'))
    expect(dotsOf(c.sets, c.goals.rows[0])).toHaveLength(5)
    const nothing = { at: null, low: null, high: null }
    c.goals.rows[0].points = c.goals.rows[0].points.map(p => ({ ...p, ...nothing }))
    show(c)
    expect(screen.queryByTestId('design-curve-chart')).toBeNull()
    expect(screen.getByText(/Too few designs have a figure/)).toBeTruthy()
  })

  it('shows one goal at a time', () => {
    const c = curve('long_name')
    show(c)
    const [first, second] = c.goals.rows
    const button = (name: string) => screen.getByRole('button', { name })
    expect(screen.getByTestId('design-curve-chart').getAttribute('aria-label')).toContain(first.axis)
    expect(button(first.name).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(button(second.name))
    expect(screen.getByTestId('design-curve-chart').getAttribute('aria-label')).toContain(second.axis)
    expect(button(first.name).getAttribute('aria-pressed')).toBe('false')
  })

  it('names the worst period of a design with periods, and is grey when out of date', () => {
    const c = structuredClone(curve('curve'))
    c.goals.rows[0].points.forEach(p => { p.period = '2030' })
    useUIStore.setState({ uiMode: 'expert' })
    show(c, false)
    expect(cells(rows()[0])[4]).toBe('2030')
    expect(screen.getByTestId('design-curve-table').className).toContain('text-muted')
  })

  it('has an axis that holds every value', () => {
    const { domain, ticks } = axisOf([0, 10.2])
    expect(ticks).toEqual([0, 2, 4, 6, 8, 10])
    expect(domain[0]).toBeLessThan(0)
    expect(domain[1]).toBeGreaterThan(10.2)
    expect(Math.max(...axisOf([98.2, 99.99], 100).ticks)).toBeLessThanOrEqual(100)
    expect(axisOf([5, 5]).domain[0]).toBeLessThan(5)
  })
})
