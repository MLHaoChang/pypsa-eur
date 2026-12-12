// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC 13 S2b shots: the cooling plant block, its results and section 4's PUE in each state
 * (component harness, stubbed API), light and dark. node scripts/dc-cooling-shots.mjs [out-dir]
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
const entry = `.dc-cooling-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-review-2026-11-24', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
// The app loads ResultsHeadline before ResultsOutOfDate's import chain comes back to it.
import './pages/hubDesign/cards/ResultsHeadline'
import {DcLoadFields} from './pages/hubDesign/cards/DcSetupFields'
import {DcCoolingPlantBlock} from './pages/hubDesign/cards/DcCoolingPlant'
import {campusApi} from './api/campusElectrical'
import {resultsApi} from './api/simulation'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const state = q.get('state')
const COOLING = {
  'guided-off': undefined, 'guided-dry': { type: 'dry' },
  'guided-evaporative-storage': { type: 'evaporative', storage_mwh_th: 40 },
  'expert-all': { type: 'evaporative', storage_mwh_th: 40, cop_design: 5.5 },
  'section4-pue': { type: 'evaporative', storage_mwh_th: 40 },
  'results-solved': { type: 'evaporative', storage_mwh_th: 40 },
  'results-before-solve': { type: 'evaporative', storage_mwh_th: 40 },
  'results-out-of-date': { type: 'evaporative', storage_mwh_th: 40 },
  'results-withheld': { type: 'evaporative', storage_mwh_th: 40 },
  'expert-before-solve': { type: 'evaporative', storage_mwh_th: 40 },
  'expert-withheld': { type: 'evaporative', storage_mwh_th: 40 },
  'results-dry': { type: 'dry' },
}[state]
const SPEC = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' }, phases: [{ cod: '2030-01-01', it_mw: 20 }], cooling: COOLING }
;(resultsApi as any).getEhTemplate = async () => ({ dc_load: { spec: SPEC } })
;(campusApi as any).setDcLoad = async () => ({ spec: SPEC, series_changed: true })
const hours = 168
const snaps = Array.from({ length: hours }, (_, i) => new Date(Date.UTC(2030, 6, 1, i)).toISOString().slice(0, 16))
const pue = snaps.map((_, i) => 1.18 + 0.12 * Math.max(0, Math.sin((i % 24 - 6) / 24 * 2 * Math.PI)) + 0.02 * Math.sin(i / 17))
const dry = state === 'results-dry'
const unsolved = ['results-before-solve', 'section4-pue', 'results-withheld', 'expert-before-solve', 'expert-withheld'].includes(state)
const withheld = state === 'results-withheld' || state === 'expert-withheld'
;(campusApi as any).getDcCoolingPlant = async () => ({
  plant: { pue_hourly: pue, snapshots: snaps, notes: [], periods: { '2030': {
    pue: 1.236, water_m3: dry ? 0 : 18432.4, water_cost_eur: 36865, wue_l_per_kwh: dry ? 0 : 1.093, chiller_mw_th: 22,
    assumed: [], type: dry ? 'dry' : 'evaporative', water_modelled: !dry } } },
  basis: unsolved ? 'unsolved (storage not dispatched)' : 'solved',
  run_state: unsolved ? null : state === 'results-out-of-date' ? 'out_of_date' : 'fresh',
  cooling_plant_note: 'n',
})
useUIStore.setState({ currentProject: 'Site A', readOnly: false, readOnlyReason: 'writable', uiMode: state.startsWith('expert') ? 'expert' : 'guided' } as any)
const body = state === 'section4-pue' ? <DcLoadFields /> : <DcCoolingPlantBlock expert={state.startsWith('expert')} />
const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
// The project's flow: the optimisation's results older than the inputs after an edit (withheld states).
qc.setQueryData(['flow', 'Site A'], { deferred: false, run_request: { optimisation: true, study: false, loadflow: false },
  sections: [{ section: 'results', freshness_by_kind: { optimisation: withheld ? 'stale' : unsolved ? 'not_run' : 'fresh', study: null, loadflow: 'not_run' } }] })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,maxWidth:620}} data-testid="harness">{body}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const states = ['guided-off', 'guided-dry', 'guided-evaporative-storage', 'expert-all', 'section4-pue',
    'results-solved', 'results-before-solve', 'results-withheld', 'results-out-of-date', 'results-dry',
    'expert-before-solve', 'expert-withheld']
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  for (const theme of ['light', 'dark']) {
    for (const name of states) {
      const page = await browser.newPage({ viewport: { width: 660, height: 400 }, deviceScaleFactor: 2 })
      page.on('pageerror', e => { pageErrors.push(e.message); if (process.env.SHOTS_DEBUG) console.log('PAGEERR', e.message) })
      if (process.env.SHOTS_DEBUG) page.on('console', m => console.log('CONSOLE', m.text().slice(0, 300)))
      await page.goto(`${base}?theme=${theme}&state=${name}`)
      await page.getByTestId('harness').waitFor()
      await page.getByTestId(name === 'section4-pue' ? 'dc-pue-estimate' : 'dc-cooling-plant-fields').waitFor()
      const ready = { 'results-before-solve': 'cooling-results-before-solve', 'expert-before-solve': 'cooling-results-before-solve',
        'results-withheld': 'cooling-results-withheld', 'expert-withheld': 'cooling-results-withheld' }[name]
        ?? (name.startsWith('results-') || name === 'expert-all' ? 'cooling-results' : null)
      if (ready) await page.getByTestId(ready).waitFor()
      await page.waitForTimeout(300)
      const f = path.join(out, `13-cooling-${name}-${theme}.png`)
      await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
      await page.close()
    }
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
