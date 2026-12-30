// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-27 shots: a temporary page under the frontend (removed in `finally`), filled-in figures, the app's own sentences.
// Run: node shoot-e27.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5239
const html = path.join(FE, 'src/harnessE27.tmp.html'), tsx = path.join(FE, 'src/harnessE27.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE27.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { resultsApi } from './api/simulation'
import { MarginLoopPanel } from './pages/results/MarginLoopPanel'
const q = new URLSearchParams(location.search), running = q.get('view') === 'drawing'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' } as never)
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = async () => null
const MC = {"engine": "mc", "fidelity": "sequential_mc", "lole_hours": 1.982, "lole_ci": [1.943, 2.021], "eue_mwh": 14.2, "eue_ci": [13.9, 14.5], "n_samples": 256000, "by_period": {}, "converged": false, "goal": {"verdict": "not_confident", "confident": false, "event_h": 0.0004, "settle_draws": 2300000, "settle_reason": null, "limit_draws": 256000, "range_h": [1.943, 2.021]}}
const row = (m, cost, mc) => ({ lever_value: m, solve_status: 'ok', condition: 'optimal', cost_eur: cost, ens_mwh: 0, firm_mw: 120, binding: true, plateau: false, mc })
const near = row(0.182, 4_310_000, MC)
const missed = row(0.15, 4_190_000, { ...MC, lole_hours: 3.4, lole_ci: [2.90, null], n_samples: 4000, goal: { ...MC.goal, verdict: 'miss' } })
Object.assign(resultsApi, { getMarginLoop: async () => ({
  study: 'margin_loop', lever: 'reserve_margin', lever_label: 'planning reserve margin', lever_unit: '%', target_lole_h: 2, basis: 'hours_per_year', horizon_years: 1,
  draws: 500, draws_limit: 256000, seed: 0, margin0: 0.15, margin_tight: 0.14, margin_ceiling: 0.6, max_solves: 8, restore: 'base', base_restored: !running, base_restore_status: running ? null : 'not_needed (private copy)', confident: false,
  resolution_floor_h: 0.000004, warning: '', error: null, started_at: 1, final: null, iterations: running ? [missed] : [missed, near], solves_used: running ? 1 : 2,
  status: running ? 'running' : 'not_confident', nearest: running ? null : near, verdict: running ? null : "Not decided: after 256,000 draws, the most the loop makes for one plan, it can't be said whether the plan at a reserve margin of 18.2% meets the goal of at most 2 h of shortfall. Its estimate is 1.98 h, almost surely between 1.94 and 2.02 h. About 2,300,000 draws would decide it. Plan a little more supply, or allow more shortfall. The study ran on a copy, so your network is unchanged and does not hold that plan.",
  drawing: running ? { draws: 12250, expected_draws: 32000, limit_draws: 256000, seconds_left: 45, seconds_left_at_most: 560 } : null,
}) })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3"><MarginLoopPanel /></div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE27.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, clicks, wait) => {
    const p = await (await b.newContext({ viewport: { width: 800, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.route(/reliability_goal$/, r => r.fulfill({ json: { target_lole_h: { value: 2, source: 'stored' }, ens_cap_permyriad: { value: null, source: 'default' },
      mc_draws: { value: 500, source: 'stored' }, site_archetype: { value: 'off_grid', source: 'stored' } } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE27.tmp.html?view=${view}&theme=${theme}`)
    try {
      for (const c of clicks) await p.click(c, { timeout: 60000 })
      await p.waitForSelector(wait, { timeout: 60000 })
    } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}.png`) })
    await p.context().close()
  }
  await Promise.all([
    shoot('loop-drawing', 'drawing', 'light', ['[data-testid=margin-loop-toggle]'], '[data-testid=margin-loop-drawing]'),
    shoot('loop-not-decided', 'undecided', 'dark', ['[data-testid=margin-loop-toggle]'], '[data-testid=margin-loop-verdict]'),
  ])
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
