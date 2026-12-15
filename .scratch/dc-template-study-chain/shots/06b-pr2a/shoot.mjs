// Study-chain 06b PR2a shots: the step-2 load card's Generate button in Guided and Expert (light theme), ten states.
// Vite runs from pypsa-gui/frontend with its own config; a plugin serves this folder's harness.tsx and resolves its
// bare imports as if from the frontend, so nothing is written under pypsa-gui/. API answers are mocked. Run: node shoot.mjs
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../../../pypsa-gui/frontend')
const PORT = 5247
const { createServer } = await import(pathToFileURL(path.join(FE, 'node_modules/vite/dist/node/index.js')).href)

const harness = {
  name: 'harness-06b',
  enforce: 'pre',
  async resolveId(source, importer) {
    if (source.startsWith('@fe/')) return this.resolve(path.join(FE, source.slice(4)), importer, { skipSelf: true })
    if (importer?.startsWith(OUT) && !source.startsWith('.') && !source.startsWith('/') && !source.startsWith('\0'))
      return this.resolve(source, path.join(FE, 'src/main.tsx'), { skipSelf: true })
  },
  configureServer(server) {
    server.middlewares.use(async (req, res, next) => {
      if (!req.url?.startsWith('/src/__h06b.html')) return next()
      const html = await server.transformIndexHtml(req.url, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/@fs${path.join(OUT, 'harness.tsx')}"></script></body></html>`)
      res.setHeader('content-type', 'text/html'); res.end(html)
    })
  },
}

// The current run: the same generic synthetic window as dc09-load-smoothing/shoot.mjs.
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
const hiresSettings = { workload: { utilisation: 'inference', workload_mix: { trough_share: 0.4, peak_share: 0.85, peak_hour: 20 } } }
const none = { state: 'none', message: 'm' }
const stale = { state: 'stale', reason: 'inputs_changed', message: 'm', ramp_as_run: 2 }
const rampUnknown = { state: 'stale', reason: 'ramp_unknown', message: 'm', ramp_as_run: null }
const unbuildable = { status: 422, json: { detail: { error_kind: 'load_profile_unbuildable', message: 'x' } } }
const NEVER = 'never'

// [name, mode, GET smoothing answer, POST hires-run answer, click Generate first]
const shots = [
  ['guided-not-run', 'guided', none],
  ['expert-not-run', 'expert', none],
  ['guided-out-of-date', 'guided', stale],
  ['guided-ramp-unknown', 'guided', rampUnknown],
  ['expert-ramp-unknown', 'expert', rampUnknown],
  ['guided-running', 'guided', none, NEVER, true],
  ['guided-refusal-unbuildable', 'guided', none, unbuildable, true],
  ['expert-refusal-unbuildable', 'expert', none, unbuildable, true],
  ['guided-current', 'guided', run],
  ['expert-current', 'expert', run],
]

let vite, b
try {
  vite = await createServer({ configFile: path.join(FE, 'vite.config.ts'), root: FE, logLevel: 'warn', plugins: [harness],
    server: { port: PORT, strictPort: true, host: '127.0.0.1', fs: { allow: [FE, OUT] } } })
  await vite.listen()
  b = await chromium.launch()
  for (const [name, mode, state, post, click] of shots) {
    const ctx = await b.newContext({ viewport: { width: 800, height: 1400 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing/windows/*', r => r.fulfill({ json: window0 }))
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing', r => r.fulfill({ json: state }))
    await p.route('**/api/campus-electrical/Demo/dc-load/hires-settings', r => r.fulfill({ json: hiresSettings }))
    await p.route('**/api/campus-electrical/Demo/dc-load/hires-run', r => {
      if (post === NEVER) return // never resolves
      return r.fulfill({ status: post?.status ?? 200, json: post?.json ?? { digest: 'demo', view: run } })
    })
    p.on('console', m => m.type() === 'error' && console.log('console', name, m.text().slice(0, 200)))
    p.on('pageerror', e => console.log('pageerror', name, String(e).slice(0, 200)))
    await p.goto(`http://127.0.0.1:${PORT}/src/__h06b.html?mode=${mode}&theme=light`)
    await p.waitForSelector(state === run ? '[data-testid=load-smoothing-charts] .recharts-line' : '[data-testid=load-smoothing] [data-state]', { timeout: 30000 })
    if (mode === 'expert' && state === run) await p.waitForSelector('[data-testid=load-smoothing-workload]')
    if (click) {
      await p.click('[data-testid=load-smoothing-generate]')
      await p.waitForFunction(() => document.querySelector('[data-testid=load-smoothing-generate-status]')?.textContent?.trim())
    }
    await p.mouse.move(0, 0)
    await p.waitForTimeout(500)
    await p.locator('[data-testid=load-smoothing]').screenshot({ path: path.join(OUT, `${name}.png`) })
    console.log('shot', name)
    await ctx.close()
  }
} finally {
  await b?.close()
  await vite?.close()
}
