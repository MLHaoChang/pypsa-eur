// One visual language for the canvases (expert-catalogue spec §5.1, issue 04).
// `assetVisual(typeId, view, state)` answers what an asset type looks like in a
// view (glyph, colour token, size, ports, stroke) from the Parameter catalogue's
// asset types, so the SLD, the map, 3D and the palette draw a type the same way
// and a new type needs no code here. Colours are CSS custom properties
// (`--color-asset-*`, index.css); code that cannot read var() (three.js, leaflet
// divIcon HTML, canvas fills) reads them through `readToken()`.
import { useEffect, useSyncExternalStore } from 'react'
import type { CatalogueAssetType, CataloguePort } from '../catalogue/api'
import { useCatalogue } from '../catalogue/useCatalogue'
import { iconNameOf } from '../utils/assetTypes'
import { FALLBACK_GLYPH, isGlyphId, type GlyphId } from './glyphs'

export type CanvasView = 'sld' | 'map' | 'site3d' | 'palette'

/** What the canvas knows about one asset right now; each flag draws the same way in every view. */
export interface AssetState {
  selected?: boolean
  hovered?: boolean
  /** A capacity-expansion option (extendable): dashed outline and a "+" badge. */
  candidate?: boolean
  /** After a solve, for a candidate: true built (solid), false not built (grey). */
  built?: boolean | null
  /** Switched off (`active` false): hatched. */
  outOfService?: boolean
}

export interface AssetVisual {
  typeId: string
  glyph: GlyphId
  /** The token name, `--color-asset-pv`. */
  colourToken: string
  /** `var(--color-asset-pv)`: usable wherever CSS is. */
  colour: string
  /** Glyph box in px for the view. */
  size: number
  /** The ports the type declares for this component class, in order. */
  ports: CataloguePort[]
  stroke: {
    /** `var(...)` colour of the outline: the type's, or grey for an unbuilt candidate. */
    colour: string
    width: number
    /** SVG / CSS dash pattern; null when solid. */
    dash: string | null
    /** Out of service: hatched fill. */
    hatch: boolean
  }
  /** Selection: the 2 px ink ring plus the soft accent halo (ui-cohesion CV2), null when not selected. */
  ring: string | null
  /** The "+" badge of a candidate that is not (yet) built. */
  candidateBadge: boolean
}

export const SIZE: Readonly<Record<CanvasView, number>> = { sld: 28, map: 22, site3d: 16, palette: 15 }

/** The ink ring plus the accent halo of a selected asset, on every carrier (ui-cohesion CV2, #1598). */
export const SELECTED_RING = '0 0 0 2px var(--color-text), 0 0 0 5px var(--color-state-halo)'
/** The candidate dash, the same in SLD outlines and map strokes. */
export const CANDIDATE_DASH = '4 3'
/** The out-of-service hatch, as a CSS background. */
export const HATCH = 'repeating-linear-gradient(135deg, var(--color-state-hatch) 0 1.5px, transparent 1.5px 5px)'

/** `--color-asset-<kebab id>`: the backend's rule for an asset type's colour token. */
export const assetColourToken = (typeId: string): string =>
  `--color-asset-${typeId.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()}`

export const categoryColourToken = (category: string): string => `--color-asset-category-${category || 'site'}`

/** `var(--token)`. */
export const cssVar = (token: string): string => `var(${token})`

/** A colour at `pct` % over transparent, for tints and halos (replaces the `${hex}22` suffix). */
export const tint = (colour: string, pct: number): string => `color-mix(in srgb, ${colour} ${pct}%, transparent)`

// ── The catalogue's asset types ───────────────────────────────────────────────
let TYPES_BY_ID: ReadonlyMap<string, CatalogueAssetType> = new Map()
let typesVersion = 0
const listeners = new Set<() => void>()

/** Hold the catalogue's asset types for `assetVisual` (a canvas root calls `useAssetTypes()`; tests call this). */
export function setAssetTypes(types: readonly CatalogueAssetType[]): void {
  TYPES_BY_ID = new Map(types.map(t => [t.id, t]))
  typesVersion += 1
  for (const l of listeners) l()
}

export const assetTypeRow = (typeId: string): CatalogueAssetType | undefined => TYPES_BY_ID.get(typeId)

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l) } }
const getVersion = () => typesVersion

/** Re-render when the asset types change (a node component; needs no query client). */
export const useAssetTypesVersion = (): number => useSyncExternalStore(subscribe, getVersion, getVersion)

/** Load the catalogue's asset types into `assetVisual` (once per canvas root). */
export function useAssetTypes(): void {
  const types = useCatalogue()?.asset_types
  useEffect(() => { if (types) setAssetTypes(types) }, [types])
}

function glyphOf(row: CatalogueAssetType | undefined, typeId: string, view: CanvasView): GlyphId {
  const sym = view === 'sld' || view === 'map' ? row?.symbols?.[view] : undefined
  if (isGlyphId(sym)) return sym
  if (isGlyphId(row?.icon)) return row.icon
  // Until the catalogue has loaded: the frontend taxonomy's icon for a known id.
  const own = iconNameOf(typeId)
  return own ?? FALLBACK_GLYPH
}

function colourTokenOf(row: CatalogueAssetType | undefined, typeId: string): string {
  if (row?.colour?.startsWith('--color-')) return row.colour
  if (row) return categoryColourToken(row.category)
  return iconNameOf(typeId) ? assetColourToken(typeId) : categoryColourToken('')
}

/**
 * How an asset type draws in a view. `component` narrows the ports to the ones
 * that class has (a data hall's Load has one port, its Link two). An id the
 * catalogue does not know draws with its category's colour and the fallback glyph.
 */
export function assetVisual(typeId: string, view: CanvasView, state: AssetState = {}, component?: string): AssetVisual {
  const row = TYPES_BY_ID.get(typeId)
  const colourToken = colourTokenOf(row, typeId)
  const colour = cssVar(colourToken)
  const unbuilt = !!state.candidate && state.built === false
  return {
    typeId,
    glyph: glyphOf(row, typeId, view),
    colourToken,
    colour,
    size: SIZE[view],
    ports: (row?.ports ?? []).filter(p => !component || !p.component || p.component === component),
    stroke: {
      colour: unbuilt ? cssVar('--color-state-unbuilt') : colour,
      width: state.selected ? 2 : 1.2,
      dash: state.candidate && state.built !== true ? CANDIDATE_DASH : null,
      hatch: !!state.outOfService,
    },
    ring: state.selected ? SELECTED_RING : null,
    candidateBadge: !!state.candidate && state.built !== true,
  }
}

// ── Tokens outside CSS ────────────────────────────────────────────────────────
let tokenTheme: string | undefined
const tokenCache = new Map<string, string>()

/**
 * The resolved value of a CSS custom property on the document root, for code
 * that cannot use var() (three.js materials, leaflet divIcon HTML, canvas
 * fills). Cached per theme: a theme toggle changes `<html data-theme>`, which
 * empties the cache, so callers that re-render on `useThemeTick()` read the new
 * value. `fallback` when the token is unset (tests, no stylesheet).
 */
export function readToken(token: string, fallback = ''): string {
  if (typeof document === 'undefined') return fallback
  const theme = document.documentElement.dataset.theme ?? ''
  if (theme !== tokenTheme) { tokenCache.clear(); tokenTheme = theme }
  let v = tokenCache.get(token)
  if (v === undefined) {
    v = getComputedStyle(document.documentElement).getPropertyValue(token).trim()
    tokenCache.set(token, v)
  }
  return v || fallback
}
