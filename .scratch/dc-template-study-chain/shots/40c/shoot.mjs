// DC40C-RAMP shots: the connection ramp row (Connection limits, Grid readiness scorecard), the load-smoothing
// block when the ramp cannot be read, and the Expert study basis with the ramp overridden. Light theme, Guided and Expert.
// Component harness (as dc09-load-smoothing/shots/shoot.mjs): a temporary page under pypsa-gui/frontend is served by
// vite and removed in `finally`. The API answers are mocked with generic synthetic values. Run: node shoot.mjs
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../../../pypsa-gui/frontend')
const PORT = 5247
const html = path.join(FE, 'src/harness40c.tmp.html')
const tsx = path.join(FE, 'src/harness40c.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness40c.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { ConnectionLimits } from './components/gridReadiness/ConnectionLimits'
import { GridReadinessScorecard, useGridReadiness } from './components/gridReadiness/GridReadinessScorecard'
import { LoadSmoothingBlock } from './pages/hubDesign/cards/LoadSmoothingCard'
import { StudyBasisTable } from './components/studyBasis/StudyBasis'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = 'light'
const expert = (q.get('mode') ?? 'guided') === 'expert'
const view = q.get('view')
useUIStore.setState({ uiMode: expert ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
function Scorecard() {
  const r = useGridReadiness()
  return r.data ? <GridReadinessScorecard data={r.data} mode={expert ? 'expert' : 'guided'} /> : <p>loading</p>
}
const body = view === 'limits' ? (expert ? <ConnectionLimits /> : <ConnectionLimits only={['ramp_rate']} />)
  : view === 'scorecard' ? <Scorecard />
  : view === 'smoothing' ? <LoadSmoothingBlock expert={expert} />
  : <StudyBasisTable />
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 760, padding: 16 }} className="bg-bg text-text">{body}</div>
  </QueryClientProvider>)
