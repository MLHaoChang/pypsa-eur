// Colour parity sheet generator (expert-catalogue 04b, CV1).
//   node .scratch/expert-catalogue/04b-tools/gen.mjs <asset_types.json> <outDir>
// Needs Vite on :5173 (for the compiled index.css). asset_types.json is the
// catalogue's `asset_types` (GET /api/catalogue). "Before" reads the hex table
// of utils/assetTypes.ts on d43476d0 (master before 04b).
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
const old = execSync('git show d43476d0:pypsa-gui/frontend/src/utils/assetTypes.ts', { cwd: repo, encoding: 'utf8' })
const oldLight = Object.fromEntries([...old.matchAll(/\{ id: '(\w+)'[^}\n]*?color: '(#[0-9a-f]{6})'/g)].map(m => [m[1], m[2]]))
const theme = execSync('git show d43476d0:pypsa-gui/frontend/src/utils/themeColour.ts', { cwd: repo, encoding: 'utf8' })
const darkOf = Object.fromEntries([...theme.matchAll(/'(#[0-9a-f]{6})': '(#[0-9a-f]{6})'/g)].map(m => [m[1], m[2]]))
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
  for (const t of ['light', 'dark']) {
    const hex = Object.fromEntries(Object.entries(oldLight).map(([k, v]) => [k, t === 'dark' ? (darkOf[v] ?? v) : v]))
    const html = `<!doctype html><html data-theme="${t}"><head><meta charset="utf-8"><style>${css}
      body{background:var(--color-bg);color:var(--color-text);font:12px Inter,system-ui,sans-serif;padding:16px;margin:0}
      h1{font-size:14px;margin:0 0 8px} table{border-collapse:collapse} td,th{border-bottom:1px solid var(--color-border);padding:4px 10px;text-align:left;vertical-align:middle}
      .g{width:28px;height:28px;display:flex;align-items:center;justify-content:center;border:1.2px solid;border-radius:6px}
      .sw{display:inline-block;width:22px;height:14px;border-radius:3px} .tile{display:inline-flex}
      .none{color:var(--color-muted)} code{font:10px 'JetBrains Mono',monospace;color:var(--color-muted)}</style></head>
      <body>${sheet(types, hex, t === 'dark')}</body></html>`
    const page = await browser.newPage({ viewport: { width: 820, height: 400 }, deviceScaleFactor: 1 })
    await page.setContent(html)
    const out = path.join(outDir, `colour-parity-${t}.png`)
    await page.screenshot({ path: out, fullPage: true })
    console.log(out)
  }
  await browser.close()
} finally {
  await vite.close()
  fs.rmSync(nm)
}
