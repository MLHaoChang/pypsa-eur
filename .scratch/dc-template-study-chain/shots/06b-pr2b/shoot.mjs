// Study-chain 06b PR2b shots: the Expert load profile settings form and the settings remedy, light and dark.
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
const PORT = 5248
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
const SET = {
  revision: 'r1', assumed: false, stored_invalid: false, stored: null,
  load: { seed: 7, resolution_s: 0.1, n_windows: 4, window_s: 600, cooling_time_constant_s: 120, aux_share: 0.3, burst_rate_per_s: 2, burst_share: 0.02, burst_mean_s: 1.5, noise_share: 0.01, noise_corr_s: 1 },
  smoothing: { filter: 'lowpass', cutoff_hz: null, band_low_hz: 0.01, band_high_hz: 2, recovery_s: 300, efficiency_store: null, efficiency_dispatch: null, soc_min_pu: null, soc_max_pu: null },
  defaults: { load: { resolution_s: 0.1, n_windows: 3, window_s: 600, cooling_time_constant_s: 120, aux_share: 0.3, burst_rate_per_s: 2, burst_share: 0.02, burst_mean_s: 1.5, noise_share: 0.01, noise_corr_s: 1 },
    smoothing: { filter: 'lowpass', cutoff_hz: null, band_low_hz: 0.01, band_high_hz: 2, recovery_s: 300, efficiency_store: null, efficiency_dispatch: null, soc_min_pu: null, soc_max_pu: null } },
  bounds: { load: { seed: { minimum: 0, nullable: false }, resolution_s: { minimum: 0.02, maximum: 1, nullable: false }, n_windows: { minimum: 1, maximum: 24, nullable: false },
      window_s: { exclusiveMinimum: 0, maximum: 3600, nullable: false }, cooling_time_constant_s: { exclusiveMinimum: 0, nullable: false }, aux_share: { minimum: 0, maximum: 1, nullable: false },
      burst_rate_per_s: { exclusiveMinimum: 0, maximum: 1000, nullable: false }, burst_share: { minimum: 0, maximum: 1, nullable: false }, burst_mean_s: { exclusiveMinimum: 0, maximum: 600, nullable: false },
      noise_share: { minimum: 0, maximum: 1, nullable: false }, noise_corr_s: { exclusiveMinimum: 0, maximum: 600, nullable: false } },
    smoothing: { filter: { enum: ['lowpass', 'band'], nullable: false }, cutoff_hz: { exclusiveMinimum: 0, maximum: 25, nullable: true }, band_low_hz: { exclusiveMinimum: 0, maximum: 25, nullable: false },
      band_high_hz: { exclusiveMinimum: 0, maximum: 25, nullable: false }, recovery_s: { exclusiveMinimum: 0, maximum: 3600, nullable: false }, efficiency_store: { exclusiveMinimum: 0, maximum: 1, nullable: true },
      efficiency_dispatch: { exclusiveMinimum: 0, maximum: 1, nullable: true }, soc_min_pu: { minimum: 0, exclusiveMaximum: 1, nullable: true }, soc_max_pu: { exclusiveMinimum: 0, maximum: 1, nullable: true } } },
}
const assumedSet = { ...SET, revision: 'none', assumed: true, load: { ...SET.load, seed: 1, n_windows: 3 } }
const invalidSet = { ...SET, revision: 'bad', stored_invalid: true, load: null, smoothing: null, stored: { load: { ...SET.load, resolution_s: 7 }, smoothing: SET.smoothing } }
const hiresSettings = { ...SET, workload: { utilisation: 'inference', workload_mix: { trough_share: 0.4, peak_share: 0.85, peak_hour: 20 } } }
const none = { state: 'none', message: 'm' }
const stale = { state: 'stale', reason: 'inputs_changed', message: 'm', ramp_as_run: 2 }
const rampUnknown = { state: 'stale', reason: 'ramp_unknown', message: 'm', ramp_as_run: null }
const unbuildable = { status: 422, json: { detail: { error_kind: 'load_profile_unbuildable', message: 'x' } } }
const stored = { status: 409, json: { detail: { error_kind: 'dc_hires_settings_stored_invalid', message: 'x' } } }
const NEVER = 'never'

