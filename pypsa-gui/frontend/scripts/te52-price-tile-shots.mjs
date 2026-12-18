// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** te-e2e 52 item 3 price-tile shots (PRICE-TILE-1): every price tile reads "€ <value>/<unit>".
 * The Guided Results card (LCOE), the Expert headline strip (LCOE + hydrogen cost in €/kg) and
 * Investment's headline grid ("LCOE (real)" from a mocked report), light and dark
 * (component harness from te24-lcoe-caveat-shots.mjs; the API objects are stubbed, any other
 * /api call answers null).
 * node scripts/te52-price-tile-shots.mjs [out-dir]   (default: .scratch/template-e2e/evidence/52)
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
const entry = `.te52pt-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'template-e2e', 'evidence', '52'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import './index.css'
import {resultsApi} from './api/simulation'
import {REPORT, SITE_TEMPLATE, review} from './pages/hubDesign/testFixtures'
import {ResultsCard} from './pages/hubDesign/cards/ResultsCard'
import HeadlineStrip from './pages/results/HeadlineStrip'
import {Headlines} from './pages/results/investment/InvestmentCaseView'
import {ChartSourceProvider} from './components/charts/chartTheme'
import {useUIStore} from './store/uiStore'
import {HUB_DESIGN_INITIAL, useHubDesignStore} from './pages/hubDesign/hubDesignStore'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Hospital', activeSlidePanel: 'hubDesign' } as any)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Hospital', ready: true, step: 'results' } as any)
const r: any = resultsApi
r.getEhStudy = async () => ({ status: 'done', archetype: 'weak_flexible', report: REPORT, edited_since_study: false, finished_at: '2026-11-27T10:00:00Z' })
r.getEhReview = async () => review()
r.getEhReferenceDesign = async () => REPORT
r.getEhTemplate = async () => SITE_TEMPLATE
const CAUSE = 'Above \u20ac\u00a0300/MWh, high for a hospital: the figure includes the cost of the backup kept for the critical load.'
const NEUTRAL = 'Above \u20ac\u00a0300/MWh, high for a hospital.'
const lcoe = { id: 'lcoe', value: 413.2, unit: 'EUR/MWh', state: 'ready', reason: null, formula_id: 'investment-lcoe-real/1',
  detail: null, delta: null, trend: null, money_year: 2025, basis: 'investment case \u00b7 real basis, 2025 EUR',
  caveat: q.get('case') === 'neutral' ? NEUTRAL : CAUSE }
const h2 = { id: 'hydrogen_cost', value: 4.253, unit: 'EUR/kg', state: 'ready', reason: null, formula_id: null,
  detail: null, delta: null, trend: null }
r.getHeadlineKpis = async () => ({ kind: 'energy_hub', cards: q.get('view') === 'expert' ? [lcoe, h2] : [lcoe] })
r.getHeadlineComparison = async () => null
// Investment's headline grid from a mocked report: the project section's figures, LCOE (real) the card's.
const INVESTMENT_REPORT: any = {
  case_id: 'investment_case', assumptions_hash: 'abc', packs: {}, completeness: {}, cashflow_lines: [],
  project_irr_pre_tax: 0.061, npv_at_wacc: -2400000,
  sections: { project: { status: 'ok', payload: { years: [2030], equity_post_tax_irr: 0.052, payback_years: 14.5,
    lcoe_nominal_per_mwh: 452.7, lcoe_real_per_mwh: 413.2 } } } }
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({defaultOptions: {queries: {retry: false}}})}>
    <div data-testid="harness" className="p-4 w-[640px] bg-bg">{q.get('view') === 'guided' ? <ResultsCard /> :
      q.get('view') === 'investment' ? <Headlines report={INVESTMENT_REPORT} /> :
      <ChartSourceProvider value={{ line: 'Latest solve \u00b7 solved', stale: false }}><HeadlineStrip /></ChartSourceProvider>}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', port: 0, fs: { allow: [root, path.resolve(root, '../backend/services/figure_words.json')] } } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const [view, kase] of [['guided', 'cause'], ['expert', 'cause'], ['investment', 'cause']]) for (const theme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: 680, height: 1200 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.route(u => u.pathname.startsWith('/api/'), r => r.fulfill({ status: 200, contentType: 'application/json', body: 'null' }))
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&view=${view}&case=${kase}`)
    await page.getByTestId(view === 'guided' ? 'hub-results-lcoe-caveat' : view === 'investment' ? 'ic-headline-caveat-lcoe_real' : 'headline-lcoe-caveat').waitFor()
    await page.waitForTimeout(500)
    const f = path.join(out, `te52-price-tile-${view}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
