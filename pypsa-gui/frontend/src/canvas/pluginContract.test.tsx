// Expert-catalogue spec §5.2 / §10.1 "Plug-in contract": a new asset type is a
// catalogue row; with no frontend code it draws in the palette, the SLD and the
// map from its glyph, ports and colour token. The fixture rows are the spec's
// worked examples (a capacity-expansion candidate line, a load-flow shunt, a
// series reactor and a tap-changing transformer); none of their ids is known
// to the frontend taxonomy (utils/assetTypes.ts).
import { afterEach, describe, expect, it } from 'vitest'
import ReactDOMServer from 'react-dom/server'
import type { CatalogueAssetType, CataloguePort } from '../catalogue/api'
import { assetTypeOf } from '../utils/assetTypes'
import { assetMarkerHtml } from './mapMarker'
import { glyph } from './glyphs'
import { assetTypeRow, assetVisual, paletteTypeId, setAssetTypes } from './visuals'
import { lensDims, LENS_DIM_OPACITY } from './assetStates'

const base: Pick<CatalogueAssetType, 'groups' | 'internal' | 'guide'> = { groups: [], internal: false, guide: null }
const port = (id: string, plain_name: string): CataloguePort => ({ id, plain_name, model_name: id, carrier: 'AC', side: '', component: null })
const FIXTURE: CatalogueAssetType[] = [
  {
    ...base, id: 'candidateLine', plain_name: 'Candidate line', plural: 'Candidate lines', category: 'network',
    components: ['Line'], functions: ['expansion'], only_for: ['expansion'], icon: 'line',
    symbols: { sld: 'line', map: 'line' }, colour: '--color-asset-candidate-line',
    ports: [port('bus0', 'From'), port('bus1', 'To')],
  },
  {
    ...base, id: 'shunt', plain_name: 'Shunt', plural: 'Shunts', category: 'network',
    components: ['ShuntImpedance'], functions: ['load_flow', 'short_circuit'], only_for: ['load_flow', 'short_circuit'],
    icon: 'shunt', colour: '--color-asset-shunt', ports: [port('bus', 'Connected to')],
  },
  {
    ...base, id: 'seriesReactor', plain_name: 'Series reactor', plural: 'Series reactors', category: 'network',
    components: ['Line'], functions: ['load_flow'], icon: 'series_reactor', colour: '--color-asset-series-reactor',
    ports: [port('bus0', 'From'), port('bus1', 'To')],
  },
  {
    ...base, id: 'tapTransformer', plain_name: 'Tap-changing transformer', plural: 'Tap-changing transformers', category: 'network',
    components: ['Transformer'], functions: ['load_flow'], icon: 'transformer', symbols: { sld: 'tap_transformer', map: 'tap_transformer' },
    colour: '--color-asset-tap-transformer',
    ports: [port('bus0', 'HV side'), port('bus1', 'LV side')],
  },
]

const svg = (id: string) => ReactDOMServer.renderToStaticMarkup(<>{glyph(id)}</>)

describe('plug-in contract: catalogue-only asset types draw with no code change', () => {
  afterEach(() => setAssetTypes([]))

  it('the fixture ids are unknown to the frontend taxonomy', () => {
    for (const t of FIXTURE) expect(assetTypeOf(t.id), t.id).toBeUndefined()
  })

  it.each(FIXTURE.map(t => [t.id, t] as const))('%s: SLD symbol, ports and colour token from its row', (_id, t) => {
    setAssetTypes(FIXTURE)
    const v = assetVisual(t.id, 'sld')
    expect(v.glyph).toBe(t.symbols?.sld ?? t.icon)
    expect(v.colour).toBe(`var(${t.colour})`)
    expect(v.ports.map(p => p.id)).toEqual(t.ports!.map(p => p.id))
  })

  it.each(FIXTURE.map(t => [t.id, t] as const))('%s: the map marker draws the same glyph in the same token', (_id, t) => {
    setAssetTypes(FIXTURE)
    const html = assetMarkerHtml(t.id, 2)
    expect(html).toContain(svg(t.symbols?.map ?? t.icon!))
    expect(html).toContain(`var(${t.colour})`)
    expect(html).toContain(`aria-label="${t.plain_name}"`)
  })

  it('an only_for type shows in full under its function lens and dims under another (UX GO 6)', () => {
    setAssetTypes(FIXTURE)
    const shunt = assetTypeRow(FIXTURE[1].id)
    expect(lensDims(shunt, 'load_flow')).toBe(false)
    expect(lensDims(shunt, 'adequacy')).toBe(true)
    const html = assetMarkerHtml(FIXTURE[1].id, 1, '', { needs: { blocking: false, names: ['x'], kind: 'k', words: 'w' }, dimmed: true })
    expect(html).toContain(`opacity:${LENS_DIM_OPACITY}`)
    expect(html).toContain('data-testid="asset-needs"')
    expect(html).toContain('var(--color-state-needs)')
    expect(assetMarkerHtml(FIXTURE[1].id, 1)).not.toContain('asset-needs')
  })

  it('an Assumed value draws the round dot in the Assumed tone at the bubble\'s bottom-right (exp-cat 04c)', () => {
    setAssetTypes(FIXTURE)
    const assumed = { names: ['Marginal cost'], words: 'Assumed: Marginal cost' }
    const html = assetMarkerHtml(FIXTURE[1].id, 1, '', { needs: null, dimmed: false, assumed })
    expect(html).toContain('data-testid="asset-assumed"')
    expect(html).toContain('var(--color-state-assumed)')
    expect(html).not.toContain('asset-needs')
    expect(assetMarkerHtml(FIXTURE[1].id, 1, '', { needs: null, dimmed: false })).not.toContain('asset-assumed')
  })

  it('a candidate draws dashed with the "+" badge until a solve builds it', () => {
    setAssetTypes(FIXTURE)
    expect(assetVisual('candidateLine', 'map', { candidate: true }).stroke.dash).not.toBeNull()
    expect(assetVisual('candidateLine', 'map', { candidate: true }).candidateBadge).toBe(true)
    expect(assetVisual('candidateLine', 'map', { candidate: true, built: true }).stroke.dash).toBeNull()
  })

  it('a palette tile with a new type\'s glyph draws as that type', () => {
    setAssetTypes(FIXTURE)
    expect(paletteTypeId('shunt')).toBe('shunt')
    expect(paletteTypeId('series_reactor')).toBe('seriesReactor')
  })
})
