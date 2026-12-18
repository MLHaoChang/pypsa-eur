// The needs-input triangle and the function lens on canvases (expert-catalogue
// spec §4.4, §5.1; UX GO 6, 7): one rule for SLD, map and 3D.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { entry } from '../catalogue/testEntries'
import { assetNeeds, assumedMark, assumedNames, lensDims, LENS_DIM_OPACITY, mergeNeeds, NEEDS_WORDS } from './assetStates'

const functions = [
  { id: 'load_flow', plain_name: 'Load flow', short_help: '', guide: null },
  { id: 'adequacy', plain_name: 'Adequacy', short_help: '', guide: null },
]
const entries = [
  entry({ id: 'Line.bus0', plain_name: 'From bus', scope: 'Line', required: true, default: { value: null, source: 'none' } }),
  entry({ id: 'Line.x', plain_name: 'Reactance', scope: 'Line', functions: { load_flow: 'needs' }, default: { value: null, source: 'none' } }),
  entry({ id: 'Line.r', plain_name: 'Resistance', scope: 'Line', functions: { load_flow: 'uses' }, default: { value: null, source: 'none' } }),
  // A built-in default is a value: never missing.
  entry({ id: 'Line.s_nom', plain_name: 'Rating', scope: 'Line', functions: { load_flow: 'needs' }, default: { value: 0, source: 'engine' } }),
  // Shown only while sizing is on: never counted while it is hidden.
  entry({ id: 'Line.s_nom_max', plain_name: 'Rating limit', scope: 'Line', functions: { load_flow: 'needs' },
    default: { value: null, source: 'none' }, reveal_when: { s_nom_extendable: true } }),
  // Another class's entry never counts.
  entry({ id: 'Generator.p_nom', plain_name: 'Capacity', scope: 'Generator', required: true, default: { value: null, source: 'none' } }),
]
const catalogue = { entries, functions }

describe('assetNeeds', () => {
  it('a missing required value blocks a run, under any lens, and names it', () => {
    for (const lens of ['all', 'load_flow']) {
      const m = assetNeeds(catalogue, 'Line', { name: 'L1', bus0: '', x: 0.1 }, lens)
      expect(m).toEqual({ blocking: true, names: ['From bus'], kind: NEEDS_WORDS.blocking, words: 'Needs input (blocks a run): From bus' })
    }
  })

  it('a value the lens needs is a non-blocking need, only under that lens', () => {
    const row = { name: 'L1', bus0: 'A', x: null }
    expect(assetNeeds(catalogue, 'Line', row, 'all')).toBeNull()
    expect(assetNeeds(catalogue, 'Line', row, 'adequacy')).toBeNull()
    expect(assetNeeds(catalogue, 'Line', row, 'load_flow')).toEqual({
      blocking: false, names: ['Reactance'], kind: NEEDS_WORDS.lens, words: 'Load flow needs 1 more: Reactance',
    })
  })

  it('a hidden entry counts only once its reveal rule holds; NaN reads as missing', () => {
    const on = assetNeeds(catalogue, 'Line', { bus0: 'A', x: Number.NaN, s_nom_extendable: true }, 'load_flow')
    expect(on?.names).toEqual(['Reactance', 'Rating limit'])
    expect(assetNeeds(catalogue, 'Line', { bus0: 'A', x: 1, s_nom_extendable: false }, 'load_flow')).toBeNull()
  })
})

describe('lensDims', () => {
  const lf = { functions: ['load_flow'], only_for: [] }
  it('dims a type the lens function ignores, never under "All"', () => {
    expect(lensDims(lf, 'adequacy')).toBe(true)
    expect(lensDims(lf, 'load_flow')).toBe(false)
    expect(lensDims(lf, 'all')).toBe(false)
  })
  it('shows an only_for type under its function', () => {
    expect(lensDims({ functions: [], only_for: ['adequacy'] }, 'adequacy')).toBe(false)
    expect(lensDims({ functions: [], only_for: ['adequacy'] }, 'load_flow')).toBe(true)
  })
  it('never dims a Guided blocker or a type the catalogue does not know', () => {
    expect(lensDims(lf, 'adequacy', { blocking: true, names: ['Bus'], kind: '', words: '' })).toBe(false)
    expect(lensDims(lf, 'adequacy', { blocking: false, names: ['x'], kind: '', words: '' })).toBe(true)
    expect(lensDims(undefined, 'adequacy')).toBe(false)
  })
})

describe('mergeNeeds', () => {
  const lens = { blocking: false, names: ['Reactance'], kind: NEEDS_WORDS.lens, words: 'w1' }
  const block = { blocking: true, names: ['Bus'], kind: NEEDS_WORDS.blocking, words: 'w2' }
  it('a group is red when any member blocks, and names each missing value once', () => {
    expect(mergeNeeds([null, null])).toBeNull()
    expect(mergeNeeds([lens, null])).toBe(lens)
    expect(mergeNeeds([lens, block, block])).toEqual({
      blocking: true, names: ['Bus'], kind: NEEDS_WORDS.blocking, words: '2 assets: Needs input (blocks a run): Bus',
    })
    expect(mergeNeeds([lens, lens])?.words).toBe('2 assets: Needs input: Reactance')
  })
})

// A dimmed asset stays readable: its ink over the canvas at LENS_DIM_OPACITY keeps ≥ 3:1 in both themes (UX GO 6).
describe('LENS_DIM_OPACITY', () => {
  const css = readFileSync(resolve(__dirname, '../index.css'), 'utf8')
  const block = (selector: string) => {
    const at = css.indexOf(`${selector} {`)
    return css.slice(at, css.indexOf('\n}', at))
  }
  const token = (src: string, name: string) => src.match(new RegExp(`${name}:\\s*(#[0-9a-f]{6})`, 'i'))![1]
  const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))
  const lum = (c: number[]) => {
    const [r, g, b] = c.map(v => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  it.each([['light', '@theme'], ['dark', '[data-pypsa-surface="brand-dark"]']])('%s', (_t, selector) => {
    const src = block(selector)
    const ink = rgb(token(src, '--color-text')), bg = rgb(token(src, '--color-bg'))
    const blended = ink.map((v, i) => v * LENS_DIM_OPACITY + bg[i] * (1 - LENS_DIM_OPACITY))
    const [hi, lo] = [lum(blended), lum(bg)].sort((a, b) => b - a)
    expect((hi + 0.05) / (lo + 0.05)).toBeGreaterThanOrEqual(3)
  })
})

// exp-cat 04c: the Assumed dot names the fields by their catalogue plain name, as the panel's chip does.
describe('assumedNames and assumedMark', () => {
  it('maps each field to its own class\'s plain name, in the route\'s order; an unknown field keeps its name', () => {
    expect(assumedNames(catalogue, 'Line', ['x', 'bus0', 'gone'])).toEqual(['Reactance', 'From bus', 'gone'])
    expect(assumedNames(catalogue, 'Generator', ['x'])).toEqual(['x'])
    expect(assumedNames(catalogue, 'Line', undefined)).toEqual([])
  })
  it('words the tooltip, names each field once, and is null with none', () => {
    expect(assumedMark([])).toBeNull()
    expect(assumedMark(['Reactance', 'Rating', 'Reactance'])).toEqual({
      names: ['Reactance', 'Rating'], words: 'Assumed: Reactance, Rating',
    })
  })
})
