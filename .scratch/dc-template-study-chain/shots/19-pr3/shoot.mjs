// DC 19 PR 3 shots: the intent comparison section with the per-string reliability input and "Battery size and why",
// Guided and Expert, light and dark, in three states (sized + out of date, not sized, running).
// Component harness (as dc09-load-smoothing/shots/shoot.mjs): a temporary page under pypsa-gui/frontend is served by
// vite and removed in `finally`. Every API answer is a route mock with generic synthetic values; the battery tables
// are `bess_four_stage.size` output (src/pages/__fixtures__/bessRequirement.json). Run: node shoot.mjs
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = process.env.SHOTS_OUT ?? path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../pypsa-gui/frontend')
const PORT = 5241
const html = path.join(FE, 'src/harness19.tmp.html')
const tsx = path.join(FE, 'src/harness19.tmp.tsx')
const tables = JSON.parse(fs.readFileSync(path.join(FE, 'src/pages/__fixtures__/bessRequirement.json'), 'utf8'))
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness19.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import IntentComparisonSection from './pages/IntentComparisonSection'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: (q.get('mode') ?? 'guided') === 'expert' ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 900, padding: 16 }} className="bg-bg text-text"><IntentComparisonSection name="Demo" gridCode="eu_rfg_dcc_ce" /></div>
  </QueryClientProvider>)
