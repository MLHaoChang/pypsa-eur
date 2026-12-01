// Glyph parity sheet generator (expert-catalogue 04a, UX 37 condition 2).
//   node .scratch/expert-catalogue/04a-tools/gen.mjs <asset_types.json> <outDir>
// Needs Vite running on :5173 (for the compiled index.css). asset_types.json is
// the catalogue's `asset_types` (routers.catalogue C.payload_bytes()).
import fs from 'node:fs'
import path from 'node:path'
import { execSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repo = path.resolve(here, '../../..')
const fe = path.join(repo, 'pypsa-gui/frontend')
const req = createRequire(path.join(fe, 'package.json'))
const [typesFile, outDir] = process.argv.slice(2)
fs.mkdirSync(outDir, { recursive: true })

// The old SLD AssetIcon, cut from the last master before 04a.
const old = execSync('git show de4bfca4:pypsa-gui/frontend/src/pages/TopologyCanvas.tsx', { cwd: repo, encoding: 'utf8' })
const a = old.indexOf('const H2_BUS_CARRIERS'), b = old.indexOf('const H2_NODE_COLORS')
fs.writeFileSync(path.join(here, '.old-asset-icon.tsx'),
  `type AssetCategory = 'Renewables' | 'Thermal' | 'Load' | 'Storage'\n${old.slice(a, b).replace('function AssetIcon', 'export function AssetIcon')}`)
const nm = path.join(here, 'node_modules')
if (!fs.existsSync(nm)) fs.symlinkSync(path.join(fe, 'node_modules'), nm)

const { createServer } = await import(req.resolve('vite'))
const vite = await createServer({ root: fe, configFile: path.join(fe, 'vite.config.ts'), server: { middlewareMode: true }, appType: 'custom', logLevel: 'error' })
const { chromium } = req('playwright')
try {
  const { sheet } = await vite.ssrLoadModule(path.join(here, 'sheet.tsx'))
  const css = await (await fetch('http://127.0.0.1:5173/src/index.css?direct')).text()
  const types = JSON.parse(fs.readFileSync(typesFile, 'utf8'))
  const browser = await chromium.launch()
  for (const theme of ['light', 'dark']) {
    const html = `<!doctype html><html data-theme="${theme}"><head><meta charset="utf-8"><style>${css}
      body{background:var(--color-bg);color:var(--color-text);font:12px Inter,system-ui,sans-serif;padding:16px;margin:0}
      h1{font-size:14px;margin:0 0 8px} table{border-collapse:collapse} td,th{border-bottom:1px solid var(--color-border);padding:4px 10px;text-align:left}
      tr.h th{padding-top:12px;color:var(--color-muted);font-weight:600} .g{width:28px;height:28px;display:flex;align-items:center;justify-content:center;border:1.2px solid currentColor;border-radius:6px}
      .none{color:var(--color-muted)} code{font:11px 'JetBrains Mono',monospace}</style></head>
      <body>${sheet(types, theme === 'dark')}</body></html>`
    const page = await browser.newPage({ viewport: { width: 760, height: 400 }, deviceScaleFactor: 1 })
    await page.setContent(html)
    const out = path.join(outDir, `glyph-parity-${theme}.png`)
    await page.screenshot({ path: out, fullPage: true })
    console.log(out)
  }
  await browser.close()
} finally {
  await vite.close()
  fs.rmSync(nm); fs.rmSync(path.join(here, '.old-asset-icon.tsx'))
}
