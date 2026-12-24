// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** "Not checked" shots of the island study, light and dark (component harness, no API): the scorecard's lines in
 * Guided and Expert, the Control tile, the costs table, the disabled run button.
 * node scripts/island-not-checked-shots.mjs <data.json> <out-dir>
 * data.json: {fixed, staged: a grid-readiness answer each; tile, table: an island report each; config, message}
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
const [data, out] = [await fs.readFile(process.argv[2], 'utf8'), path.resolve(process.argv[3])]
const entry = `.island-not-checked-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const SHOTS = { 'scorecard-guided-fixed': 400, 'scorecard-guided-staged': 400, 'scorecard-expert-fixed': 640,
  'scorecard-expert-staged': 640, 'control-tile': 400, 'costs-table': 780, 'run-button': 640 }
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import {createRoot} from 'react-dom/client'
import './App'  // first: the pages import each other, and only the app's own order resolves
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {GridReadinessScorecard} from './components/gridReadiness/GridReadinessScorecard'
import {ControlChapter} from './pages/hubDesign/ControlChapter'
import CampusIslandSection, {IslandReportView, ISLAND_KEY, ISLAND_REPORT_KEY} from './pages/CampusIslandSection'
import {CONTROL_STRATEGY_KEY} from './pages/controlStrategyWords'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const SIZES: any = ${JSON.stringify(SHOTS)}
const D: any = ${data}
const shot = q.get('shot')!
const mode = shot.includes('expert') || shot === 'run-button' || shot === 'costs-table' ? 'expert' : 'guided'
useUIStore.setState({ currentProject: 'Demo', uiMode: mode } as any)
const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
qc.setQueryData(ISLAND_REPORT_KEY('Demo'), D.tile)
qc.setQueryData(CONTROL_STRATEGY_KEY('Demo'), { state: 'not_run', reason: 'Run the campus study first.', rows: [], poc: null, escr_eff: {}, ledger: [], missing: [], k_gfm_assumed: [] })
qc.setQueryData(ISLAND_KEY('Demo'), { config: D.config, study: null, revision: 'r', unit_controls: null,
  study_refusal: { error_kind: 'island_study_multi_period_unsupported', message: D.message, years: [] } })
const view = shot.startsWith('scorecard')
    ? <GridReadinessScorecard data={shot.endsWith('fixed') ? D.fixed : D.staged} mode={mode} />
  : shot === 'control-tile' ? <ControlChapter />
  : shot === 'costs-table' ? <IslandReportView report={D.table} />
  : <CampusIslandSection name="Demo" />
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={qc}>
  <div className="bg-panel text-text" style={{padding:16, width: SIZES[shot]}} data-testid="harness">{view}</div>
</QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', logLevel: 'error', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const theme of ['light', 'dark']) for (const [shot, width] of Object.entries(SHOTS)) {
    const page = await browser.newPage({ viewport: { width: width + 40, height: 1100 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(`${shot}: ${e.message}`) })
    await page.route(u => u.pathname.startsWith('/api/'), r => r.fulfill({ status: 404, json: { detail: 'no API in this harness' } }))
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&shot=${shot}`)
    const target = shot === 'run-button' ? page.getByTestId('island-study-refusal').locator('..') : page.getByTestId('harness')
    await target.waitFor().catch(e => { throw pageErrors.length ? new Error(`page error: ${pageErrors[0]}`) : e })
    const f = path.join(out, `${shot}-${theme}.png`)
    await target.screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
