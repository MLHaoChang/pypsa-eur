// Colour parity sheet (expert-catalogue 04b, CV1): per asset type, the colour
// the map legend and 3D drew before 04b (master's hex table) next to the
// palette tile, the SLD node, the map marker and the 3D colour after 04b, all
// from one catalogue token. Loaded by gen.mjs through Vite's SSR loader.
import { renderToStaticMarkup } from 'react-dom/server'
import { glyph } from '../../../pypsa-gui/frontend/src/canvas/glyphs'
import { assetMarkerHtml } from '../../../pypsa-gui/frontend/src/canvas/mapMarker'
import { assetVisual, paletteTypeId, setAssetTypes } from '../../../pypsa-gui/frontend/src/canvas/visuals'
import { PALETTE_SECTIONS_DATA } from '../../../pypsa-gui/frontend/src/layout/paletteData'

export function sheet(types: { id: string; plain_name?: string; internal?: boolean }[], oldHex: Record<string, string>, dark: boolean): string {
  setAssetTypes(types as never)
  const tiles = new Map<string, string>()
  for (const s of PALETTE_SECTIONS_DATA) for (const it of s.items) { const t = paletteTypeId(it.id); if (t && !tiles.has(t)) tiles.set(t, it.id) }
  const rows = types.filter(t => !t.internal).map(t => {
    const v = assetVisual(t.id, 'sld')
    const tile = tiles.get(t.id)
    return <tr key={t.id}>
      <td>{t.plain_name ?? t.id}<br /><code>{t.id}</code></td>
      <td>{oldHex[t.id] ? <span className="sw" style={{ background: oldHex[t.id] }} /> : <span className="none">—</span>}</td>
      <td>{tile ? <span className="tile" style={{ color: v.colour }}>{glyph(tile) as never}</span> : <span className="none">no tile</span>}</td>
      <td><div className="g" style={{ color: v.colour, borderColor: v.colour }}>{glyph(v.glyph) as never}</div></td>
      <td><div dangerouslySetInnerHTML={{ __html: assetMarkerHtml(t.id, 3) }} style={{ display: 'inline-block' }} /></td>
      <td><span className="sw" style={{ background: v.colour }} /></td>
      <td><code>{v.colourToken}</code></td>
    </tr>
  })
  return renderToStaticMarkup(<main><h1>Asset colours, one token per type · {dark ? 'dark' : 'light'}</h1>
    <table><thead><tr><th>Type</th><th>Before 04b (map legend, 3D)</th><th>Palette tile</th><th>SLD</th><th>Map marker</th><th>3D</th><th>Token</th></tr></thead>
      <tbody>{rows}</tbody></table></main>)
}
