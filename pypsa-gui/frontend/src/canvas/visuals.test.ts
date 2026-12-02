// assetVisual (expert-catalogue spec §5.1, §5.2): one answer per type, view and
// state, read from the catalogue's asset types, with the category default for
// what a row leaves out; readToken for code that cannot use var().
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import type { CatalogueAssetType } from '../catalogue/api'
import { ASSET_TYPES } from '../utils/assetTypes'
import {
  CANDIDATE_DASH, SELECTED_RING, assetColourToken, assetVisual, paletteTypeId, readToken, setAssetTypes,
} from './visuals'

const row = (over: Partial<CatalogueAssetType> & { id: string }): CatalogueAssetType => ({
  plain_name: over.id, plural: over.id, category: 'supply', components: ['Generator'], groups: [], functions: [],
  internal: false, guide: null, ...over,
})

const CHP = row({
  id: 'chp', category: 'conversion', components: ['Link'], icon: 'chp', colour: '--color-asset-chp',
  ports: ['bus0', 'bus1', 'bus2'].map(p => ({ id: p, plain_name: p, model_name: p, carrier: 'any', side: '', component: null })),
})
const LOAD = row({
  id: 'load', category: 'demand', components: ['Link', 'Load'], icon: 'load_elec', colour: '--color-asset-load',
  ports: [
    { id: 'bus0', plain_name: 'Grid side', model_name: 'bus0', carrier: 'AC', side: '', component: 'Link' },
    { id: 'bus', plain_name: 'Bus', model_name: 'bus', carrier: 'any', side: '', component: 'Load' },
  ],
})

afterEach(() => setAssetTypes([]))

describe('assetVisual', () => {
  it('takes glyph, colour token and ports from the catalogue row', () => {
    setAssetTypes([CHP])
    const v = assetVisual('chp', 'sld')
    expect(v.glyph).toBe('chp')
    expect(v.colourToken).toBe('--color-asset-chp')
    expect(v.colour).toBe('var(--color-asset-chp)')
    expect(v.ports.map(p => p.model_name)).toEqual(['bus0', 'bus1', 'bus2'])
    expect(v.size).toBe(28)
  })
  it('narrows the ports to the component class', () => {
    setAssetTypes([LOAD])
    expect(assetVisual('load', 'sld', {}, 'Load').ports.map(p => p.id)).toEqual(['bus'])
    expect(assetVisual('load', 'sld', {}, 'Link').ports.map(p => p.id)).toEqual(['bus0'])
  })
  it('uses the per-view symbol when the row names a glyph for it', () => {
    setAssetTypes([row({ id: 'shunt', category: 'network', icon: 'box', symbols: { sld: 'shunt', map: 'switch' } })])
    expect(assetVisual('shunt', 'sld').glyph).toBe('shunt')
    expect(assetVisual('shunt', 'map').glyph).toBe('switch')
    expect(assetVisual('shunt', 'palette').glyph).toBe('box')
  })
  it('falls back to the category colour and the fallback glyph for a row with neither', () => {
    setAssetTypes([row({ id: 'mystery', category: 'storage', icon: 'not-a-glyph' })])
    const v = assetVisual('mystery', 'map')
    expect(v.colourToken).toBe('--color-asset-category-storage')
    expect(v.glyph).toBe('box')
  })
  it('draws a known type before the catalogue loads with its own token and icon', () => {
    const v = assetVisual('gasTurbine', 'sld')
    expect(v.colourToken).toBe('--color-asset-gas-turbine')
    expect(v.glyph).toBe('thermal')
  })
  it('names the same token the backend does for every type', () => {
    expect(assetColourToken('pvRoof')).toBe('--color-asset-pv-roof')
    expect(assetColourToken('h2store')).toBe('--color-asset-h2store')
    expect(assetColourToken('thermalStore')).toBe('--color-asset-thermal-store')
  })

  it('selected: the ink ring and halo, the same on every type', () => {
    expect(assetVisual('pv', 'sld', { selected: true }).ring).toBe(SELECTED_RING)
    expect(assetVisual('bess', 'sld', { selected: true }).ring).toBe(SELECTED_RING)
    expect(assetVisual('bess', 'sld').ring).toBeNull()
  })
  it('candidate: dashed with a badge; built: solid; not built: grey', () => {
    const open = assetVisual('pv', 'sld', { candidate: true })
    expect([open.stroke.dash, open.candidateBadge]).toEqual([CANDIDATE_DASH, true])
    const built = assetVisual('pv', 'sld', { candidate: true, built: true })
    expect([built.stroke.dash, built.candidateBadge, built.stroke.colour]).toEqual([null, false, 'var(--color-asset-pv)'])
    const unbuilt = assetVisual('pv', 'sld', { candidate: true, built: false })
    expect(unbuilt.stroke.colour).toBe('var(--color-state-unbuilt)')
  })
  it('out of service: hatched', () => {
    expect(assetVisual('pv', 'sld', { outOfService: true }).stroke.hatch).toBe(true)
    expect(assetVisual('pv', 'sld').stroke.hatch).toBe(false)
  })
})

