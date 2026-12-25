// The campus fault-level table with both minima and the line under it, and the same table of an older run.
// A temporary page under pypsa-gui/frontend is served by vite and removed in `finally`; the answer is a route mock
// with synthetic values. Run: SHOTS_OUT=<scratch dir> node shoot.mjs, then scripts/coord/shots.sh; commit .small only.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const HERE = path.dirname(fileURLToPath(import.meta.url))
const OUT = process.env.SHOTS_OUT ?? HERE
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend')
const PORT = 5253
const html = path.join(FE, 'src/harnessfl.tmp.html')
const tsx = path.join(FE, 'src/harnessfl.tmp.tsx')
// what `motor_fault.motor_note` writes
const NOTE = 'Motors counted: PUMP (2 MW, direct on line, 6 x rated current, assumed). Not stated how much of COOLING is motors (4 MW): none at the low end, all of it at the high end, 6 x rated current, assumed. To settle it, state the total motor power of the load in the campus file (motors_total_kw, in kW; 0 for no motors). IT behind a UPS cannot feed back (30 MW, up to the UPS\'s rating; a UPS with a rectifier is assumed)'
const row = (bus, vn_kv, max, ip, min, end, rated) => ({ period: 2030, bus, vn_kv, ikss_max_ka: max, ip_max_ka: ip,
  ikss_min_ka: min, ikss_min_end_ka: end, rated_ka: rated, rating_source: rated ? 'datasheet' : null,
  adequate: rated ? true : null, detail: '' })
const motors = [[25, 23.1, 24.6, true], [23.8, 23.1, 24.6, null], [22, 23.1, 24.6, false], [25, 23.1, null, null]].map(([rated, low, high, ok], i) => ({
  ...row(['IT_BUS', 'COOLING_BUS', 'OFFICE_BUS', 'PUMP_BUS'][i], 11, low, 58.2, 7.12, 6.4, rated), ikss_max_high_ka: high, ip_max_high_ka: high && 61.9, adequate: ok, motor_note: NOTE }))
const state = kind => { const old = kind === 'older-run'; return { campus_yaml: 'campus: {}', skipped: [], profiles: { eu_rfg_dcc_ce: 'EU' }, stale: old, hub_cost: null, hub_cost_reason: '',
  settings: { k: 3, pf: 0.95, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: false, pcc_switchgear_by_operator: false, pcc_tap_control: 'campus' },
  results: { selection: [], transformers: [], compensation: [], compliance: [], investment: null, cost: null, compliance_invested: null,
    history: null, unresolved: null, scope: null,
    requirement: { q_limit_mvar: 13.15, clause: 'power factor 0.95', source: 'assumed', profile: 'eu_rfg_dcc_ce', pf: 0.95, p_ref_mw: 40, p_ref_from: '' },
    short_circuit: kind === 'motor-range' ? motors : [row('IT_BUS', 11, 23.41, 41.65, 7.12, old ? undefined : 6.4, 25), row('COOLING_BUS', 11, 21.8, 38.2, 6.61, old ? undefined : 5.72, null)] } } }
let vite, browser
try {
  fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnessfl.tmp.tsx"></script></body></html>`)
  fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import './App' // the app's own load order: the pages import each other
import { useUIStore } from './store/uiStore'
import { CampusResultsTab } from './pages/CampusElectricalPanel'
document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={qc}>
  <div style={{ width: Number(new URLSearchParams(location.search).get('w')), padding: 16 }} className="bg-bg text-text">
    <CampusResultsTab name="Demo" part="electrical_design" /></div></QueryClientProvider>)
`)
  vite = spawn('npx', ['vite', '--port', String(PORT), '--strictPort'], { cwd: FE, stdio: 'ignore', detached: true })
  for (let i = 0; i < 60; i++) { try { await fetch(`http://localhost:${PORT}/`); break } catch { await new Promise(r => setTimeout(r, 500)) } }
  browser = await chromium.launch()
  for (const old of ['both-minima', 'older-run', 'motor-range']) {
    const page = await browser.newPage({ viewport: { width: 1100, height: 900 }, deviceScaleFactor: 2 })
    await page.route(u => u.pathname.startsWith('/api/'), r => r.request().url().includes('/campus-electrical/Demo') && !/Demo\/./.test(r.request().url())
      ? r.fulfill({ json: state(old) }) : r.fulfill({ status: 404, json: { detail: 'not mocked' } }))
    await page.goto(`http://localhost:${PORT}/src/harnessfl.tmp.html?w=${process.env.W ?? 960}`, { timeout: 120000 })
    const table = page.getByTestId('fault-IT_BUS-2030').locator('xpath=ancestor::table')
    await table.waitFor({ timeout: 120000 })
    const note = page.getByTestId('fault-minima-note')
    const a = await table.locator('..').boundingBox(), b = await note.boundingBox()
    console.log(old, a, b, await table.evaluate(t => [t.scrollWidth, t.parentElement.clientWidth]))
    await page.screenshot({ path: path.join(OUT, `fault-levels-${old}-dark.png`), fullPage: true,
      clip: { x: 0, y: a.y - 40, width: a.x + a.width + 16, height: b.y + b.height - a.y + 52 } })
    await page.close()
  }
} finally {
  await browser?.close()
  try { process.kill(-vite.pid) } catch { /* it had stopped already */ }
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
