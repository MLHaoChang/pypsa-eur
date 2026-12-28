// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-11 shots (a staged plan): a temporary page under the frontend (removed in `finally`), the API's answers replaced in the page.
// Run: node shoot.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5237
const html = path.join(FE, 'src/harnessE411.tmp.html'), tsx = path.join(FE, 'src/harnessE411.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE411.tmp.tsx"></script></body></html>`)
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
import { RamSummary } from './pages/results/RamSummary'
import { OverviewTab } from './pages/CompareView'
import { projectsApi } from './api/projects'
import { ResultsFilterProvider } from './pages/results/filterContext'
import * as displayed from './api/displayedResults'
import { displayedFromRoutes } from './test/displayedFromRoutes'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: view === 'card' ? 'guided' : 'expert', currentProject: 'Demo' } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' } as never)
const corrected = q.get('corrected') === '1'
const row = (period, years, lole, ci, verdict) => ({ period, years, lole_h_per_year: lole, lole_ci_h_per_year: ci, verdict })
const mc = view === 'mc'
const stages = [row('2030', 5, 0, [0, 0], 'pass'), row('2035', 10, 4.38, [4.21, 4.55], mc ? 'miss' : 'fail')]
const by_period = { 2030: { lole_hours: 0, lole_ci: [0, 0], eue_mwh: 0, eue_ci: [0, 0], years: 5 }, 2035: { lole_hours: 43.8, lole_ci: [42.1, 45.5], eue_mwh: 310, eue_ci: [298, 322], years: 10 } }
const cert = { status: 'ok', note: 'In the 2035 period: LOLE fails the target although the ENS target is met (spec decision 2)', payload: { metric: 'mc_lole', verdict: 'fail', target_lole_h: 3, mc_lole_h: 2.92,
  lole_h_per_year: 2.92, lole_h_per_horizon: 43.8, target_lole_h_per_horizon: 45, horizon_years: 15, lole_ci: [42.1, 45.5], eue_mwh: 310, eue_ci: [298, 322], n_samples: 2000, draws: 2000, draws_requested: 2000,
  converged: true, ens_met: true, confident: false, met_on_mean: false, resolution_floor_h: 0.0015, time_basis: 'hours_per_year', engine: 'mc', fidelity: 'sequential_mc', by_period, stages, worst_stage: stages[1] } }
const report = { ...REPORT, certified: false, mc_lole_h: 2.92, sections: { ...REPORT.sections, certification: cert } }
const cause = 'An app update corrected the reliability calculation after the study ran. The goal now has to be met in every period.'
const marks = { edited_since_study: q.get('edited') === '1', ...(corrected ? { corrected_since_study: true, corrected_since_text: cause } : {}) }
const never = async () => null
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = never
Object.assign(resultsApi, {
  getEhStudy: async () => ({ status: 'done', study: 'eh_study', archetype: 'weak_flexible', report, ...marks }),
  getEhReview: async () => { const r = review({ stale: corrected } as never) as any; return { ...r, summary: { ...r.summary, verdict: 'fail', target_lole_h: 3, mc_lole_h_per_year: 2.92, worst_stage: stages[1], stages } } },
  getEhReferenceDesign: async () => ({ ...report, stale: false, ...marks }),
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getMc: async () => ({ status: 'done', error: null, started_at: 1, finished_at: 2, result: { engine: 'mc', fidelity: 'sequential_mc', elcc: [], warning: '',
    goal: { target_lole_h: 3, target_source: 'stored', verdict: 'miss', confident: true, settle_draws: null, settle_reason: null, stages, worst_stage: stages[1] },
    metrics: { lole_hours: 43.8, lole_ci: [42.1, 45.5], eue_mwh: 310, eue_ci: [298, 322], by_period, n_samples: 2000, converged: true,
      time_basis: 'hours_per_horizon', horizon_years: 15, resolution_floor_h: 0.006 } } }),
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
const saved = over => ({ state: 'current', cost_at_target_eur: 1234567, period_basis: 'npv_multi_period', achieved_ens_permyriad: 0.4, ens_cap_permyriad: 1, mc_lole_h: 4.38, certified: false, worst_period: '2035', periods_unreadable: false, ...over })
const side = { Base: saved({}), 'More storage': saved({ cost_at_target_eur: 1534567, mc_lole_h: 1.9, certified: true }), Damaged: saved({ mc_lole_h: null, certified: null, worst_period: null, periods_unreadable: true }) }
Object.assign(projectsApi, {
  compareState: async p => ({ name: p, bus_count: 1, generator_count: 1, line_count: 0, load_count: 1, link_count: 0, storage_unit_count: 0, store_count: 0, snapshot_count: 2, installed_capacity_by_carrier: {}, optimised_capacity_by_carrier: null, storage_capacity_by_carrier: {}, store_capacity_by_carrier: {}, peak_demand_mw: 5, total_energy_mwh: 10, objective: null, solve_time: null, dispatch_status: 'none', eh_study: side[p] }),
  resultsSummary: async p => ({ project: p, has_solve: false, periods: [], capacity: { available: false, capacity_mw_by_carrier: {}, capex_meur_by_carrier: {}, new_capex_meur_by_carrier: {}, new_capacity_mw_by_carrier: {}, storage_mw_by_carrier: {}, storage_mwh_by_carrier: {}, new_storage_mw_by_carrier: {}, new_storage_mwh_by_carrier: {}, link_capacity_mw_by_carrier: {}, new_link_capacity_mw_by_carrier: {} } }),
})
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {view === 'card' ? <ResultsCard /> : view === 'mc' ? <McPanel /> : view === 'summary' ? <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: null }}><SummaryTab onOpenTab={() => {}} /></ResultsFilterProvider> : view === 'ram' ? <RamSummary spofCount={null} /> : view === 'compare' ? <OverviewTab a="Base" b="More storage" /> : view === 'compare-damaged' ? <OverviewTab a="Base" b="Damaged" /> : <EhReferenceDesignPanel />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE411.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, corrected, toggle, wait, crop, edited = 0) => {
    const p = await (await b.newContext({ viewport: { width: 800, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE411.tmp.html?view=${view}&theme=${theme}&corrected=${corrected ? 1 : 0}&edited=${edited}`)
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
  const list = '[data-testid=stage-goal-list]'
  for (const a of [
    ['guided-missed-light', 'card', 'light', false, null, list, 420],
    ['guided-missed-dark', 'card', 'dark', false, null, list, 420],
    ['mc-panel-missed', 'mc', 'light', false, '[data-testid=mc-panel-toggle], button', list, 300],
    ['study-panel-missed', 'eh', 'light', false, '[data-testid=eh-reference-design-toggle]', list, 300],
    ['guided-out-of-date', 'card', 'light', true, null, '[data-testid=hub-results-edited]', 80],
    ['summary-missed', 'summary', 'light', false, null, 'text=in the 2035 period', 420],
    ['reliability-summary-missed', 'ram', 'light', false, null, list, 200],
    ['compare-worst-period', 'compare', 'light', false, null, 'text=2035, the worst period', 260],
    ['compare-unreadable', 'compare-damaged', 'light', false, null, 'text=2035, the worst period', 260],
  ].filter(x => !process.argv[3] || process.argv[3].split(',').includes(x[0]))) await shoot(...a)
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