`)

const sourced = (value, kind = 'assumed') => ({ value, source: 'generic engineering', kind })
const defaults = {
  link: { value: 'poc', source: 'project', kind: 'project' }, ramp_mw_per_min: sourced(4), pst_limit: sourced(0.8),
  envelope: sourced({ phases: [{}], max: { swing_mw: 20, oscillation_amplitude_mw: 5, oscillation_period_s: 2 } }, 'load_envelope'),
  pq: { x_pu: sourced(0.12), pf: sourced(0.95), pf_req: sourced(0.95), s_n_mva: sourced(40), p_cap_mw: sourced(40), statcom_capital_cost: sourced(11000) },
  grid_code: { value: 'eu_rfg_dcc_ce', title: 'EU RfG and DCC', source: 'saved' },
}
const row = intent => ({
  intent, status: 'converged', outcome: 'pass', verdict: '', cost_eur: 1.2e6, assets: { 'store:bess': { value: 30, unit: 'MWh' } },
  transformer_mva: 50, statcom_mvar: 8, checks: [{ name: 'escr', state: 'ok', value: null, limit: null, note: '' }],
  basis_note: 'same LP; UC/MIP options not reproduced', warnings: [], backup_autonomy_h: null, backup_energy_mwh: null,
})
const job = (status, progress, rows) => ({ job_id: 'j1', status, progress, rows, error: null })
const bess = (intents, over = {}) => ({ job_id: 'j1', status: 'done', error: null, finished_at: null, sidecars_changed: [],
  intents, out_of_date: [], could_not_check: [], ...over })
const two = job('done', { B: 'done', C: 'done' }, [row('B'), row('C')])
const states = {
  // Reliability left blank: stage 4 reads not sized.
  blank: { job: two, bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.no_reliability },
    { intent: 'C', outcome: 'pass', bess_requirement: tables.no_reliability }]) },
  // Partly filled: Compare off with one reason line (the form is typed in below).
  partly: { job: null, bess: null, fill: true },
  sized: { job: two, bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.no_shortfall },
    { intent: 'C', outcome: 'pass', bess_requirement: tables.no_shortfall }]) },
  shortfall: { job: two, bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.sized },
    { intent: 'C', outcome: 'pass', bess_requirement: tables.placeholder }]) },
  running: { job: job('running', { B: 'done', C: 'running', D: 'queued' }, [row('B')]),
    bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: { refused: 'string_reliability.q: 1.0 must be below 1' } }],
      { status: 'running' }) },
  stopped: { job: job('done', { B: 'done', C: 'done', D: 'done' }, [row('B'), { ...row('C'), status: 'aborted', outcome: 'aborted' }, { ...row('D'), status: 'failed', outcome: 'failed' }]),
    bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.no_shortfall },
      { intent: 'C', outcome: 'aborted', bess_requirement: null }, { intent: 'D', outcome: 'failed', bess_requirement: null }]) },
  outofdate: { job: two, bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.no_shortfall }],
    { out_of_date: ['the saved network changed since the comparison ran'] }) },
  couldnotcheck: { job: two, bess: bess([{ intent: 'B', outcome: 'pass', bess_requirement: tables.no_shortfall }],
    { could_not_check: ['the island sidecar could not be read, so a change to it is not known'],
      out_of_date: ['the saved network changed since the comparison ran'] }) },
}

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness19.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  for (const [state, s] of Object.entries(states)) for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const ctx = await b.newContext({ viewport: { width: 940, height: 1400 }, deviceScaleFactor: 2 })
    const p = await ctx.newPage()
    await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = new URL(r.request().url()).pathname
      if (u.endsWith('/intent-comparison/defaults')) return r.fulfill({ json: defaults })
      if (u.endsWith('/intent-comparison')) return r.fulfill({ json: s.job })
      if (u.endsWith('/bess-requirement')) return r.fulfill({ json: s.bess })
      if (u.endsWith('/control-settings')) return r.fulfill({ status: 404, json: { detail: 'none' } })
      if (u === '/api/projects' || u === '/api/projects/') return r.fulfill({ json: [{ name: 'Demo', settings: {} }] })
      if (u.includes('/links')) return r.fulfill({ json: [{ name: 'poc', bus0: 'grid', bus1: 'hub', p_min_pu: 0 }] })
      if (u.startsWith('/api/network/')) return r.fulfill({ json: [] })
      console.log('unmocked', u)
      return r.fulfill({ status: 404, json: {} })
    })
    p.on('console', m => m.type() === 'error' && console.log('console', state, m.text().slice(0, 160)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness19.tmp.html?mode=${mode}&theme=${theme}`)
    if (s.fill) {
      await p.waitForSelector('[data-testid=intent-in-critical]', { timeout: 20000 })
      for (const [k, v] of Object.entries({ critical: '80', sk: '1000', library: '50,100' })) await p.fill(`[data-testid=intent-in-${k}]`, v)
      await p.selectOption('[data-testid=intent-in-link]', 'poc')
      await p.fill('[data-testid=intent-rel-q]', '0.002')
      await p.getByLabel(/^B\. /).check(); await p.getByLabel(/^C\. /).check()
      await p.waitForSelector('[data-testid=intent-blocked]', { timeout: 5000 })
    } else {
      await p.waitForSelector('[data-testid=bess-why] [data-testid^=bess-why-]', { timeout: 20000 })
    }
    await p.waitForTimeout(600)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `19-pr3-${state}-${mode}-${theme}.png`) })
    // Legible crops (UX 2): the block itself at 1x in slices at most 800 px tall, light only.
    if (theme === 'light') {
      const targets = s.fill ? ['[data-testid=intent-string-rel]'] : ['[data-testid=bess-why]']
      if (state === 'blank' || s.fill) targets.unshift('[data-testid=intent-blocked], [data-testid=intent-string-rel]')
      let n = 0
      for (const sel of [...new Set(targets)]) {
        const boxes = await p.locator(sel).evaluateAll(els => els.map(e => { const r = e.getBoundingClientRect(); return [r.x, r.y + scrollY, r.width, r.height] }))
        const top = Math.min(...boxes.map(b => b[1])), bottom = Math.max(...boxes.map(b => b[1] + b[3]))
        for (let y = top; y < bottom; y += 780) {
          await p.screenshot({ path: path.join(OUT, `19-pr3-crop-${state}-${mode}-${++n}.png`), fullPage: true, scale: 'css',
            clip: { x: 16, y, width: 900, height: Math.min(780, bottom - y) } })
        }
      }
    }
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
