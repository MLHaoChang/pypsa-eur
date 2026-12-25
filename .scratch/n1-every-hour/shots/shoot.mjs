// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E9-01 shots: a temporary page under the frontend (removed in `finally`), the API's answers replaced in the page.
// state.json = {results, milp, row}: a real run of the data center template, read by the backend's own readers.
// Run: node shoot.mjs <state.json> <out dir>, then scripts/coord/shots.sh on the PNGs; commit only the .small.png copies.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), [STATE, OUT] = process.argv.slice(2)
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5238, NAME = 'harnessE901.tmp'
const html = path.join(FE, `src/${NAME}.html`), tsx = path.join(FE, `src/${NAME}.tsx`)
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/${NAME}.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import './App'
import { useUIStore } from './store/uiStore'
import { campusApi } from './api/campusElectrical'
import { gridspineApi } from './api/gridspine'
import CampusInvestmentSection from './pages/CampusInvestmentSection'
import { GridCodeTab } from './pages/results/GridStudyTabs'
import { GridReadinessScorecard, useScorecardOpen } from './components/gridReadiness/GridReadinessScorecard'
import { countFixture } from './components/gridReadiness/countFixture'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Data center' } as never)
useScorecardOpen.setState({ expert: true, guided: true } as never)
const given = ${fs.readFileSync(STATE, 'utf8')} as any
const old = view === 'gridcode'
const state = { campus_yaml: 'campus:', skipped: [], profiles: {}, settings: null, stale: false, hub_cost: null, hub_cost_reason: null, owner_assets_method: 'least_cost',
  owner_assets_unresolved: 0, results: { ...given.results, investment_out_of_date: old }, milp: { status: null, results: given.milp, stale: false } } as any
Object.assign(campusApi, { state: async () => state })
Object.assign(gridspineApi, { status: async () => { throw Object.assign(new Error('x'), { response: { status: 409 } }) } })
const ready = { schema: 1, profile: { id: 'p', title: 'EU RfG and DCC', error: null }, template_id: 'eh_datacenter', envelope: true, basis: 'advisory',
  summary: { pass: 0, warn: 0, fail: 1, unknown: 0, assumed: 1, red_flags: 1 }, count: countFixture(), rows: [given.row] } as any
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div style={{ width: 1000 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {view === 'purchases' ? <CampusInvestmentSection state={state} /> : view === 'gridcode' ? <GridCodeTab /> : <GridReadinessScorecard data={ready} mode="expert" />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/${NAME}.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const [name, view, theme, from, height] of [
    ['purchases-light', 'purchases', 'light', '[data-testid=campus-investment]', 520],
    ['joint-light', 'purchases', 'light', '[data-testid=campus-milp]', 420],
    ['grid-code-out-of-date-dark', 'gridcode', 'dark', '[data-testid=grid-code-out-of-date]', 520],
    ['readiness-row-dark', 'readiness', 'dark', 'text=Screening against', 330],
  ].filter(x => !process.argv[4] || process.argv[4].split(',').includes(x[0]))) {
    const p = await (await b.newContext({ viewport: { width: 1040, height: 1200 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/${NAME}.html?view=${view}&theme=${theme}`, { waitUntil: "commit" })
    if (view === 'readiness') await p.locator('button', { hasText: 'Source' }).first().click({ timeout: 240000 })
    const at = p.locator(from).first()
    try { await at.waitFor({ timeout: 240000 }) } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    const box = await at.boundingBox().catch(() => null)
    await p.setViewportSize({ width: 1040, height: 5000 }); await p.waitForTimeout(200)
    await p.screenshot({ path: path.join(OUT, `${name}.png`), clip: { x: 0, y: Math.max(0, (box?.y ?? 0) - 40), width: 1030, height } })
    await p.context().close()
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