// [name, mode, GET smoothing, POST run answer, click Generate first, GET settings]
const shots = [
  ['expert-assumed-not-run', 'expert', none, undefined, false, assumedSet],
  ['expert-current', 'expert', run, undefined, false, hiresSettings],
  ['expert-out-of-date', 'expert', stale, undefined, false, hiresSettings],
  ['expert-stored-invalid', 'expert', none, stored, true, invalidSet],
  ['guided-stored-invalid', 'guided', none, stored, true, invalidSet],
  ['expert-invalid-field', 'expert', run, undefined, false, hiresSettings, async p => { await p.fill('[data-testid=load-settings-load-n_windows]', '30') }],
  ['expert-409-reload', 'expert', run, undefined, false, hiresSettings, async p => {
    await p.fill('[data-testid=load-settings-load-n_windows]', '5'); await p.click('[data-testid=load-settings-save]')
    await p.waitForSelector('[data-testid=load-settings-reload]') }, { status: 409, json: { detail: { error_kind: 'dc_hires_settings_changed', message: 'x', field: 'base' } } }],
  ['expert-after-save', 'expert', run, undefined, false, hiresSettings, async p => {
    await p.fill('[data-testid=load-settings-load-n_windows]', '5'); await p.click('[data-testid=load-settings-save]')
    await p.waitForSelector('[data-testid=load-smoothing] [data-state=stale]') }, { status: 200, json: { ...SET, revision: 'r2', load: { ...SET.load, n_windows: 5 } }, afterSave: stale }],
]

let vite, b
try {
  vite = await createServer({ configFile: path.join(FE, 'vite.config.ts'), root: FE, logLevel: 'warn', plugins: [harness],
    server: { port: PORT, strictPort: true, host: '127.0.0.1', fs: { allow: [FE, OUT] } } })
  await vite.listen()
  b = await chromium.launch()
  for (const theme of ['light', 'dark']) for (const [name0, mode, state, post, click, settings, act, put] of shots) {
    const name = `${name0}-${theme}`
    const ctx = await b.newContext({ viewport: { width: 800, height: 1400 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing/windows/*', r => r.fulfill({ json: window0 }))
    let saved = false
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing', r => r.fulfill({ json: saved && put?.afterSave ? put.afterSave : state }))
    await p.route('**/api/campus-electrical/Demo/dc-load/hires-settings', r => {
      if (r.request().method() === 'PUT') { saved = true; return r.fulfill({ status: put?.status ?? 200, json: put?.json ?? settings }) }
      return r.fulfill({ json: settings })
    })
    await p.route('**/api/campus-electrical/Demo/dc-load/hires-run', r => {
      if (post === NEVER) return // never resolves
      return r.fulfill({ status: post?.status ?? 200, json: post?.json ?? { digest: 'demo', view: run } })
    })
    p.on('console', m => m.type() === 'error' && console.log('console', name, m.text().slice(0, 200)))
    p.on('pageerror', e => console.log('pageerror', name, String(e).slice(0, 200)))
    await p.goto(`http://127.0.0.1:${PORT}/src/__h06b.html?mode=${mode}&theme=${theme}`)
    await p.waitForSelector(state === run ? '[data-testid=load-smoothing-charts] .recharts-line' : '[data-testid=load-smoothing] [data-state]', { timeout: 30000 })
    if (mode === 'expert') await p.waitForSelector('[data-testid=load-settings]')
    if (click) {
      await p.click('[data-testid=load-smoothing-generate]')
      await p.waitForFunction(() => document.querySelector('[data-testid=load-smoothing-generate-status]')?.textContent?.trim())
    }
    if (act) await act(p)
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
