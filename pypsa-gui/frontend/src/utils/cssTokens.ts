// CSS custom properties for code that draws colours (expert-catalogue 04,
// spec §5.1). React-free, so the shared asset taxonomy (utils/assetTypes.ts,
// main-bundle-safe) and the 3D library can read a type's colour token too;
// canvas/visuals.ts re-exports these for the canvases.

/** `--color-asset-<kebab id>`: the backend's rule for an asset type's colour token. */
export const assetColourToken = (typeId: string): string =>
  `--color-asset-${typeId.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()}`

export const categoryColourToken = (category: string): string => `--color-asset-category-${category || 'site'}`

/** `var(--token)`. */
export const cssVar = (token: string): string => `var(${token})`

/** A colour at `pct` % over transparent, for tints and halos (replaces the `${hex}22` suffix). */
export const tint = (colour: string, pct: number): string => `color-mix(in srgb, ${colour} ${pct}%, transparent)`

let tokenTheme: string | undefined
const tokenCache = new Map<string, string>()

/**
 * The resolved value of a CSS custom property on the document root, for code
 * that cannot use var() (three.js materials, canvas fills). Cached per theme:
 * a theme toggle changes `<html data-theme>`, which empties the cache, so
 * callers that re-render on `useThemeTick()` read the new value. `fallback`
 * when the token is unset (tests, no stylesheet yet); that is never cached.
 */
export function readToken(token: string, fallback = ''): string {
  if (typeof document === 'undefined') return fallback
  const theme = document.documentElement.dataset.theme ?? ''
  if (theme !== tokenTheme) { tokenCache.clear(); tokenTheme = theme }
  let v = tokenCache.get(token)
  if (v === undefined) {
    v = getComputedStyle(document.documentElement).getPropertyValue(token).trim()
    // An unset token is not cached: a read before the stylesheet arrives (the
    // taxonomy is imported ahead of index.css) must not stick for the theme.
    if (v) tokenCache.set(token, v)
  }
  return v || fallback
}

/**
 * A colour for three.js or a canvas fill: a `--token` name resolves through
 * `readToken` (grey when unset), any other string is already a colour.
 */
export const colourOf = (v: string): string => (v.startsWith('--') ? readToken(v, 'gray') : v)
