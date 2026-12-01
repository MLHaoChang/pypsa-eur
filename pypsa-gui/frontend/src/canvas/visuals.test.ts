// assetVisual (expert-catalogue spec §5.1, §5.2): one answer per type, view and
// state, read from the catalogue's asset types, with the category default for
// what a row leaves out; readToken for code that cannot use var().
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import type { CatalogueAssetType } from '../catalogue/api'
import { ASSET_TYPES } from '../utils/assetTypes'
import {
  CANDIDATE_DASH, SELECTED_RING, assetColourToken, assetVisual, readToken, setAssetTypes,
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
    document.documentElement.dataset.theme = 'light'
    expect(readToken('--color-test')).toBe('#123456')
    document.documentElement.style.setProperty('--color-test', '#abcdef')
    expect(readToken('--color-test')).toBe('#123456') // cached within a theme
    document.documentElement.dataset.theme = 'dark'
    expect(readToken('--color-test')).toBe('#abcdef')
  })
})
