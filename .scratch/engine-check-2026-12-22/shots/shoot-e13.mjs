// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-13 shots: a temporary page under the frontend (removed in `finally`), filled-in figures, the app's own sentences.
// Run: node shoot-e13.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5238
const html = path.join(FE, 'src/harnessE13.tmp.html'), tsx = path.join(FE, 'src/harnessE13.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE13.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from './pages/hubDesign/hubDesignStore'
import { REPORT, review } from './pages/hubDesign/testFixtures'
import { resultsApi } from './api/simulation'
import { ResultsCard } from './pages/hubDesign/cards/ResultsCard'
import { McPanel } from './pages/results/McPanel'
import { LoopPanel } from './pages/results/LoopPanel'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: (view === 'card' || view === 'met') ? 'guided' : 'expert', currentProject: 'Demo' } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' } as never)
const NEEDS = "a load can't be fully supplied without"
const HELD = \`The outages of “site_cable” are not counted, although \${NEEDS} it.\`
const BESIDE = \`Not counted: \${NEEDS} “site_cable”, which has no outage data. Enter its outage data and run again.\`
const REFUSED = "The loop did not start: outages of “hospital_feeder” (87.6 h/yr) cut off loads that must stay on, so no plant size on the grid's side can reach the goal of 1 h/yr. Add a second supply path or supply on the load's own side, use equipment with fewer outages, or allow more hours in the goal."
const report = { ...REPORT, certified: view === 'met', mc_lole_h: 0 }
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = async () => null
const said = view === 'met' ? { verdict: 'pass', feeds_without_rate_note: BESIDE }
  : { verdict: 'inconclusive', feeder_bound: { pockets: [], chained: [], uncounted: ['site_cable'], uncounted_text: HELD } }
Object.assign(resultsApi, {
  getEhStudy: async () => ({ status: 'done', study: 'eh_study', archetype: 'weak_flexible', report, edited_since_study: false }),
  getEhReview: async () => { const r = review({ stale: false } as never) as never as { summary: object }
    return { ...r, summary: { ...r.summary, mc_lole_h_per_year: 0, target_lole_h: 3, ...said } } },
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getMc: async () => ({ status: 'done', error: null, started_at: 1, finished_at: 2, result: { engine: 'mc', fidelity: 'sequential_mc', warning: '',
    elcc: [],
    goal: { target_lole_h: 3, target_source: 'stored', verdict: 'pass', confident: true, settle_draws: null, settle_reason: null, not_counted: BESIDE },
    metrics: { lole_hours: 0.42, lole_ci: [0.11, 0.73], eue_mwh: 1.5, eue_ci: [0.3, 2.7], by_period: {}, n_samples: 2000, converged: true,
      time_basis: 'hours_per_year', horizon_years: 1, resolution_floor_h: 0.0005 } } }),
  startCouplingLoop: async () => { throw { response: { status: 422, data: { detail: { error_kind: 'goal_out_of_reach', message: REFUSED } } }, isAxiosError: true } },
})
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {view === 'mc' ? <McPanel /> : view === 'loop' ? <LoopPanel /> : <ResultsCard />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE13.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, clicks, wait) => {
    const p = await (await b.newContext({ viewport: { width: 800, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.route(/reliability_goal$/, r => r.fulfill({ json: { target_lole_h: { value: view === 'loop' ? 1 : 3, source: 'stored' }, ens_cap_permyriad: { value: null, source: 'default' },
      mc_draws: { value: 2000, source: 'stored' }, site_archetype: { value: 'off_grid', source: 'stored' } } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE13.tmp.html?view=${view}&theme=${theme}`)
    try {
      for (const c of clicks) await p.click(c, { timeout: 60000 })
      await p.waitForSelector(wait, { timeout: 60000 })
    } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}.png`) })
    await p.context().close()
  }
  await Promise.all([
    shoot('not-decided-guided-dark', 'card', 'dark', [], 'text=Not decided'),
    shoot('goal-met-feeder-without-data-guided', 'met', 'light', [], 'text=Not counted'),
    shoot('goal-met-feeder-without-data-expert', 'mc', 'light', ['[data-testid=mc-panel-toggle], button'], '[data-testid=mc-goal-not-counted]'),
    shoot('loop-does-not-start', 'loop', 'light', ['[data-testid=loop-toggle]', '[data-testid=loop-run]'], '[data-testid=loop-not-started]'),
  ])
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
