// The closed glyph set (expert-catalogue spec §5.2). Every asset type names a
// glyph id in the Parameter catalogue (`icon`, `symbols.sld`, `symbols.map`);
// the palette tile, the SLD node, the map marker and the 3D label draw the same
// one from here. A new glyph is one entry in GLYPHS plus its id in glyphIds.json:
// the record is typed exhaustively, glyphs.test.ts pins it to the JSON list, and
// backend/tests/test_catalogue_glyphs.py pins the catalogue to the same list.
import type React from 'react'
import { Box, Factory, Server, Sun, Waypoints } from 'lucide-react'
import { PALETTE_GLYPHS } from './palette'
import { IEC_GLYPHS } from './iec'

export type GlyphId =
  | keyof typeof PALETTE_GLYPHS
  | keyof typeof IEC_GLYPHS
  | 'sun' | 'box' | 'factory' | 'server' | 'waypoints'

export const GLYPHS: Readonly<Record<GlyphId, React.ReactNode>> = {
  ...PALETTE_GLYPHS,
  ...IEC_GLYPHS,
  sun: <Sun size={14} />, box: <Box size={14} />, factory: <Factory size={14} />, server: <Server size={14} />, waypoints: <Waypoints size={14} />,
}

/** The glyph a type falls back to when its id is not in the set (a catalogue newer than this build). */
export const FALLBACK_GLYPH: GlyphId = 'box'

export const isGlyphId = (id: string | null | undefined): id is GlyphId =>
  typeof id === 'string' && Object.prototype.hasOwnProperty.call(GLYPHS, id)

/** The glyph node for an id; the fallback glyph for an unknown one. */
export const glyph = (id: string | null | undefined): React.ReactNode => GLYPHS[isGlyphId(id) ? id : FALLBACK_GLYPH]