`)

const PQ_TITLE = 'Generic assumed limits (placeholder until a real grid code is supplied)'
const UNREADABLE = "The ramp limit could not be read: the template's connection ramp row is in MW, not MW/min."
const target = { section: 'connection', panel: null, component: 'Link', entity: 'grid_import', field: 'connection_ramp' }
const rampRow = over => ({
  id: 'ramp_rate', requirement: 'Load ramp rate at the PoC within the connection ramp limit', unit: 'MW/min',
  project_value: null, verdict: 'unknown', assumed: false, note: null, section: 'connection', target, ...over,
})
const readiness = row => ({
  profile: { id: 'generic', title: PQ_TITLE }, rows: [row], excluded: [], network: 'live', basis: 'generic',
  summary: { pass: 0, warn: 0, fail: 0, unknown: 1, assumed: row.assumed ? 1 : 0, red_flags: 0 },
  count: {
    before_run: { red_flags: 0, unknown: 1, assumed: row.assumed ? 1 : 0, pass: 0, pass_after_mitigation: 0, total: 1 },
    after_run: { state: 'not_run', pass: null, judged: null, without_limit: null, not_checked: null },
    text: { guided: '1 not yet known · grid checks fill in after the run', expert: '1 unknown · grid checks fill in after the run',
      headline: '0 of 1 grid-readiness checks pass' },
  },
})
const rows = {
  saved: rampRow({ limit: 6, source: 'Your value (datasheet): offer letter', assumed: false,
    setting: { item: 'connection_ramp', user: { value: 6, source: 'datasheet', note: 'offer letter' },
      default: { value: 4, source: 'assumed', origin: 'template' } } }),
  'saved-pq': rampRow({ limit: 6, source: 'Your value (datasheet): offer letter', assumed: false,
    setting: { item: 'connection_ramp', user: { value: 6, source: 'datasheet', note: 'offer letter' },
      default: { value: 30, source: 'assumed', origin: 'pq_profile', title: PQ_TITLE } } }),
  'reset-pq': rampRow({ limit: 30, source: `PQ profile “${PQ_TITLE}”: not scaled to this connection`, assumed: true,
    setting: { item: 'connection_ramp', user: null, default: { value: 30, source: 'assumed', origin: 'pq_profile', title: PQ_TITLE } } }),
  unreadable: rampRow({ limit: null, source: UNREADABLE, assumed: false, note: UNREADABLE,
    setting: { item: 'connection_ramp', user: null, default: { value: null, source: 'assumed', origin: 'pq_profile', title: PQ_TITLE } } }),
}
const crit = (value, unit, pass_rule, note, extra = {}) => ({ value, unit, pass_rule, source: 'user_choice', note, ...extra })
const basisState = {
  basis: {
    schema_version: 1,
    boundary: { poc: { bus: 'grid', link: 'grid_import' }, assets_in: ['every component in the project network'],
      assets_out: ['the public network beyond the point of connection'], grid_role: 'both' },
    criteria: {
      availability: crit(3, 'h/yr', '<=', 'assumed: the pack target', { metric: 'LOLE' }),
      poc_ramp: crit(6, 'MW/min', '<=', 'set in Connection limits; no note given'),
      thd: crit(3, '%', '<=', 'generic placeholder'),
      pst: crit(0.8, 'Pst', '<=', 'generic placeholder'),
      unbalance: crit(2, '%', '<=', 'generic placeholder'),
      frequency_band: { value: [49, 51], unit: 'Hz', pass_rule: 'within', source: 'code', cite: 'EU RfG and DCC, Continental Europe' },
      voltage_band: crit([0.9, 1.1], 'pu', 'within', 'generic placeholder'),
      co2: crit(null, 't/yr', 'reported', 'no CO2 cap set'),
      cfe: crit(90, '%', '>=', 'typed'),
      cost_basis: crit(2025, 'EUR money year', 'reported', 'finance settings'),
    },
  },
  default: false, problem: null, overridden: ['poc_ramp'],
  defaults: { poc_ramp: crit(4, 'MW/min', '<=', 'assumed placeholder') },
}
const smoothingStale = { state: 'stale', reason: 'ramp_unknown', message: 'm', ramp_as_run: 2, ramp_problem: UNREADABLE }

// shot name → view, state, element to crop
const shots = [
  ['40c-ramp-saved', 'limits', 'saved', '[data-testid=connection-limit-ramp_rate]'],
  ['40c-ramp-saved-pq', 'limits', 'saved-pq', '[data-testid=connection-limit-ramp_rate]'],
  ['40c-ramp-reset-pq', 'limits', 'reset-pq', '[data-testid=connection-limit-ramp_rate]'],
  ['40c-ramp-unreadable', 'scorecard', 'unreadable', '[data-testid=gr-row-ramp_rate]'],
  ['40c-smoothing-unreadable', 'smoothing', 'unreadable', '[data-testid=load-smoothing]'],
  ['40c-study-basis-override', 'basis', 'saved', '[data-testid=study-basis-table]', ['expert']],
]

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 150; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness40c.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  // ONLY=<shot name> shoots one pair.
  for (const [name, view, state, sel, modes = ['guided', 'expert']] of shots.filter(s => !process.env.ONLY || s[0] === process.env.ONLY)) for (const mode of modes) {
    const ctx = await b.newContext({ viewport: { width: 800, height: 1200 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    // Anything not mocked below answers 404, as a missing optional read.
    await p.route(u => u.pathname.startsWith('/api/'), r => r.fulfill({ status: 404, json: { detail: 'not mocked' } }))
    await p.route('**/api/network/undo/info*', r => r.fulfill({ json: { depth: 0, unsaved: false, network_revision: 1 } }))
    await p.route('**/api/projects/Demo/flow/scope*', r => r.fulfill({ json: { preset_label: 'Data Center Energy Hub' } }))
    await p.route('**/api/campus-electrical/Demo/grid-readiness*', r => r.fulfill({ json: readiness(rows[state]) }))
    await p.route('**/api/campus-electrical/Demo/dc-load/hires-settings', r => r.fulfill({ json: { workload: null } }))
    await p.route('**/api/campus-electrical/Demo/dc-load/smoothing', r => r.fulfill({ json: smoothingStale }))
    await p.route('**/api/projects/Demo/study-chain', r => r.fulfill({ json: { basis: basisState } }))
    p.on('pageerror', e => console.log('pageerror', e.message.slice(0, 300))); p.on('console', m => m.type() === 'error' && !m.text().includes('404') && console.log('console', name, m.text().slice(0, 160)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness40c.tmp.html?mode=${mode}&view=${view}`)
    const el = p.locator(sel).first()
    try { await el.waitFor({ timeout: 20000 }) } catch (e) { console.log((await p.locator("body").innerText()).slice(0, 600)); await p.screenshot({ path: "/tmp/claude-0/s/979725217325/scratchpad/fail.png" }); throw e }
    await p.waitForTimeout(800)
    const box = await el.boundingBox()
    const pad = 8
    await p.screenshot({ path: path.join(OUT, `${name}-${mode}.png`),
      clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.width + 2 * pad, height: box.height + 2 * pad } })
    console.log('shot', `${name}-${mode}.png`, JSON.stringify(await p.locator(sel).first().locator('button:has-text("Reset to")').allInnerTexts()))
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
