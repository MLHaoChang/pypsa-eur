// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-14 shots: a temporary page under the frontend (removed in `finally`), the API's answers replaced in the page.
// Run: node shoot.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5237
const html = path.join(FE, 'src/harnessE414.tmp.html'), tsx = path.join(FE, 'src/harnessE414.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE414.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { resultsApi } from './api/simulation'
import { McPanel } from './pages/results/McPanel'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: q.get('mode') ?? 'expert', currentProject: 'Demo' } as never)
const miss = q.get('case') === 'miss', other = q.get('case') === 'other', both = q.get('case') === 'both', edited = q.get('case') === 'edited'
const row = { link: 'tie', site_bus: 'hub', grid_bus: 'grid', site_mark: other ? 'hall' : 'hub', grid_mark: 'grid', hub_study_differs: other,
  site_critical: both ? ['hub'] : [], grid_critical: both ? ['grid', 'town'] : [],
  text: 'This figure takes “hub” as the site and “grid” as the grid side, because ' + (both ? 'both sides have a critical bus and ' : '') + 'the link “tie” is drawn from “grid” to “hub”. If that is wrong, the figure is wrong too.' }
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = async () => null
Object.assign(resultsApi, {
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getMc: async () => ({ status: 'done', error: null, started_at: 1, finished_at: 2, edited_since_study: edited, sites_marked: edited ? ['tie'] : [],
    result: { engine: 'mc', fidelity: 'sequential_mc', elcc: [], warning: '',
    goal: { target_lole_h: 10, verdict: miss ? 'miss' : 'pass', settle_draws: null, target_source: 'stored' },
    metrics: { lole_hours: miss ? 12.4 : 4.24, lole_ci: miss ? [12.1, 12.7] : [4.05, 4.43], eue_mwh: 27.5, eue_ci: [25.9, 29.1], by_period: {}, n_samples: 500, converged: true,
      time_basis: 'hours_per_year', horizon_years: 1, resolution_floor_h: 0.006, site_assumed: [row] } } }),
})
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text p-3"><McPanel /></div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE414.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const [name, mode, theme, kase] of [['expert-goal-met', 'expert', 'light', 'met'], ['expert-goal-missed-dark', 'expert', 'dark', 'miss'], ['guided-note', 'guided', 'light', 'other'], ['expert-after-the-click', 'expert', 'light', 'edited'], ['expert-critical-on-both-dark', 'expert', 'dark', 'both']]) {
    const p = await (await b.newContext({ viewport: { width: 800, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE414.tmp.html?mode=${mode}&theme=${theme}&case=${kase}`, { timeout: 240000 })
    await p.getByTestId('mc-toggle').click({ timeout: 60000 })
    const note = p.getByTestId('site-assumed'); await note.waitFor({ timeout: 20000 })
    const a = await p.getByTestId(kase === 'edited' ? 'mc-edited' : 'mc-metrics').boundingBox(), z = await note.boundingBox()
    await p.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true, clip: { x: 0, y: a.y - 8, width: 784, height: z.y + z.height - a.y + 20 } })
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
