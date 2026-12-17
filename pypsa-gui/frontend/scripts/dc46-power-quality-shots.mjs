// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC 46b/46c shots: "Power quality at the connection" in Guided and Expert, light and dark, in its states (pass,
 * fail with the worst limit, incomplete with the folded missing inputs, out of date, demo spectra) and, for 46c,
 * the check record: Not recorded (every other state), Recorded and Out of date, with the gap links.
 * Component harness: the query is seeded, no API.
 * node scripts/dc46-power-quality-shots.mjs [out-dir]   (default: .scratch/dc-template-study-chain/shots)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const { chromium } = createRequire(import.meta.url)('playwright')
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const entry = `.dc46-pq-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-study-chain', 'shots'))
const STATES = ['pass', 'fail', 'incomplete', 'out-of-date', 'demo-spectra', 'recorded', 'record-out-of-date']
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {PowerQualityBlock} from './pages/hubDesign/cards/PowerQualityCard'
import {powerQualityKey} from './api/studyChain'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const state = q.get('state')
const expert = q.get('mode') === 'expert'
const IL = 'grid-code profile generic_assumed, not in the study basis: ieee519-2014 · import capacity as I_L (assumed, TDD optimistic)'
const PROFILE = 'grid-code profile generic_assumed, not in the study basis'
const BASIS = 'user choice: generic placeholder until a real code is supplied'
const row = (id, label, value, limit, unit, source, verdict) => ({ id, label, value, limit, unit, source, note: '',
  margin: value == null ? null : limit - value, verdict: verdict ?? (value == null ? 'unknown' : value > limit ? 'fail' : 'pass') })
const demo = state !== 'pass'
const spectrum = (topo) => demo ? 'demo default (' + topo + ')' : 'vendor'
const emissions = [
  { unit: 'ups_rectifiers', label: 'UPS rectifiers (IT power supplies)', rated_mva: 43.4, harmonic_source: 'active-front-end',
    spectrum_source: spectrum('active-front-end'), thd_pct: 0.48, source: 'largest phase IT MW with UPS and distribution losses · assumed: power factor 0.95' },
  { unit: 'cooling_drives', label: 'Cooling drives', rated_mva: 7.9, harmonic_source: '6-pulse',
    spectrum_source: spectrum('6-pulse'), thd_pct: 31.2, source: 'non-IT overhead at design PUE · assumed: power factor 0.95' },
  { unit: 'auxiliary', label: 'Auxiliary load', rated_mva: 2.6, harmonic_source: 'linear',
    spectrum_source: 'declared linear', thd_pct: 0, source: 'non-IT overhead at design PUE · assumed: power factor 0.95' },
]
const tddFail = state === 'fail'
const rows = [
  row('thd', 'Total harmonic distortion of the voltage', 1.0, 3.0, '%', BASIS),
  row('u_h', 'Worst single harmonic voltage (order 5)', 0.62, 2.0, '%', PROFILE),
  row('tdd', 'Total demand distortion (IEEE 519-2014)', tddFail ? 4.78 : 2.4, 4.0, '% of I_L', IL),
  row('i_h', 'Worst single harmonic current (order 5, IEEE 519-2014)', tddFail ? 4.15 : 2.1, 3.5, '% of I_L', IL),
  row('pst', 'Short-term flicker severity (worst 10-minute interval)', state === 'out-of-date' || state === 'incomplete' ? null : 0.16, 0.8, 'Pst', BASIS),
  row('plt', 'Long-term flicker severity (cubic mean of 12 Pst)', state === 'out-of-date' || state === 'incomplete' ? null : 0.15, 0.6, 'Plt', PROFILE),
]
const judged = rows.filter(r => r.verdict !== 'unknown')
const worst = judged.reduce((a, r) => (r.margin / r.limit < a.margin / a.limit ? r : a))
// 46c: a unit's spectrum gap carries its Load's field; the record states.
const fix = (load) => ({ section: 'loads', panel: null, component: 'Load', entity: load, field: 'harmonic_spectrum' })
const recordState = state === 'recorded' ? 'current' : state === 'record-out-of-date' ? 'stale' : 'none'
const gaps = [
  ...(demo ? [
    { key: 'pq:spectrum:ups_rectifiers', label: 'Harmonic spectrum of UPS rectifiers (IT power supplies)', why: 'not supplied: the demo default (active-front-end) spectrum is used (harmonics.DEFAULT_SPECTRA, a demo shape)', fix: fix('it_load') },
    { key: 'pq:spectrum:cooling_drives', label: 'Harmonic spectrum of cooling drives', why: 'not supplied: the demo default (6-pulse) spectrum is used (harmonics.DEFAULT_SPECTRA, a demo shape)', fix: fix('cooling') },
  ] : []),
  { key: 'pq:power_factor:ups_rectifiers', label: 'Power factor of UPS rectifiers (IT power supplies)', why: 'assumed 0.95, rated MVA = MW / PF' },
  { key: 'pq:power_factor:cooling_drives', label: 'Power factor of cooling drives', why: 'assumed 0.95, rated MVA = MW / PF' },
  { key: 'pq:power_factor:auxiliary', label: 'Power factor of auxiliary load', why: 'assumed 0.95, rated MVA = MW / PF' },
  ...(state === 'incomplete' ? [
    { key: 'pq:windows', label: 'Sub-second load windows', why: 'none supplied: flicker from fast load steps is not judged' },
    { key: 'pq:xr', label: 'X/R at the point of connection', why: 'not supplied: flicker takes the X/R-free bound' },
  ] : [{ key: 'pq:hysteresis', label: 'Smallest voltage change counted', why: 'assumed 0.05 % of nominal (generic engineering)' }]),
]
const flicker = state === 'out-of-date' || state === 'incomplete' ? null : { units: [1, 2, 3, 4].map(i => ({
  unit: 'w1 #' + i, window: 'window 1 (peak hour)', interval: i, step_mw: [34.3, 12.1, 7.8, 34.3][i - 1],
  changes_per_min: [2, 1, 0.5, 2][i - 1], pst: [0.16, 0.09, 0.05, 0.16][i - 1], d_pct: [0.5, 0.18, 0.11, 0.5][i - 1] })) }
const verdict = judged.some(r => r.verdict === 'fail') ? 'fail' : rows.some(r => r.verdict === 'unknown') ? 'incomplete' : 'pass'
const data = { verdict, qualifier: demo ? 'indicative (demo spectra)' : null, indicative: demo, demo_units: demo ? 2 : 0,
  recorded: recordState === 'current', record_state: recordState, fingerprint: 'f', worst: { id: worst.id, label: worst.label, value: worst.value, limit: worst.limit, unit: worst.unit, margin: worst.margin },
  rows, emissions, flicker, data_gaps: gaps,
  windows_state: state === 'out-of-date' ? 'stale' : state === 'incomplete' ? 'none' : 'current', ledger: [] }
useUIStore.setState({ currentProject: 'Site A' })
const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
qc.setQueryData(powerQualityKey('Site A'), data)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div className="bg-panel text-text" style={{padding:16,maxWidth: expert ? 980 : 620}} data-testid="harness">
      <PowerQualityBlock expert={expert}/>
    </div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const state of STATES) for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: mode === 'expert' ? 1020 : 660, height: 400 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&state=${state}&mode=${mode}`)
    await page.getByTestId('pq-verdict').waitFor()
    const f = path.join(out, `dc46-pq-${state}-${mode}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
