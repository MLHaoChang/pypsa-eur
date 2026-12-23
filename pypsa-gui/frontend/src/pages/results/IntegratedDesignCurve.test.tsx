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
    for (const x of [c.count, ...c.notes, c.goals.rows[0].better, c.goals.rows[0].left_out]) expect(container.textContent).toContain(x)
    c.sets.forEach((s, i) => {
      const p = c.goals.rows[0].points[i]
      for (const x of [s.name, s.tag, s.cost, s.rules, p.value, p.range, p.word]) expect(rows()[i].textContent).toContain(x)
    })
    expect(container.textContent).not.toMatch(/undefined|null|NaN|\[object/)
  })

  it('opens the table on request, and at once for the expert', () => {
    show(curve('curve'))
    expect(screen.queryByTestId('design-curve-table')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Show as table' }))
    expect(cells(rows()[3])).toEqual(['Gas engine', '€ 6.2 m', '2.2', '1.9 to 2.6', 'reached', 'breaks “Island limits”'])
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
      'This designother designshollow: another design is cheaper or more reliable, and no worse in the otherbreaks a rule of the projectwhiskers: the range of the figure')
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

  it('leaves out what has no cost, and marks a figure that can be worse', () => {
    const c = structuredClone(curve('curve'))
    c.sets[1].amount = null
    c.goals.rows[0].points[2].open = true
    expect(dotsOf(c.sets, c.goals.rows[0]).map(d => d.set.name)).not.toContain(c.sets[1].name)
    show(c)
    expect(screen.getByTestId('design-curve-key').textContent).toContain('can be less reliable than drawn')
  })

  it('says in the key when a design that breaks a rule beats another', () => {
    const c = structuredClone(curve('curve')), words = 'hollow: another design (also one that breaks a rule) is cheaper'
    show(c)
    expect(screen.getByTestId('design-curve-key').textContent).not.toContain(words)
    cleanup()
    c.goals.rows[0].beaten_by_broken = true
    show(c)
    expect(screen.getByTestId('design-curve-key').textContent).toContain(words)
  })

  it('draws no design without any known cost', () => {
    const c = curve('no_price'), names = c.sets.filter(s => s.cost === 'not known').map(s => s.name)
    expect(names).toEqual(['Gas engine', '2 × Gas engine'])
    expect(dotsOf(c.sets, c.goals.rows[0]).map(d => d.set.name)).toEqual(c.sets.filter(s => !names.includes(s.name)).map(s => s.name))
    show(c)
    expect(screen.getByTestId('design-curve').textContent).toContain('2 designs have no figure or no cost and stand only in the table.')
  })

  it.each([[true, 'lower', 'h10 m-3.5 -3'], [false, 'higher', 'h-10 m3.5 -3']] as const)(
    'points the arrow to the worse side and says which side is better (at most: %s)', (lower, better, arrow) => {
      const c = structuredClone(curve('curve')), goal = c.goals.rows[0]
      goal.lower = lower
      goal.points.forEach(p => { p.open = true })
      const { container } = show(c)
      expect([...screen.getByTestId('design-curve-key').querySelectorAll('path')].map(p => p.getAttribute('d')).join()).toContain(arrow)
      expect(container.innerHTML).toContain(`${goal.axis}: ${better} is more reliable`)
    })

  it('counts the goals that are left out', () => {
    const c = structuredClone(curve('curve'))
    c.goals.more = 3
    show(c)
    expect(screen.getByText('Showing the first 1 of 4 goals.')).toBeTruthy()
  })

  it('has the key colour only in a result that fits the project', () => {
    const html = (current: boolean) => { cleanup(); show(curve('curve'), current); return screen.getByTestId('design-curve-key').innerHTML }
    expect(html(true)).toContain('--color-chart-key')
    expect(html(false)).not.toContain('--color-chart-key')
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
    expect(axisOf([100, 100], 100).ticks).toEqual([100])
    expect(axisOf([5, 5]).domain[0]).toBeLessThan(5)
  })
})
