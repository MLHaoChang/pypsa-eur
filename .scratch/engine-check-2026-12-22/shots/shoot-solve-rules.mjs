// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// E1-22 shots: Compare's note above the tabs for a project whose plan is from before a corrected solve rule, and the
// Results band for the same cause. A temporary page under pypsa-gui/frontend/src is served by vite and removed in
// `finally`; every API answer is a mock. Run: SHOTS_OUT=<scratch dir> node shoot-solve-rules.mjs, then
// scripts/coord/shots.sh; commit .small only.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const OUT = process.env.SHOTS_OUT, P = 5251
const FE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const html = path.join(FE, 'src/harnessrules.tmp.html'), tsx = path.join(FE, 'src/harnessrules.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnessrules.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import './pages/hubDesign/cards/ResultsHeadline' // first, as in the app: it and the band import each other
import CompareView from './pages/CompareView'
import ResultsOutOfDate from './components/ResultsOutOfDate'
import { useUIStore } from './store/uiStore'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'North site' })
const view = q.get('view') === 'band' ? <div id="frame" style={{ width: 760, padding: 16 }}><ResultsOutOfDate figures /></div>
  : <div style={{ width: 1100, height: 620 }}><CompareView /></div>
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MemoryRouter>
    <div className="bg-bg text-text">{view}</div></MemoryRouter></QueryClientProvider>)
`)
const pv = (t, a, b) => ({ total: t, by_period: { 2030: a, 2035: b } })
const sum = (project, s, old) => ({ project, is_multi_period: true, periods: [2030, 2035], has_solve: true, solve_outdated: old,
  capacity: { available: true, capacity_mw_by_carrier: { solar: pv(200*s,200*s,0), wind: pv(90*s,90*s,0) }, capex_meur_by_carrier: { solar: pv(82.5*s,27.5*s,55*s), wind: pv(60*s,20*s,40*s) },
    new_capex_meur_by_carrier: { solar: pv(10*s,4*s,6*s) }, new_capacity_mw_by_carrier: { solar: pv(50*s,50*s,0) }, storage_mw_by_carrier: { battery: pv(30*s,30*s,30*s) },
    storage_mwh_by_carrier: { battery: pv(120*s,120*s,120*s) }, new_storage_mw_by_carrier: {}, new_storage_mwh_by_carrier: {}, link_capacity_mw_by_carrier: {}, new_link_capacity_mw_by_carrier: {} } })
const v = spawn(FE + '/node_modules/.bin/vite', ['--port', String(P), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
try {
  const b = await chromium.launch(), url = `http://127.0.0.1:${P}/src/harnessrules.tmp.html`
  for (let i = 0; i < 150; i++) { try { if ((await fetch(url)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  for (const [name, theme, olds] of [['one-light', 'light', ['North site']], ['both-dark', 'dark', ['North site', 'South site']]]) {
    const c = await b.newContext({ viewport: { width: 1120, height: 640 }, deviceScaleFactor: 2 })
    await c.addInitScript(() => { localStorage.setItem('compare:a', 'North site'); localStorage.setItem('compare:b', 'South site'); localStorage.setItem('compare:tab', 'capacity') })
    const p = await c.newPage(); p.on('pageerror', e => console.log('pageerror', e.message))
    await p.route(u => u.pathname.startsWith('/api/'), r => {
      const u = decodeURIComponent(new URL(r.request().url()).pathname)
      if (u.endsWith('/results-summary')) { const n = u.split('/').at(-2); return r.fulfill({ json: sum(n, n[0] === 'N' ? 1 : 1.2, olds.includes(n)) }) }
      if (/\/projects\/?$/.test(u)) return r.fulfill({ json: ['North site', 'South site'].map(name => ({ name, last_saved: '2026-12-20T10:00:00Z' })) })
      console.log('unmocked', u); return r.fulfill({ status: 404, json: {} })
    })
    await p.goto(`${url}?theme=${theme}`); await p.getByTestId('compare-outdated-solves').waitFor({ timeout: 30000 }); await p.waitForTimeout(1200)
    await p.screenshot({ path: `${OUT}/compare-solve-rule-${name}.png` })
  }
  for (const theme of ['light', 'dark']) {
    const p = await (await b.newContext({ viewport: { width: 800, height: 200 }, deviceScaleFactor: 2 })).newPage()
    await p.route(u => u.pathname.startsWith('/api/'), r => r.request().url().includes('/flow')
      ? r.fulfill({ json: { sections: [{ section: 'results', label: 'Results', items: [], only_rules_changed: true }] } })
      : r.fulfill({ status: 404, json: {} }))
    await p.goto(`${url}?view=band&theme=${theme}`); await p.getByText('more accurately').waitFor({ timeout: 30000 })
    await p.locator('#frame').screenshot({ path: `${OUT}/results-band-solve-rule-${theme}.png` })
  }
  await b.close()
} finally { v?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
