// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// CAP-RESERVE-1 / MILP-FRESH-2 shots: a temporary page under the frontend (removed in `finally`), the API's answers
// replaced in the page. <dir>/eh_datacenter.json and <dir>/eh_concentrator_staged.json = {results, milp}: real runs,
// read by the backend's own readers. The investment case is a sample report with the concentrator's equipment.
// Run: node shoot.mjs <dir> <out dir> [names], then scripts/coord/shots.sh; commit only the .small.png copies.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), [DIR, OUT, ONLY] = process.argv.slice(2)
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5239, NAME = 'harnessCap.tmp'
const html = path.join(FE, `src/${NAME}.html`), tsx = path.join(FE, `src/${NAME}.tsx`)
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/${NAME}.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import './App'
import { useUIStore } from './store/uiStore'
import { campusApi } from './api/campusElectrical'
import { financeApi } from './api/finance'
import CampusInvestmentSection from './pages/CampusInvestmentSection'
import InvestmentCaseView from './pages/results/investment/InvestmentCaseView'
const q = new URLSearchParams(location.search), site = q.get('site')!, joint = q.get('joint') === '1'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' } as never)
const all = { dc: ${fs.readFileSync(path.join(DIR, 'eh_datacenter.json'), 'utf8')}, con: ${fs.readFileSync(path.join(DIR, 'eh_concentrator_staged.json'), 'utf8')} } as any
const limit = site === 'limit'                       // example figures: the data center with a tighter operator's curve
const g = all[site === 'ic' ? 'con' : limit ? 'dc' : site]
if (limit) {
  const reason = "in 2030, hour 158, the operator's curve allows 14.000 Mvar when the site draws reactive power, but it draws 15.509 Mvar. The study can't size equipment for this limit yet; it uses the constant limit of 19.20 Mvar."
  g.results.investment = g.results.investment.map((r: any) => r.need === 'reactive' ? { ...r, status: 'unresolved', reason } : r)
  g.results.unresolved = [{ need: 'reactive', reason }]
  g.results.scope.band_distance = g.results.scope.band_distance.map((d: any) => d.direction === 'import' ? { ...d, mvar: -1.51, band_mvar: 14 } : d)
}
const rows = g.results.investment as any[]
const unmet = rows.filter(r => r.status === 'unresolved'), bought = rows.filter(r => r.status === 'chosen')
const finished = joint && g.milp?.summary?.finished === true
const state = { campus_yaml: 'campus:', skipped: [], profiles: {}, settings: null, stale: false, hub_cost: null, hub_cost_reason: null,
  owner_assets_method: 'least_cost', owner_assets_count: bought.length, owner_assets_unresolved: unmet.length,
  owner_assets_preliminary: !finished, results: { ...g.results, investment_out_of_date: false },
  milp: { status: null, results: joint ? g.milp : null, stale: false } } as any
Object.assign(campusApi, { state: async () => state })
const report = { case_id: 'investment_case', assumptions_hash: 'abcdef0123456789', packs: {}, project_irr_pre_tax: 0.085, project_irr_post_tax: null,
  npv_at_wacc: 1234567.8, lcoe_finance_consistent_eur_per_mwh: 55.5, ppa_price_for_target_irr_eur_per_mwh: null, min_dscr: 1.3, avg_dscr: 1.45,
  llcr: null, plcr: null, wacc_vs_discount_rate_consistent: null, cashflow_lines: [],
  completeness: { project: 'ok' },
  sections: { project: { status: 'ok', payload: { years: [2027, 2030, 2035], flags: ['campus_cost_preliminary', 'campus_needs_unresolved'],
    extra_assets: bought.map((r, i) => ({ name: 'campus:' + r.library_id + '#' + (i + 1), kind: 'switchgear', basis: 'lump', quantity: r.units,
      build_year: r.invest_period, overnight_cost: r.capex_eur, provenance: 'assumed', illustrative: true })),
    campus_study: { study_method: 'least_cost', preliminary: true, unresolved: unmet.map(r => ({ need: r.need, reason: r.reason })) } } } } } as any
Object.assign(financeApi, { getInvestmentCase: async () => ({ status: 'done', report: { present: true, stale: false } }), getReport: async () => report })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div style={{ width: 1000 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {site === 'ic' ? <InvestmentCaseView /> : <CampusInvestmentSection state={state} />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/${NAME}.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const [name, query, theme, from, height] of [
    ['preliminary-light', 'site=dc', 'light', '[data-testid=campus-investment]', 520],
    ['joint-confirmed-light', 'site=dc&joint=1', 'light', '[data-testid=campus-milp]', 440],
    ['incomplete-light', 'site=con', 'light', '[data-testid=campus-investment]', 620],
    ['unmet-limit-dark', 'site=limit', 'dark', '[data-testid=campus-investment]', 760],
    ['investment-case-dark', 'site=ic', 'dark', '[data-testid=ic-campus]', 420],
  ].filter(x => !ONLY || ONLY.split(',').includes(x[0]))) {
    const p = await (await b.newContext({ viewport: { width: 1040, height: 1200 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/${NAME}.html?${query}&theme=${theme}`, { waitUntil: 'commit' })
    const at = p.locator(from).first()
    try { await at.waitFor({ timeout: 240000 }) } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    await p.setViewportSize({ width: 1040, height: 5000 }); await p.waitForTimeout(200)
    const box = await at.boundingBox().catch(() => null)
    await p.screenshot({ path: path.join(OUT, `${name}.png`), clip: { x: 0, y: Math.max(0, (box?.y ?? 0) - 40), width: 1030, height } })
    await p.context().close()
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
