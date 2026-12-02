// The closed glyph set (expert-catalogue spec §5.2): GLYPHS draws exactly the
// ids glyphIds.json lists (the backend pins the catalogue's glyph ids to the
// same list), each renders an svg, and an unknown id falls back.
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { FALLBACK_GLYPH, GLYPHS, glyph, isGlyphId } from '.'
import { ASSET_ICON_NAMES } from '../../utils/assetTypes'
import ids from './glyphIds.json'

describe('GLYPHS', () => {
  it('is exactly the closed set in glyphIds.json', () => {
    expect(Object.keys(GLYPHS).sort()).toEqual([...ids.ids].sort())
  })
  it('draws every glyph as an svg', () => {
    for (const id of ids.ids) expect(renderToStaticMarkup(<>{glyph(id)}</>), id).toMatch(/<svg/)
  })
  it('covers every icon the frontend taxonomy names', () => {
    expect(ASSET_ICON_NAMES.filter(n => !isGlyphId(n))).toEqual([])
  })
  it('has the IEC network glyphs', () => {
    for (const id of ['transformer', 'tap_transformer', 'shunt', 'series_reactor', 'switch']) expect(isGlyphId(id), id).toBe(true)
  })
  it('falls back for an id it does not know', () => {
    expect(isGlyphId('teapot')).toBe(false)
    expect(glyph('teapot')).toBe(GLYPHS[FALLBACK_GLYPH])
    expect(glyph(undefined)).toBe(GLYPHS[FALLBACK_GLYPH])
  })
})
