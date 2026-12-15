// Study-chain 09 shots: the step-2 card in Guided and Expert, light and dark, in four states (run, not run, out of date, error).
// Component harness (as 09a-ratings-text/shoot.mjs): a temporary page under pypsa-gui/frontend is served by vite and removed in `finally`.
// The API answers are mocked with a generic synthetic window (no project data). Run: node shoot.mjs
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../../pypsa-gui/frontend')
const PORT = 5236
const html = path.join(FE, 'src/harness09.tmp.html')
const tsx = path.join(FE, 'src/harness09.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness09.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { LoadSmoothingBlock } from './pages/hubDesign/cards/LoadSmoothingCard'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
const expert = (q.get('mode') ?? 'guided') === 'expert'
useUIStore.setState({ uiMode: expert ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 760, padding: 16 }} className="bg-bg text-text"><LoadSmoothingBlock expert={expert} /></div>
  </QueryClientProvider>)
`)

// A generic window: a 60 s step-and-ripple load at 0.1 s, smoothed by a ramp limit, the BESS taking the difference.
const N = 600, t = [...Array(N).keys()].map(i => i * 0.1)
const load = t.map(x => 40 + (x > 20 ? 14 : 0) + 3 * Math.sin(x * 1.7) + 1.5 * Math.sin(x * 5.3))
const poc = []; let y = load[0]
for (const l of load) { y += Math.max(-0.05, Math.min(0.05, (l - y) * 0.02)); poc.push(y) }
const bess = load.map((l, i) => l - poc[i])
const win = (index, event, snapshot) => ({ index, snapshot, event, resolution_s: 0.1, focus_s: null })
const row = (id, quantity, value, unit, source, note) => ({ id, quantity, value, unit, source, note })
const run = {
  state: 'current', digest: 'demo', ramp_as_run: 2, cutoff_hz: 0.2, soc_band: [0.2, 0.8], soc_source: 'assumed (generic engineering)',
  settings: { filter: 'lowpass', cutoff_hz: 0.2, band_low_hz: 0.01, band_high_hz: 2, recovery_s: 300, efficiency_store: 0.95, efficiency_dispatch: 0.95, soc_min_pu: 0.2, soc_max_pu: 0.8 },
  load_settings: { seed: 7, resolution_s: 0.1, n_windows: 4 },
  requirements: [
    row('power_mw', 'Power', 9.8, 'MW', 'simulated', 'largest battery power over the windows'),
    row('energy_mwh', 'Usable energy', 0.42, 'MWh', 'simulated', 'largest swing of the stored energy'),
    row('nameplate_mwh', 'Nameplate energy', 0.7, 'MWh', 'assumed', 'usable / state-of-charge band'),
    row('c_rate', 'C-rate', 14, '1/h', 'simulated', 'power / nameplate'),
    row('equivalent_cycles_per_year', 'Equivalent cycles per year', 18250, '1/yr', 'simulated', 'upper estimate from the worst-hour windows'),
    row('max_poc_ramp_mw_per_min', 'Largest ramp at the connection', 1.9, 'MW/min', 'simulated', 'below the connection ramp limit'),
  ],
  reconciliation: [], schedule_note: 's = 0 in every hour without a window (not simulated, so it moves no energy)', notes: [], source: 'simulated',
  windows: [win(0, 'peak hour', '2028-07-18T15:00:00'), win(1, 'job stop', '2028-07-18T02:00:00'), win(2, 'ramp up', '2028-01-03T09:00:00'), win(3, 'idle', '2028-02-03T09:00:00')],
}
const window0 = { index: 0, snapshot: '2028-07-18T15:00:00', event: 'peak hour', resolution_s: 0.1, points_total: N, points: N, bess_sign: 'x', units: {},
  series: { time_s: t, load_mw: load, poc_mw: poc, bess_mw: bess, energy_mwh: t.map(() => 0), soc_pu: t.map(() => 0.5) } }
const states = {
  run: { json: run },
  'not-run': { json: { state: 'none', message: 'm' } },
  stale: { json: { state: 'stale', reason: 'inputs_changed', message: 'm', ramp_as_run: 2 } },
  error: { status: 409, json: { detail: { error_kind: 'project_not_open', message: 'x' } } },
}

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness09.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  for (const [state, answer] of Object.entries(states)) for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const ctx = await b.newContext({ viewport: { width: 800, height: 900 }, deviceScaleFactor: 2 })
    const p = await ctx.newPage()
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing/windows/*', r => r.fulfill({ json: window0 }))
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing', r => r.fulfill({ status: answer.status ?? 200, json: answer.json }))
    p.on('console', m => m.type() === 'error' && console.log('console', state, m.text().slice(0, 160)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness09.tmp.html?mode=${mode}&theme=${theme}`)
    await p.waitForSelector(state === 'run' ? '[data-testid=load-smoothing-charts] .recharts-line' : '[data-testid=load-smoothing] [data-state], [data-testid=load-smoothing] p', { timeout: 20000 })
    await p.waitForTimeout(600)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${state}-${mode}-${theme}.png`) })
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
