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

const escapeHtml = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** The bubble's HTML: glyph, count and, while results are on, `extraHtml` (the dispatch). */
export function assetMarkerHtml(typeId: string, count: number, extraHtml = ''): string {
  const v = assetVisual(typeId, 'map')
  const colour = escapeHtml(v.colour)
  const name = assetTypeRow(typeId)?.plain_name ?? typeId
  const iconSvg = ReactDOMServer.renderToStaticMarkup(
    <span role="img" aria-label={name} style={{ color: v.colour, display: 'inline-flex' }}>{glyph(v.glyph)}</span>,
  )
  return `<div data-asset-type="${escapeHtml(typeId)}" style="display:flex;align-items:center;gap:4px;padding:3px 7px;background:var(--color-surface);border:1.5px solid ${colour};border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,0.15);cursor:pointer;font-size:10px;font-weight:600;color:${colour};white-space:nowrap;">
      ${iconSvg}
      <span>${count}</span>
      ${extraHtml}
    </div>`
}
