// LG-05 PR2 shots: the island load-flow card with the cable resistance sentence, both sentences of a 50/60 Hz mix,
// the plain line for a recorded basis this version does not read (GK A W1), and without (Guided, light).
// Component harness: a temporary harness page under pypsa-gui/frontend/src is served by vite and removed in
// `finally`. report.json beside this script holds one static_flow table shaped by the backend's _table and
// the sentence from gridspine.static.cable_r.display_note. Run: node shoot.mjs, then scripts/coord/shots.sh.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const FE_ = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../pypsa-gui/frontend')
const require = createRequire(path.join(FE_, 'package.json'))
const { chromium } = require('playwright')

const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = FE_
const PORT = 5234
const html = path.join(FE, 'src/harnessLg05.tmp.html')
const tsx = path.join(FE, 'src/harnessLg05.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnessLg05.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import './index.css'
import { useUIStore } from './store/uiStore'
import { IslandReportView } from './pages/CampusIslandSection'
import data from '../../../${path.relative(path.resolve(FE, '../..'), path.join(OUT, 'report.json'))}'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = 'light'
useUIStore.setState({ uiMode: 'guided', currentProject: 'Demo' })
const line = ({ '1': data.basis, mixed: data.basis_mixed, unread: data.basis_unread } as any)[q.get('basis') ?? '']
const report = line
  ? { ...data.plain, tables: data.plain.tables.map((t: any) => ({ ...t, cable_r_basis: line })) }
  : data.plain
createRoot(document.getElementById('root')!).render(
  <div id="frame" style={{ width: 900 }} className="bg-bg text-text px-6 py-4"><IslandReportView report={report} /></div>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessLg05.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const [basis, name] of [['1', 'with-sentence'], ['mixed', 'with-mixed-sentences'], ['unread', 'with-unread-basis'], ['0', 'without-sentence']]) {
    const ctx = await b.newContext({ viewport: { width: 1000, height: 800 }, deviceScaleFactor: 2 })
    const p = await ctx.newPage()
    p.on('pageerror', e => console.log('pageerror', e.message.slice(0, 300)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessLg05.tmp.html?basis=${basis}`)
    await p.waitForSelector('[data-testid=island-table-static_flow]')
    await p.waitForTimeout(500)
    await p.locator('[data-testid=island-table-static_flow]').screenshot({ path: path.join(OUT, `island-flow-${name}-guided-light.png`) })
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
