// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4 PR 1 shots: a temporary page under the frontend (removed in `finally`), the API's answers replaced in the page.
// Run: node shoot-rare-outages.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5236
const html = path.join(FE, 'src/harnessE4.tmp.html'), tsx = path.join(FE, 'src/harnessE4.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE4.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from './pages/hubDesign/hubDesignStore'
import { REPORT, review } from './pages/hubDesign/testFixtures'
import { resultsApi, simulationApi } from './api/simulation'
import { ResultsCard } from './pages/hubDesign/cards/ResultsCard'
import { McPanel } from './pages/results/McPanel'
import { EhReferenceDesignPanel } from './pages/results/EhReferenceDesignPanel'
import SummaryTab from './pages/results/SummaryTab'
import { ResultsFilterProvider } from './pages/results/filterContext'
import * as displayed from './api/displayedResults'
import { displayedFromRoutes } from './test/displayedFromRoutes'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: view === 'card' ? 'guided' : 'expert', currentProject: 'Demo' } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' } as never)
const corrected = q.get('corrected') === '1'
const clock = { step_hours: [3], stores_weight_hours: [3], notes: [
  'The time steps are 3 h long. Within a step, only the time without supply counts as lost load.',
  'The repair of “Pump” is shorter than the 3 h step. Each of its outages lasts at least one step here, and its total outage time is unchanged.'] }
const cert = { status: 'ok', payload: { metric: 'mc_lole', verdict: 'pass', target_lole_h: 3, mc_lole_h: 1.9, lole_h_per_year: 1.9, lole_h_per_horizon: 1.9,
  target_lole_h_per_horizon: 3, horizon_years: 1, lole_ci: [1.5, 2.3], eue_mwh: 12.4, eue_ci: [9.8, 15], n_samples: 2000, draws: 2000, draws_requested: 2000, converged: true,
  ens_met: true, confident: true, met_on_mean: true, resolution_floor_h: 0.0015, time_basis: 'hours_per_year', engine: 'mc', fidelity: 'sequential_mc', clock } }
const report = { ...REPORT, certified: true, mc_lole_h: 1.9, sections: { ...REPORT.sections, certification: view === 'eh' && !corrected ? cert : REPORT.sections.certification } }
const marks = { edited_since_study: q.get('edited') === '1', ...(corrected ? { corrected_since_study: true } : {}) }
const never = async () => null
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = never
Object.assign(resultsApi, {
  getEhStudy: async () => ({ status: 'done', study: 'eh_study', archetype: 'weak_flexible', report, ...marks }),
  getEhReview: async () => review({ stale: corrected } as never),
  getEhReferenceDesign: async () => ({ ...report, stale: false, ...marks }),
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getMc: async () => ({ status: 'done', error: null, started_at: 1, finished_at: 2, result: { engine: 'mc', fidelity: 'sequential_mc', elcc: [], warning: '',
    metrics: { lole_hours: 9.32, lole_ci: [9.11, 9.54], eue_mwh: 412.5, eue_ci: [388.1, 437], by_period: {}, n_samples: 500, converged: true,
      time_basis: 'hours_per_year', horizon_years: 1, resolution_floor_h: 0.006, clock } } }),
})
if (view === 'summary') {
  Object.assign(displayed.displayedResultsApi, displayedFromRoutes(displayed).displayedResultsApi)
  Object.assign(resultsApi, {
    getCostBreakdown: async () => ({ capex: 9e6, capex_expansion: 3e6, opex: 1e6, total: 1e7, by_period: [] }),
    getEmissions: async () => ({ total_tCO2: 2500, caps: [], by_period: [] }),
    getStatistics: async () => [{ level_0: 'Generator', level_1: 'solar', 'Optimal Capacity': 120, 'Installed Capacity': 20 }],
    getAdequacy: async () => ({ target: { system: { achieved_ens_mwh: 0, cap_mwh: 382.44 } } }),
  })
  Object.assign(simulationApi, { getStatus: async () => ({ status: 'completed', condition: 'optimal', objective: 7.7e6, solve_time: 3.4, dispatch: 'none' }) })
}
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {view === 'card' ? <ResultsCard /> : view === 'mc' ? <McPanel /> : view === 'summary' ? <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: null }}><SummaryTab onOpenTab={() => {}} /></ResultsFilterProvider> : <EhReferenceDesignPanel />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE4.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, corrected, toggle, wait, crop, edited = 0) => {
    const p = await (await b.newContext({ viewport: { width: 800, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE4.tmp.html?view=${view}&theme=${theme}&corrected=${corrected ? 1 : 0}&edited=${edited}`)
    try {
      if (toggle) await p.click(toggle, { timeout: 60000 })
      await p.waitForSelector(wait, { timeout: 60000 })
    } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    const box = await p.locator(wait).first().boundingBox().catch(() => null)
    const top = Math.max(0, (box?.y ?? 0) + (await p.evaluate(() => scrollY)) - crop)
    await p.setViewportSize({ width: 800, height: 4000 }); await p.waitForTimeout(200)
    await p.screenshot({ path: path.join(OUT, `${name}.png`), clip: { x: 0, y: top, width: 784, height: 620 } })
    await p.context().close()
  }
  await Promise.all([
    shoot('mc-panel-step-note', 'mc', 'light', false, '[data-testid=mc-panel-toggle], button', '[data-testid*=clock], [data-testid*=step]', 380),
    shoot('certification-step-note', 'eh', 'light', false, '[data-testid=eh-reference-design-toggle]', '[data-testid*=clock], [data-testid*=step-note]', 380),
    shoot('study-panel-corrected', 'eh', 'light', true, '[data-testid=eh-reference-design-toggle]', '[data-testid=eh-report-stale]', 300),
    shoot('results-card-corrected-light', 'card', 'light', true, null, '[data-testid=hub-results-edited]', 80),
    shoot('results-card-corrected-dark', 'card', 'dark', true, null, '[data-testid=hub-results-edited]', 80),
    shoot('results-card-corrected-edited', 'card', 'light', true, null, '[data-testid=hub-results-edited]', 80, 1),
    shoot('summary-corrected-dark', 'summary', 'dark', true, null, '[data-testid=summary-row-corrected]', 320),
  ])
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
