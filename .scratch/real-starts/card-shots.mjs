// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** The supply systems card with an undecided system (component, mocked answers): node .scratch/real-starts/card-shots.mjs <outDir> */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from '../../pypsa-gui/frontend/node_modules/vite/dist/node/index.js'
import react from '../../pypsa-gui/frontend/node_modules/@vitejs/plugin-react/dist/index.js'
import tailwindcss from '../../pypsa-gui/frontend/node_modules/@tailwindcss/vite/dist/index.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'pypsa-gui', 'frontend')
const { chromium } = createRequire(path.join(root, 'package.json'))('playwright')
const entry = `.rs-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-coherence-2026-12-10', 'shots'))
let server, browser
const pageErrors = []
const study = { study_id: 'ge1', name: 'Grid extension vs island', question_id: 'grid_extension', currency_year: 2025,
  ledger: { ledger_version: 'v', honesty_notes: [], rows: [{ key: 'discount_rate', value: 0.07 }] } }
const row = (architecture_id, label, cost) => ({ architecture_id, label, groups: architecture_id.split('+'), status: 'ok',
  total_cost_eur_per_year: cost, capex_eur: 0, renewable_fraction: 0.3, sizes: [] })
const done = { status: 'done', stale: false, best_architecture_id: 'pv+genset', undecided_with: ['genset', 'pv+battery+genset'],
  rows: [row('pv+genset', 'PV + Genset', 1_400_000), row('genset', 'Genset', 1_400_300), row('pv+battery+genset', 'PV + Battery + Genset', 1_400_600)] }
const saved = process.argv[3] && JSON.parse(await fs.readFile(process.argv[3], 'utf8'))
const option = (id, cost) => ({ scenario_id: id, status: 'ok', cost_at_target_eur: cost, meets_target: true })
const redundancy = { options: [option('base', 126_543_793), option('parallel_storage', 126_561_000)], selection: { selected_id: 'base', undecided_with: ['parallel_storage'] } }
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import GridExtensionCard from './pages/results/GridExtensionCard'
import {EhReferenceDesignPanel} from './pages/results/EhReferenceDesignPanel'
import {AuthModeProvider} from './auth/AuthModeProvider'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Site A', uiMode: q.get('mode') } as any)
const body = <AuthModeProvider>{q.get('view') === 'study' ? <EhReferenceDesignPanel /> : <GridExtensionCard />}</AuthModeProvider>
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,maxWidth:q.get('view') === 'study' ? 900 : 560}} data-testid="harness">{body}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  const states = [['supply-systems', {}, async () => {}]]
  // The study report on a saved answer of /api/results/eh_study (argument 3), with an example redundancy table.
  if (saved) states.push(['study-report', { view: 'study' }, async p => { await p.getByTestId('eh-reference-design-toggle').click(); await p.getByTestId('eh-redundancy').waitFor(); await p.waitForTimeout(800) }])
  for (const mode of ['expert']) for (const theme of ['light', 'dark']) for (const [name, o, act] of states) {
    const page = await browser.newPage({ viewport: { width: o.view ? 940 : 600, height: 420 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message); console.log('PE', e.message) }); page.on('console', m => { if (m.type()==='error') console.log('CE', m.text().slice(0,200)) })
    const json = (b, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(b) })
    await page.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = r.request().url()
      if (saved && /eh_study$/.test(new URL(u).pathname)) return r.fulfill(json(saved))
      if (saved && u.includes('eh_study')) return r.fulfill(json(saved.report))
      if (saved && u.includes('redundancy')) return r.fulfill(json(redundancy))
      if (u.includes('/api/health')) return r.fulfill(json({ status: 'ok', auth_enabled: false }))
      if (u.includes('reliability_goal')) return r.fulfill(json({ target_lole_h: { value: 3, source: 'user' }, ens_cap_permyriad: { value: null, source: 'default' }, mc_draws: { value: 200, source: 'default' }, site_archetype: { value: 'off_grid', source: 'user' } }))
      if (u.includes('/supply-architectures')) return r.fulfill(json(done))
      if (/\/studies\/$/.test(new URL(u).pathname)) return r.fulfill(json([study]))
      if (/\/studies\/ge1$/.test(new URL(u).pathname)) return r.fulfill(json(study))
      return r.fulfill(json({}, 404))
    })
    await page.goto(`${base}?theme=${theme}&mode=${mode}&view=${o.view ?? 'card'}`)
    await page.getByTestId('harness').waitFor()
    await page.waitForTimeout(500)
    await act(page)
    const f = path.join(out, `${name}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