describe('asset colour tokens', () => {
  const css = readFileSync(resolve(__dirname, '../index.css'), 'utf8')
  it('index.css declares the token of every asset type and category', () => {
    const missing = [
      ...ASSET_TYPES.map(t => assetColourToken(t.id)),
      ...['supply', 'storage', 'conversion', 'demand', 'network', 'site'].map(c => `--color-asset-category-${c}`),
    ].filter(t => !css.includes(`${t}:`))
    expect(missing).toEqual([])
  })
})

describe('readToken', () => {
  afterEach(() => { document.documentElement.style.removeProperty('--color-test'); delete document.documentElement.dataset.theme })
  it('reads the root value, falls back when unset, and refreshes on a theme change', () => {
    expect(readToken('--color-test', 'fb')).toBe('fb')
    document.documentElement.style.setProperty('--color-test', '#123456')
    // An unset read is not cached: the stylesheet can arrive after the first read.
    expect(readToken('--color-test', 'fb')).toBe('#123456')
    document.documentElement.dataset.theme = 'light'
    expect(readToken('--color-test')).toBe('#123456')
    document.documentElement.style.setProperty('--color-test', '#abcdef')
    expect(readToken('--color-test')).toBe('#123456') // cached within a theme
    document.documentElement.dataset.theme = 'dark'
    expect(readToken('--color-test')).toBe('#abcdef')
  })
})

// UX 37 condition 1: the schematic's colours are var() tokens, so a theme
// toggle repaints node and edge colours in the same frame with no re-derive;
// every token it draws with resolves to a different value in each theme.
describe('a theme toggle repaints the schematic colours', () => {
  const css = readFileSync(resolve(__dirname, '../index.css'), 'utf8')
  const darkStart = css.indexOf(':root[data-theme="dark"],')
  const blocks = { light: css.slice(0, darkStart), dark: css.slice(darkStart, css.indexOf('\n}', darkStart)) }
  const last = (src: string, name: string) => [...src.matchAll(new RegExp(`${name}:\\s*([^;]+);`, 'g'))].map(m => m[1].trim()).pop()
  const resolveIn = (theme: 'light' | 'dark', name: string, depth = 0): string | undefined => {
    const v = (theme === 'dark' ? last(blocks.dark, name) : undefined) ?? last(blocks.light, name)
    const alias = v && /^var\((--[\w-]+)\)$/.exec(v)
    return alias && depth < 5 ? resolveIn(theme, alias[1], depth + 1) : v
  }
  const tokens = [
    ...ASSET_TYPES.map(t => assetColourToken(t.id)),
    '--color-voltage-ehv', '--color-voltage-hv', '--color-voltage-mv', '--color-voltage-lv',
    '--color-flow-out', '--color-flow-in', '--color-flow-load', '--color-state-overlap', '--color-link-ac', '--color-link-bev',
  ]
  // A carrier token kept the same in both themes is held to 3:1 on both surfaces
  // by components/charts/chartThemeTokens.test.ts; every other token has a dark value.
  const carrierAlias = (t: string) => /^var\(--color-carrier-[\w-]+\)$/.test(last(blocks.light, t) ?? '')
  it.each(tokens)('%s resolves in both themes, with a dark value unless it is a carrier token', t => {
    const [l, d] = [resolveIn('light', t), resolveIn('dark', t)]
    expect(l).toMatch(/^#[0-9a-f]{6}$/i)
    expect(d).toMatch(/^#[0-9a-f]{6}$/i)
    if (!carrierAlias(t)) expect(d).not.toBe(l)
  })
  it('node and edge colours are theme-free var() strings', () => {
    expect(assetVisual('pv', 'sld').colour).toBe('var(--color-asset-pv)')
    expect(assetVisual('pv', 'sld', { selected: true }).ring).toContain('var(--color-state-halo)')
  })
})

describe('paletteTypeId: a palette tile draws as its asset type', () => {
  it('maps a tile to the type with that id or that glyph, and leaves a mixed tile alone', () => {
    setAssetTypes([])
    expect(paletteTypeId('chp')).toBe('chp')
    expect(paletteTypeId('battery')).toBe('bess')
    expect(paletteTypeId('psh')).toBe('pumpedHydro')
    expect(paletteTypeId('load_h2')).toBeUndefined()
    expect(assetVisual(paletteTypeId('battery')!, 'palette').colour).toBe('var(--color-asset-bess)')
  })
  it('prefers the catalogue row, so a new type with its own glyph colours its tile', () => {
    setAssetTypes([{ id: 'candidateLine', plain_name: 'Candidate line', plural: 'Candidate lines', category: 'network', components: ['Line'], groups: [], functions: [], internal: false, guide: null, icon: 'line', colour: '--color-asset-candidate-line' }])
    expect(paletteTypeId('line')).toBe('candidateLine')
    setAssetTypes([])
  })
})
