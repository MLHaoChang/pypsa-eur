// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// E1-14 shots: "already there, or bought?" beside the figures (Guided's run panel, Expert's case), the line after a click and after the next run, and
// the block in the finance inputs. E1-16: the notes about the compared site. A temporary page under pypsa-gui/frontend/src is served by vite and removed in
// `finally`; every API answer is a mock. Run: SHOTS_OUT=<scratch dir> node shoot-start-size.mjs, then
// scripts/coord/shots.sh; commit .small only.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const OUT = process.env.SHOTS_OUT, P = 5252
const FE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const html = path.join(FE, 'src/harnessstart.tmp.html'), tsx = path.join(FE, 'src/harnessstart.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnessstart.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import './index.css'
import './pages/hubDesign/cards/ResultsHeadline' // first, as in the app: it and the run panel import each other
import InvestmentCaseView from './pages/results/investment/InvestmentCaseView'
import InvestmentCaseRunPanel from './pages/results/investment/InvestmentCaseRunPanel'
import FinanceInputsEditor from './pages/results/investment/FinanceInputsEditor'
import { useInvestmentCaseRun } from './pages/results/investment/useInvestmentCaseRun'
import { financeApi } from './api/finance'
import { useUIStore } from './store/uiStore'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: view === 'guided' ? 'guided' : 'expert', currentProject: 'North site' })
function Guided() {
  const run = useInvestmentCaseRun()
  const report = useQuery({ queryKey: ['r'], queryFn: () => financeApi.getReport() })
  return <InvestmentCaseRunPanel run={run} mode="guided" report={report.data} stateShown />
}
const V = view === 'guided' ? <Guided /> : view === 'inputs' ? <FinanceInputsEditor /> : <InvestmentCaseView />
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MemoryRouter>
    <div className="bg-bg text-text"><div id="frame" className="text-[11px]" style={{ width: view === 'guided' ? 560 : 860, padding: 16 }}>{V}</div></div>
  </MemoryRouter></QueryClientProvider>)
`)
// The sentences are the server's own (services/finance/baseline_text.py).
const ask = { asset: 'fuel_cell', size: '10 MW', cost: 7346917, answer: null, note: '“fuel_cell” starts at 10 MW, worth €\u00a07.3\u00a0m. Is that size already on the site, or does the project buy it? The NPV, the IRR and the LCOE need the answer.' }
const there = { asset: 'fuel_cell', size: '10 MW', cost: null, answer: 'there', note: '10 MW of “fuel_cell” is already on the site, so the case charges only the size that is added. Its upkeep counts on both sides. Its replacement at the end of its life counts on neither.' }
const notes = ["The CO2 limit and the minimum renewable share of the project do not apply to the site as it stands today. The comparison assumes that the site may go on as it is.", "The site as it stands today can't serve up to 1,240 MWh a year that the project serves, because its grid connection is full in those hours. The case counts this in favour of the project: \u20ac\u00a03.7\u00a0m a year at the project's value of lost load, \u20ac\u00a03,000/MWh.", "The project leaves up to 12 MWh a year unserved that the site as it stands today serves. The case counts this against the project: \u20ac\u00a036\u00a0k a year at the project's value of lost load, \u20ac\u00a03,000/MWh."]
const report = row => { const no = row.answer === null
  return { case_id: 'investment_case', assumptions_hash: 'abcdef0123456789', packs: {}, currency: 'EUR',
    project_irr_pre_tax: no ? null : 0.081, project_irr_post_tax: no ? null : 0.066, npv_at_wacc: no ? null : 1840000,
    lcoe_finance_consistent_eur_per_mwh: no ? null : 55.5, ppa_price_for_target_irr_eur_per_mwh: null, min_dscr: null, avg_dscr: null, llcr: null, plcr: null,
    wacc_vs_discount_rate_consistent: true, completeness: { project: 'ok' },
    sections: { project: { status: 'ok', payload: { has_counterfactual: true, counterfactual: { present: true, counterfactual_basis: 'site_today',
      basis: 'the site as it is today, without the assets the plan adds', notes: row.notes ?? [row.note], plain_notes: row.plain ?? [], start_sizes: row.notes ? [] : [row] } } } } } }
const v = spawn(FE + '/node_modules/.bin/vite', ['--port', String(P), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
try {
  const b = await chromium.launch(), url = `http://127.0.0.1:${P}/src/harnessstart.tmp.html`
  for (let i = 0; i < 150; i++) { try { if ((await fetch(url)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  for (const [name, view, theme, row, sel, stored] of [['guided-light', 'guided', 'light', ask, '#frame'], ['expert-light', 'expert', 'light', ask, 'top'],
    ['expert-dark', 'expert', 'dark', ask, 'top'], ['clicked-light', 'expert', 'light', ask, 'top', { fuel_cell: 'bought' }], ['answered-light', 'expert', 'light', there, 'top', { fuel_cell: 'there' }], ['inputs-light', 'inputs', 'light', ask, '[data-testid=fi-start-sizes]'],
    ['notes-light', 'expert', 'light', { answer: 'there', notes, plain: [notes[0], notes[2]] }, '[data-testid=ic-cf-notes]']]) {
    const p = await (await b.newContext({ viewport: { width: 900, height: 520 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', e.message))
    await p.route(u => u.pathname.startsWith('/api/'), r => {
      const u = new URL(r.request().url()).pathname
      if (u.endsWith('/results/investment_case/report')) return r.fulfill({ json: report(row) })
      if (u.endsWith('/results/investment_case')) return r.fulfill({ json: { status: 'done', report: { present: true, stale: false, verdict: { state: 'fresh', broken: [] }, changed: [] } } })
      if (u.endsWith('/simulation/finance')) return r.fulfill({ json: { finance: { financial_close: '2029-01-01', currency: 'EUR', price_basis: 'nominal', analysis_years: 15,
        start_size_by_asset: { site_battery: 'there', ...stored } }, digest: 'd', status: 'ok', start_sizes: [{ asset: 'fuel_cell', size: '10 MW' }, { asset: 'site_battery', size: '5 MW' }] } })
      return r.fulfill({ status: 404, json: {} })
    })
    await p.goto(`${url}?view=${view}&theme=${theme}`)
    await p.getByTestId(view === 'inputs' ? 'fi-start-sizes' : row.notes ? 'ic-cf-notes' : 'ic-start-sizes').waitFor({ timeout: 40000 }); await p.waitForTimeout(1200)
    if (sel === 'top') await p.screenshot({ path: `${OUT}/start-size-${name}.png` })
    else await p.locator(sel).screenshot({ path: `${OUT}/start-size-${name}.png` })
  }
  await b.close()
} finally { v?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
