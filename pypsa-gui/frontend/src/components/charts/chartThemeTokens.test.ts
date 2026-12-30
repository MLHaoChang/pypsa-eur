// Palette guards for the chart tokens (ui-modern issue 02 slice 1, T1): every
// --color-carrier-* / --color-series-* reaches 3:1 on the surface and no two
// distinct colours are closer than ΔE 10, in both themes; the schematic reads
// the same tokens and holds no hex of its own (expert-catalogue 04); the
// canvases still on hex tables keep light hex that equals the light tokens.
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { CARRIER_LINK_COLORS } from '../../pages/topologyEdges'
import { destinationColor, seriesColour, sourceColor } from '../../pages/results/energyFlows'
import { carrierColour } from './chartTheme'

const css = readFileSync(resolve(__dirname, '../../index.css'), 'utf8')

const darkStart = css.indexOf(':root[data-theme="dark"],')
const darkEnd = css.indexOf('\n}', darkStart)
const lightCss = css.slice(0, darkStart)
const darkCss = css.slice(darkStart, darkEnd)

const declared = (src: string, name: string) =>
  [...src.matchAll(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`, 'g'))].map(m => m[1].toLowerCase()).pop()

const names = [...new Set([...lightCss.matchAll(/(--color-(?:carrier|series)-[\w-]+):/g)].map(m => m[1]))]
const light = new Map(names.map(n => [n, declared(lightCss, n)!]))
const dark = new Map(names.map(n => [n, declared(darkCss, n) ?? light.get(n)!]))
const surface = { light: declared(lightCss, '--color-bg')!, dark: declared(darkCss, '--color-bg')! }

const lin = (c: number) => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
const rgb = (h: string) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16))
const luminance = (h: string) => { const [r, g, b] = rgb(h).map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}
function lab(h: string): [number, number, number] {
  const [r, g, b] = rgb(h).map(lin)
  const xyz = [
    (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
    0.2126 * r + 0.7152 * g + 0.0722 * b,
    (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
  ].map(t => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116))
  return [116 * xyz[1] - 16, 500 * (xyz[0] - xyz[1]), 200 * (xyz[1] - xyz[2])]
}
const deltaE = (a: string, b: string) => Math.hypot(...lab(a).map((v, i) => v - lab(b)[i]) as [number, number, number])

describe.each([['light', light], ['dark', dark]] as const)('chart palette, %s theme', (theme, map) => {
  it('reads the tokens', () => {
    expect(names.length).toBeGreaterThan(20)
    for (const v of map.values()) expect(v).toMatch(/^#[0-9a-f]{6}$/)
  })

  it('every token reaches 3:1 on the surface', () => {
    const low = [...map].filter(([, v]) => contrast(v, surface[theme]) < 3).map(([n, v]) => `${n} ${v}`)
    expect(low).toEqual([])
  })

  it('no two distinct colours are closer than ΔE 10', () => {
    const entries = [...map]
    const close: string[] = []
    for (let i = 0; i < entries.length; i++) for (let j = i + 1; j < entries.length; j++) {
      const [[na, a], [nb, b]] = [entries[i], entries[j]]
      if (a !== b && deltaE(a, b) < 10) close.push(`${na} ${nb} ΔE ${deltaE(a, b).toFixed(1)}`)
    }
    expect(close).toEqual([])
  })
})

describe('canvas and Sankey colours read the tokens', () => {
  const tok = (k: string) => `--color-carrier-${k}`
  const tokenKey: Record<string, string> = {
    H2: 'h2', electrolysis: 'h2', 'H2 electrolysis': 'h2', heat: 'heat', gas: 'gas', CCGT: 'ccgt',
    OCGT: 'gas', battery: 'storage', DC: 'dc', HVDC: 'dc',
  }
  it('topologyEdges.CARRIER_LINK_COLORS: a chart carrier is its carrier token; every value is a declared token', () => {
    const bad = Object.entries(CARRIER_LINK_COLORS)
      .filter(([k, v]) => (tokenKey[k] && v !== tok(tokenKey[k])) || !css.includes(`${v}:`)).map(([k, v]) => `${k} ${v}`)
    expect(bad).toEqual([])
  })
  // Slice (c): the Sankey is greys + the red key, not carrier hues (K2).
  // Issue 04: one colour per carrier, on the diagram and the charts under it.
  it('the energy flow colours a source as the other results charts colour its carrier', () => {
    for (const c of ['solar', 'onwind', 'offwind-ac', 'gas', 'diesel', 'hydro'])
      expect(sourceColor(c, 0)).toBe(carrierColour(c, 0))
    expect(sourceColor('Grid import', 0)).toBe('var(--color-carrier-grid)')
    expect(sourceColor('diesel', 0)).toBe('var(--color-carrier-oil)')
    expect(sourceColor('Unattributed stored energy', 0)).toBe('var(--color-carrier-storage)')
    expect(seriesColour('supply', 'Tank discharge', 3)).toBe('var(--color-carrier-storage)')
  })
  it('Dispatch draws load in the load colour, on the stack, the group and the duration curve', () => {
    const src = readFileSync(resolve(__dirname, '../../pages/results/Dispatch.tsx'), 'utf8')
    expect([...src.matchAll(/^\s*Load:\s*\{ color: '([^']+)'/gm)].map(m => m[1]))
      .toEqual(['var(--color-carrier-load)', 'var(--color-carrier-load)'])
    expect(src).toContain("const LOAD_SERIES: DurationSeries = { key: 'load', name: 'Load', colour: carrierColour('load')")
  })
  it('a load has one colour, whatever its name; red is for losses', () => {
    for (const load of ['Load', 'DC hall', 'heat_load'])
      expect(seriesColour('demand', load, 0)).toBe(carrierColour('load'))
    expect(destinationColor('Losses')).toBe('var(--color-chart-key)')
    expect(destinationColor('Export')).toBe('var(--color-carrier-ror)')
  })
})

// Expert-catalogue 04 (spec §5.1): the canvas files hold no colour literal;
// colours come from index.css tokens through canvas/visuals.ts and
// utils/cssTokens.ts. That covers `pages/*Canvas.tsx`, `pages/topology*.ts` and
// all of `site3d/` (tests excepted). Comments are stripped first so a PR
// reference ("#1598") does not count.
describe('no hex literal in the canvas files', () => {
  const src = resolve(__dirname, '../..')
  const walk = (dir: string): string[] => readdirSync(resolve(src, dir), { withFileTypes: true })
    .flatMap(e => (e.isDirectory() ? walk(`${dir}/${e.name}`) : [`${dir}/${e.name}`]))
  const files = [
    ...readdirSync(resolve(src, 'pages')).filter(f => /^(\w*Canvas\.tsx|topology\w*\.ts)$/.test(f)).map(f => `pages/${f}`),
    ...walk('site3d').filter(f => /\.tsx?$/.test(f) && !/\.test\.tsx?$|__fixtures__/.test(f)),
  ]
  const code = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
  it('scans the schematic, the map, the 3D site and site3d/', () => {
    for (const f of ['pages/TopologyCanvas.tsx', 'pages/MapCanvas.tsx', 'pages/SiteCanvas.tsx', 'site3d/assetLibrary.ts']) expect(files).toContain(f)
  })
  it.each(files)('%s', f => {
    const hex = [...code(readFileSync(resolve(src, f), 'utf8')).matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(m => m[0])
    expect(hex).toEqual([])
  })
})

// CV1 (THEME-LIGHT-1 slice c): the canvas holds light hex; each has a dark
// partner in utils/themeColour.ts, and where a carrier token exists the partner
// is that token's dark value, so a chart and the canvas agree in both themes.
import { DARK_HEX } from '../../utils/themeColour'
import { ASSET_TYPES } from '../../utils/assetTypes'
import { assetColourToken } from '../../utils/cssTokens'

describe('canvas dark pairs', () => {
  const pairs: Array<[string, string]> = [
    ['gas', '#0369a1'], ['ccgt', '#0284c7'], ['h2', '#7c3aed'], ['storage', '#5b21b6'],
    ['grid', '#475569'], ['hydro', '#1e40af'], ['ror', '#0e7490'], ['nuclear', '#b91c1c'],
  ]
  it.each(pairs)('%s token dark value is the canvas dark partner', (key, lightHex) => {
    expect(lightHex).toBe(light.get(`--color-carrier-${key}`))
    expect(DARK_HEX[lightHex]).toBe(dark.get(`--color-carrier-${key}`))
  })
  it('every asset type colour is its catalogue token, declared in index.css', () => {
    const missing = ASSET_TYPES.filter(t => t.colourToken !== assetColourToken(t.id) || !css.includes(`${t.colourToken}:`)).map(t => `${t.id} ${t.colourToken}`)
    expect(missing).toEqual([])
  })
  it('every dark partner reaches 3:1 on the dark surface', () => {
    const low = Object.entries(DARK_HEX).filter(([, d]) => contrast(d, surface.dark) < 3).map(([l, d]) => `${l}->${d}`)
    expect(low).toEqual([])
  })
})

// Slice (c) greys: a ramp of its own (never drawn beside carrier hues), so it is
// held to 3:1 on the surface and ΔE ≥ 10 between neighbours, in both themes.
describe.each([['light', lightCss, surface.light], ['dark', darkCss, surface.dark]] as const)('chart greys, %s theme', (theme, src, bg) => {
  const greys = [1, 2, 3, 4].map(n => declared(src, `--color-chart-${n}`) ?? declared(lightCss, `--color-chart-${n}`)!)
  it('reach 3:1 on the surface', () => {
    expect(greys.filter(g => contrast(g, bg) < 3)).toEqual([])
  })
  it('stay ΔE 10 apart', () => {
    const close: string[] = []
    greys.forEach((a, i) => greys.slice(i + 1).forEach(b => { if (deltaE(a, b) < 10) close.push(`${a} ${b}`) }))
    expect(close).toEqual([])
  })
})
