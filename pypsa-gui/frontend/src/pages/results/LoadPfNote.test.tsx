import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { LoadPfRow, LoadPfStatus } from '../../api/simulation'
import LoadPfNote from './LoadPfNote'
import { openComponentField } from './openPanel'

vi.mock('./openPanel', () => ({ openComponentField: vi.fn() }))
afterEach(cleanup)

const row = (load: string, source: LoadPfRow['source'], pf: number | null, more: Partial<LoadPfRow> = {}): LoadPfRow =>
  ({ load, source, pf, pf_campus_file: null, kind: null, ...more })
const show = (rows: LoadPfRow[], more: Partial<LoadPfStatus> = {}, run: object = {}) => render(<LoadPfNote status={{
  load_mvar: { rows, error: null, campus_file: true, ...run }, load_pf_defaults: { it: 0.98, other: 0.95 }, ...more }} />)
const text = () => screen.getByTestId('load-pf-note').textContent

it('says how many loads are assumed, why, and with which numbers', () => {
  show([row('Hall', 'assumed', 0.98, { kind: 'it' }), row('Offices', 'assumed', 0.95), row('Mill', 'project', 0.82)])
  expect(text()).toContain('The power factor of 2 of 3 loads is assumed, because neither the project nor the campus file gives one: 0.98 for IT, 0.95 for other loads. To use your own, enter the power factor or the reactive demand of the load, then run again.')
})

it('names only the default used, and no campus file where there is none', () => {
  show([row('A', 'assumed', 0.95)], {}, { campus_file: false })
  expect(text()).toContain('The power factor of the load is assumed, because the project gives none: 0.95. To use')
  cleanup()
  show([row('A', 'assumed', 0.98, { kind: 'it' }), row('B', 'assumed', 0.98, { kind: 'it' })])
  expect(text()).toContain('of all 2 loads is assumed, because neither the project nor the campus file gives one: 0.98 for IT. To use')
})

it('lists each load with its source, and opens the load', () => {
  show([row('Hall', 'assumed', 0.98, { kind: 'it' }), row('Offices', 'assumed', 0.95), row('Pump', 'campus file', 0.9),
    row('Mill', 'project', -0.98), row('Idle', 'project', null)])
  const cells = screen.getAllByRole('row').slice(1).map(r => r.textContent)
  expect(cells).toEqual(['Hall0.98Assumed (IT load)', 'Offices0.95Assumed (other load)', 'Pump0.9Entered in the campus file',
    'Mill0.98 leadingFrom the project (entered or imported)', 'Idle–From the project (entered or imported)'])
  fireEvent.click(screen.getByRole('button', { name: 'Hall' }))
  expect(openComponentField).toHaveBeenCalledWith(expect.objectContaining({ component: 'Load', entity: 'Hall', field: 'load_pf' }))
})

it('shows both numbers where the project and the campus file disagree, and nothing where they read the same', () => {
  show([row('Cooling', 'project', 0.82, { pf_campus_file: 0.95 }), row('B', 'project', 0.90001, { pf_campus_file: 0.9 })])
  expect(text()).toContain("The project and the campus file give different power factors for “Cooling”: 0.82 and 0.95. This run used the project's. Correct the one that is wrong, then run again.")
  expect(text()).toContain('From the project (entered or imported). Campus file: 0.95')
  expect(text()).not.toContain('is assumed')
})

it('names at most five loads that disagree', () => {
  show('ABCDEFG'.split('').map(n => row(n, 'project', 0.8, { pf_campus_file: 0.9 })))
  expect(text()).toContain('for “A”, “B”, “C”, “D”, “E” and 2 more.')
})

it('says that the campus file could not be read, and does not claim that it gives none', () => {
  show([row('A', 'assumed', 0.95)], {}, { error: 'the campus file could not be read (ParserError)', campus_file: false })
  expect(text()).toContain('The campus file could not be read, so this run did not use the power factors in it. Correct the file in Grid study, then run again.')
  expect(text()).toContain('because the project gives none')
})

it('says which power factor changed since the run', () => {
  show([row('Cooling', 'campus file', 0.9)], { load_pf_changed: ['Cooling'] })
  expect(text()).toContain('The power factor of “Cooling” in the campus file has changed since this run, so the AC power flow is out of date. Run again.')
})

it('says that an older run counted such loads at power factor 1, and shows nothing when it has none', () => {
  const old = { load_mvar: null, load_pf_defaults: { it: 0.98, other: 0.95 } }
  render(<LoadPfNote status={{ ...old, loads_at_pf_one: ['A'] }} />)
  expect(text()).toBe('This run counted loads without reactive demand at power factor 1, so the real line loading and losses can be higher than shown. Run again: the app then assumes 0.98 for IT and 0.95 for other loads.')
  cleanup()
  render(<LoadPfNote status={{ ...old, loads_at_pf_one: [] }} />)
  expect(screen.queryByTestId('load-pf-note')).toBeNull()
})

