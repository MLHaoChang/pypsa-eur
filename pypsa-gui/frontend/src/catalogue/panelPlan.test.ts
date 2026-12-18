// Spec expert-catalogue §4.2/§4.4: depth nests (Basic ⊇ Essentials, so Expert never shows less than
// Guided), the lens never removes an Essentials entry or a Guided blocker, the filter shows a match
// at any depth, a reveal opens one entry without changing the depth, and "needs" names what is missing.
import { describe, expect, it } from 'vitest'
import type { CatalogueDepth, CatalogueGroup } from './api'
import {
  DEPTHS, inLens, isMissing, lensNeeds, matchesFilter, needsHeadline, planGroups, shownAtDepth,
} from './panelPlan'
import { entry } from './testEntries'

const G = (id: string, order: number): CatalogueGroup => ({ id, plain_name: id, short_help: '', order, guide: null })
const GROUPS = [G('investment', 6), G('general', 1), G('size_limits', 2), G('electrical', 3)]

const ENTRIES = [
  entry({ id: 'generator.name', plain_name: 'Name', group: 'general', depth: 'essentials', order: 1 }),
  entry({ id: 'generator.capacity', plain_name: 'Capacity', group: 'size_limits', depth: 'essentials', order: 1,
    functions: { dispatch: 'needs', load_flow: 'uses' } }),
  entry({ id: 'generator.min_output', plain_name: 'Minimum output', group: 'size_limits', depth: 'basic', order: 2,
    functions: { dispatch: 'uses' } }),
  entry({ id: 'generator.ramp_up', plain_name: 'Ramp-up limit', group: 'size_limits', depth: 'advanced', order: 3,
    aliases: ['ramp rate'], functions: { dispatch: 'uses' } }),
  entry({ id: 'generator.voltage_set_point', plain_name: 'Voltage set point', group: 'electrical', depth: 'advanced',
    model_name: 'v_set', functions: { load_flow: 'needs' } }),
  entry({ id: 'generator.reactance', plain_name: 'Subtransient reactance', group: 'electrical', depth: 'detail',
    functions: { short_circuit: 'needs' }, default: { value: 0.2, source: 'engine' } }),
  entry({ id: 'generator.lifetime', plain_name: 'Lifetime', group: 'investment', depth: 'basic', required: true,
    functions: { finance: 'uses' } }),
]

const ids = (depth: CatalogueDepth, opts: Partial<Parameters<typeof planGroups>[2]> = {}) =>
  planGroups(GROUPS, ENTRIES, { depth, ...opts }).flatMap(p => p.shown.map(e => e.id))

describe('depth', () => {
  it('nests: each depth shows everything the one above it shows (Basic ⊇ Essentials)', () => {
    for (let i = 1; i < DEPTHS.length; i++) {
      const wider = new Set(ids(DEPTHS[i]))
      for (const id of ids(DEPTHS[i - 1])) expect(wider.has(id)).toBe(true)
    }
    expect(ids('essentials')).toEqual(['generator.name', 'generator.capacity'])
    expect(ids('detail')).toHaveLength(ENTRIES.length)
  })

  it('keeps deeper entries one click away, folded per group with a count', () => {
    const size = planGroups(GROUPS, ENTRIES, { depth: 'basic' }).find(p => p.group.id === 'size_limits')!
    expect(size.folded).toEqual([{ depth: 'advanced', entries: [ENTRIES[3]] }])
    const elec = planGroups(GROUPS, ENTRIES, { depth: 'basic' }).find(p => p.group.id === 'electrical')!
    expect(elec.shown).toEqual([])
    expect(elec.folded.map(f => [f.depth, f.entries.length])).toEqual([['advanced', 1], ['detail', 1]])
  })

  it('orders groups by the catalogue order, whatever the list order, and drops empty groups', () => {
    const plans = planGroups([...GROUPS, G('reliability', 7)], ENTRIES, { depth: 'detail' })
    expect(plans.map(p => p.group.id)).toEqual(['general', 'size_limits', 'electrical', 'investment'])
  })

  it('shows a revealed entry at its group without changing the depth', () => {
    expect(ids('basic', { reveal: new Set(['generator.ramp_up']) })).toContain('generator.ramp_up')
    const size = planGroups(GROUPS, ENTRIES, { depth: 'basic', reveal: new Set(['generator.ramp_up']) })
      .find(p => p.group.id === 'size_limits')!
    expect(size.folded).toEqual([])
  })

  it('shows an entry deeper than Full detail would rank last, never drops it', () => {
    expect(shownAtDepth({ depth: 'detail' }, 'detail')).toBe(true)
    expect(shownAtDepth({ depth: 'advanced' }, 'basic')).toBe(false)
  })
})

describe('lens', () => {
  const LENSES = ['dispatch', 'expansion', 'load_flow', 'short_circuit', 'grid_compliance', 'adequacy', 'finance']

  it('never removes an Essentials entry or a Guided blocker, under any lens and depth', () => {
    for (const lens of LENSES) for (const depth of DEPTHS) {
      const shown = new Set(planGroups(GROUPS, ENTRIES, { depth, lens })
        .flatMap(p => [...p.shown, ...p.folded.flatMap(f => f.entries)]).map(e => e.id))
      expect(shown.has('generator.name')).toBe(true)
      expect(shown.has('generator.capacity')).toBe(true)
      expect(shown.has('generator.lifetime')).toBe(true)
    }
  })

  it('keeps the entries the function reads and leaves the rest out', () => {
    expect(inLens(ENTRIES[4], 'load_flow')).toBe(true)
    expect(inLens(ENTRIES[4], 'dispatch')).toBe(false)
    expect(ids('detail', { lens: 'load_flow' })).toEqual(
      ['generator.name', 'generator.capacity', 'generator.voltage_set_point', 'generator.lifetime'])
    expect(ids('detail', { lens: 'all' })).toHaveLength(ENTRIES.length)
  })

  it('names what the function needs and the asset leaves missing; a built-in default is not missing', () => {
    const values: Record<string, string> = { v_set: '', reactance: '' }
    const needs = lensNeeds(ENTRIES, 'load_flow', e => values[e.model_name])
    expect(needs.map(e => e.plain_name)).toEqual(['Voltage set point'])
    expect(lensNeeds(ENTRIES, 'short_circuit', e => values[e.model_name])).toEqual([])
    expect(lensNeeds(ENTRIES, 'load_flow', () => '1.02')).toEqual([])
    expect(lensNeeds(ENTRIES, 'all', () => '')).toEqual([])
    expect(isMissing(ENTRIES[4], 'nan')).toBe(true)
    expect(needsHeadline({ plain_name: 'Load flow' }, 2)).toBe('Load flow needs 2 more')
  })
})

describe('filter', () => {
  it('matches plain name, alias, short help and model name, at any depth, with no folds', () => {
    expect(matchesFilter(ENTRIES[3], 'RAMP RATE')).toBe(true)
    expect(matchesFilter(ENTRIES[4], 'v_set')).toBe(true)
    expect(matchesFilter(ENTRIES[4], 'capacity')).toBe(false)
    const plans = planGroups(GROUPS, ENTRIES, { depth: 'essentials', filter: 'react' })
    expect(plans.map(p => [p.group.id, p.shown.map(e => e.id), p.folded])).toEqual(
      [['electrical', ['generator.reactance'], []]])
  })
})
