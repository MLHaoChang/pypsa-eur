// The map's one asset marker (expert-catalogue spec §5.2): an asset type's
// glyph and colour token from `assetVisual(typeId, 'map')`, so a catalogue type
// draws on the map with no code here. Leaflet-free (pages/MapCanvas.tsx wraps
// it in a divIcon), so tests and the parity sheet render it as well.
//
// The glyph is rendered to static SVG markup; it paints in `currentColor`, and
// the colour is a var() token, which resolves once Leaflet inserts the HTML into
// the live DOM, so a theme toggle repaints it with no re-render.
import ReactDOMServer from 'react-dom/server'
import { glyph } from './glyphs'
import { assetVisual, assetTypeRow } from './visuals'
import { LENS_DIM_OPACITY } from './assetStates'
import { AssumedDot, NeedsTriangle } from './StateMarks'
import type { AssetMark } from './CanvasStates'

const escapeHtml = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/**
 * The bubble's HTML: glyph, count and, while results are on, `extraHtml` (the dispatch).
 * `mark`: the needs-input triangle at its top-left corner and the Assumed dot at
 * its bottom-right (their words go in the marker's tooltip) and the lens dimming (canvas/assetStates).
 */
export function assetMarkerHtml(typeId: string, count: number, extraHtml = '', mark?: AssetMark | null): string {
  const v = assetVisual(typeId, 'map')
  const colour = escapeHtml(v.colour)
  const name = assetTypeRow(typeId)?.plain_name ?? typeId
  const iconSvg = ReactDOMServer.renderToStaticMarkup(
    <span role="img" aria-label={name} style={{ color: v.colour, display: 'inline-flex' }}>{glyph(v.glyph)}</span>,
  )
  const needs = mark?.needs
    ? `<span data-testid="asset-needs" style="position:absolute;top:-7px;left:-6px;display:inline-flex">${
      ReactDOMServer.renderToStaticMarkup(<NeedsTriangle blocking={mark.needs.blocking} size={12} />)}</span>`
    : ''
  const assumed = mark?.assumed
    ? `<span data-testid="asset-assumed" style="position:absolute;bottom:-4px;right:-4px;display:inline-flex">${
      ReactDOMServer.renderToStaticMarkup(<AssumedDot size={9} />)}</span>`
    : ''
  const dim = mark?.dimmed ? `opacity:${LENS_DIM_OPACITY};` : ''
  return `<div data-asset-type="${escapeHtml(typeId)}"${mark?.dimmed ? ' data-lens-dimmed="true"' : ''} style="position:relative;${dim}display:flex;align-items:center;gap:4px;padding:3px 7px;background:var(--color-surface);border:1.5px solid ${colour};border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,0.15);cursor:pointer;font-size:10px;font-weight:600;color:${colour};white-space:nowrap;">
      ${iconSvg}
      <span>${count}</span>
      ${extraHtml}
      ${needs}
      ${assumed}
    </div>`
}
