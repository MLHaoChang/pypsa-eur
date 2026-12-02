// The icon for an asset type (utils/assetTypes.ts names them). The glyphs are
// the closed set in canvas/glyphs, so the palette, the schematic, the map and the
// 3D legend show the same glyph for the same type. Typed exhaustively: an icon
// name with no glyph fails to compile.
import type React from 'react'
import { GLYPHS } from '../canvas/glyphs'
import { iconNameOf, type AssetIconName } from './assetTypes'

export const ASSET_TYPE_ICONS: Readonly<Record<AssetIconName, React.ReactNode>> = GLYPHS

/** The icon node for an icon name. */
export const assetIcon = (name: AssetIconName): React.ReactNode => ASSET_TYPE_ICONS[name]

/** The icon node for an asset type id; null for an id the taxonomy does not know. */
export function iconFor(typeId: string): React.ReactNode {
  const name = iconNameOf(typeId)
  return name ? ASSET_TYPE_ICONS[name] : null
}