it('gives the reason when this build has no rule for such loads', () => {
  show([], {}, { error: 'this build has no rule for loads without reactive power, so they count as power factor 1' })
  expect(text()).toBe('This build has no rule for loads without reactive power, so they count as power factor 1.')
})

it('names the links that an older run counted at power factor 1', () => {
  show([row('Mill', 'project', 0.82)], { loads_at_pf_one: ['Electrolyser'] }, { links: ['Electrolyser'] })
  expect(text()).toContain('This run counted “Electrolyser” at power factor 1, so the real voltage can be lower and the line loading higher. Run again: the app then assumes 0.95.')
  cleanup()
  show([], {}, { links: ['A', 'B'] })
  expect(text()).toContain('This run counted “A” and “B” at power factor 1')
})

it('lists a link that draws power with the loads, says where its number is entered, and opens the link', () => {
  const electrolyser = row('Electrolyser', 'assumed', 0.95, { component: 'Link' })
  show([row('Mill', 'project', 0.82), electrolyser])
  expect(text()).toContain('The power factor of 1 of 2 loads and links is assumed, because neither the project nor the campus file gives one: 0.95. To use your own, enter the power factor of the link in the campus file (Grid study), then run again.')
  expect(text()).toContain('Electrolyser0.95Assumed (link that draws power)')
  expect(text()).toContain('An electrolyser with a thyristor rectifier draws more reactive power at part load than this, so the real voltage can be lower.')
  expect(text()).not.toContain('For a load at power factor 1')
  fireEvent.click(screen.getByRole('button', { name: 'Electrolyser' }))
  expect(openComponentField).toHaveBeenLastCalledWith(expect.objectContaining({ component: 'Link', entity: 'Electrolyser', field: null }))
  cleanup()
  show([electrolyser])
  expect(text()).toContain('The power factor of the link that draws power is assumed')
  cleanup()
  show([row('A', 'assumed', 0.95), electrolyser])
  expect(text()).toContain('of all 2 loads and links is assumed, because neither the project nor the campus file gives one: 0.95.')
  expect(text()).toContain('enter the power factor on the load, or for a link in the campus file (Grid study), then run again.')
})

it('names links beside other loads where IT loads have their own number', () => {
  const it1 = row('Hall', 'assumed', 0.98, { kind: 'it' }), link = row('Electrolyser', 'assumed', 0.95, { component: 'Link' })
  show([it1, row('Pump', 'assumed', 0.95), link])
  expect(text()).toContain('gives one: 0.98 for IT, 0.95 for other loads and links.')
  cleanup()
  show([it1, link])
  expect(text()).toContain('gives one: 0.98 for IT, 0.95 for links.')
})

it('tells the way to power factor 1', () => {
  show([row('A', 'assumed', 0.95)])
  expect(text()).toContain('For a load at power factor 1, enter 1 as the power factor of the load.')
})

it('says when the number typed on the load counts, and what it counts before or after (LOAD-PF-3 to -5)', () => {
  show([row('Hall', 'load', 0.9), row('Pump', 'load', 0.9, { pf_campus_file: 0.82 }), row('Mill', 'load', 0.8, { file_zero: true }),
    row('Fan', 'project', 0.7, { pf_load: 0.9 })])
  expect(screen.getAllByRole('row').slice(1).map(r => r.textContent)).toEqual([
    'Hall0.9Entered on the load', 'Pump0.9Entered on the load. Campus file: 0.82',
    'Mill0.8Entered on the load. The grid file’s 0 Mvar is not used',
    'Fan0.7From the project (entered or imported). The 0.9 entered on the load is not used, because its reactive demand counts first'])
  fireEvent.click(screen.getByRole('button', { name: 'Fan' }))
  expect(openComponentField).toHaveBeenLastCalledWith(expect.objectContaining({ field: 'q_set' }))
})

it('says that a number in the campus file is not used because a load and a link share the name', () => {
  show([row('e', 'assumed', 0.95), row('e', 'assumed', 0.95, { component: 'Link' })], {}, { shared_names: ['e'] })
  expect(text()).toContain('This run did not use the campus file\'s power factor for “e”, because a load and a link have that name. Rename one of the two in the project, give its unit in the campus file (Grid study) the same new name, then run again.')
  expect(text()).toContain('because the project gives none')
  cleanup()
  show([row('e', 'assumed', 0.95)], {}, { shared_names: ['e', 'f'] })
  expect(text()).toContain('power factors for “e” and “f”, because a load and a link have each of these names. For each name, rename one of the two in the project, give its unit in the campus file (Grid study) the same new name, then run again.')
})
