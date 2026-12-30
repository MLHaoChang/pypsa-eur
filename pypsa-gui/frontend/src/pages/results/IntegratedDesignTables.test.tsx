// The tables under the answer print what the backend says; a colour only for a result known to be current.
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import examples from './__fixtures__/integratedDesign.json'
import source from './IntegratedDesignTables.tsx?raw'
import type { DesignTables, IntegratedDesign } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'
import { IntegratedDesignTables } from './IntegratedDesignTables'

const all = examples as unknown as Record<string, IntegratedDesign>
const tables = (name: string) => all[name].answer!.tables
const show = (t: DesignTables, current = true) => render(<IntegratedDesignTables tables={t} current={current} />)
const cells = (row: Element) => [...row.children].map(c => c.textContent)
const heads = (id: string) => within(screen.getByTestId(id)).getAllByRole('columnheader').map(x => x.textContent)
const rowsOf = (id: string) => [...screen.getByTestId(id).querySelectorAll('tbody tr')]

beforeEach(() => useUIStore.setState({ uiMode: 'guided' }))
afterEach(cleanup)

describe('IntegratedDesignTables', () => {
  it.each(Object.keys(all).filter(k => all[k].answer))('prints every row of the backend: %s', name => {
    const t = tables(name)
    const { container } = show(t)
    const page = container.textContent ?? ''
    expect(rowsOf('design-before-after')).toHaveLength(t.figures.rows.length + t.costs.length)
    for (const r of t.figures.rows) {
      for (const c of t.before ? [r.before, r.after] : [r.after]) for (const x of [c.value && `${c.value} ${r.unit}`, c.range, c.note, ...c.beside.rows]) if (x) expect(page).toContain(x)
    }
    for (const r of t.costs) for (const x of [r.name, t.before ? r.before : '', r.after, r.note]) expect(page).toContain(x)
    for (const r of t.adds.rows) for (const x of [r.name, r.size, r.cost, ...r.without.rows]) expect(page).toContain(x)
    for (const r of t.checks.rows) for (const x of [r.word, r.name, r.value, r.limit, r.detail, r.remedy]) expect(page).toContain(x)
    for (const x of [...t.checks.skipped.rows, t.checks.summary, t.checks.reason, t.checks.note, t.baseline]) expect(page).toContain(x)
    expect(page).not.toMatch(/undefined|null|NaN|\[object/)
  })

  it('puts a figure under its own column, with the goal beside it', () => {
    show(tables('reached'))
    expect(heads('design-before-after')).toEqual(['Figure', 'As first sized', 'With upgrades', 'Goal'])
    expect(cells(rowsOf('design-before-after')[0])).toEqual(
      ['Expected shortfall of the critical load', '9.0 h a year8.0 to 10.0', '1.0 h a year0.5 to 2.0', 'at most 3 h a yearreached'])
  })

  it('has a column for the period only when the design has periods', () => {
    const t = tables('two_goals_staged')
    show({ ...t, before: 'As first sized' })
    expect(heads('design-before-after')[1]).toBe('Period')
    const width = (r: Element) => [...r.children].reduce((n, c) => n + (c as HTMLTableCellElement).colSpan, 0)
    expect(new Set(rowsOf('design-before-after').map(width))).toEqual(new Set([5]))
  })

  it('names sources and engines for the expert only', () => {
    show(tables('reached'))
    expect(screen.queryByText('outage simulation')).toBeNull()
    expect(screen.queryByText('campus study')).toBeNull()
    cleanup()
    useUIStore.setState({ uiMode: 'expert' })
    show(tables('reached'))
    expect(screen.getByText('outage simulation')).toBeTruthy()
    expect(screen.getByText('campus study')).toBeTruthy()
  })

  it('colours a state only when the result is current', () => {
    show(tables('grid_checks'))
    const checks = () => screen.getByTestId('design-checks')
    expect(within(checks()).getByText('Fail, on 1 assumed value').className).toContain('text-danger')
    expect(within(checks()).getByText('Not decided').className).toContain('text-warn')
    expect(within(checks()).getByText('Pass').className).toContain('text-success')
    expect(screen.getByText('reached').className).toContain('text-success')
    cleanup()
    const { container } = show(tables('grid_checks'), false)
    expect(container.querySelector('.text-success, .text-danger, .text-warn, .text-link')).toBeNull()
    for (const x of [screen.getByTestId('design-adds'), checks().querySelector('table')!, screen.getByTestId('design-before-after')]) expect(x.className).toContain('text-muted')
  })

  it('names the assumed values of a check, and only where there are some', () => {
    show(tables('grid_checks'))
    const lists = [...screen.getByTestId('design-checks').querySelectorAll('details')]
    expect(lists.map(x => [...x.querySelectorAll('li')].map(l => l.textContent))).toEqual(
      [['grid fault level'], ['cable length', 'transformer impedance']])
    expect(lists.map(x => x.querySelector('summary')!.textContent)).toEqual(['1 assumed value', '2 assumed values'])
    cleanup()
    const t = tables('grid_checks')
    show({ ...t, checks: { ...t.checks, rows: t.checks.rows.map(r => ({ ...r, assumed: { ...r.assumed, more: 4 } })) } })
    expect(screen.getByTestId('design-checks').querySelector('summary')!.textContent).toBe('5 assumed values')
  })

  it('says how many rows the backend left out', () => {
    const t = tables('grid_checks')
    show({ ...t, checks: { ...t.checks, more: 1200 } })
    expect(screen.getByTestId('design-checks').textContent).toContain(`Showing the first ${t.checks.rows.length} of 1,206 checks.`)
  })

  it('shows a site without upgrades once', () => {
    show(tables('no_upgrade'))
    expect(heads('design-before-after')).toEqual(['Figure', 'As first sized', 'Goal'])
    expect(new Set(rowsOf('design-before-after').map(r => r.children.length))).toEqual(new Set([3]))
    expect(screen.getByText('Figures and cost')).toBeTruthy()
  })

  it('prints the notes and second figures where they belong, and how many are left out', () => {
    const t = structuredClone(tables('not_judged'))
    t.figures.rows[0].after.beside.more = 4
    t.adds.rows[0].without.more = 7
    show(t)
    const [goal, energy] = rowsOf('design-before-after')
    expect(goal.children[1].textContent).toBe('not judged: the model has hourly steps')
    expect(goal.children[2].textContent).toBe('1.0 h a year0.5 to 2.0With the battery’s help: 0.7 h a year, range 0.2 to 1.1.and 4 more')
    expect(energy.children[3].textContent).toBe('no goal')
    expect(screen.getByTestId('design-adds').textContent).toContain('because the model has hourly steps.and 7 more')
    cleanup()
    show(tables('no_price'))
    const cost = rowsOf('design-before-after').find(r => r.textContent!.startsWith('Investment in upgrades'))!
    expect(cost.children[0].textContent).toBe('Investment in upgradesWithout “Gas engine”: no price yet.')
  })

  it('has a sum only for several kinds of units', () => {
    show(tables('no_price'))
    expect(screen.getByTestId('design-adds').textContent).toContain('Together')
    cleanup()
    show(tables('reached'))
    expect(screen.getByTestId('design-adds').textContent).not.toContain('Together')
  })

  it('says so when nothing is added', () => {
    show(tables('no_upgrade'))
    expect(screen.getByText('Nothing: this is the site without upgrades.')).toBeTruthy()
    expect(screen.queryByTestId('design-adds')).toBeNull()
  })

  it('decides nothing: it compares no figure and names no kind of site', () => {
    expect(source).not.toMatch(/parseFloat|Number\((?!staged)/)
    expect(source.toLowerCase()).not.toMatch(/data cent|microgrid|hydrogen|ammonia|hybrid/)
  })
})
