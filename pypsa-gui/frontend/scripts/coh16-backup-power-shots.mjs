// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC COH 16 shots: the "Backup and power" card (Guided and Expert, each state) and Grid study's read-only
 * lines (component harness, route-mocked API), light and dark.
 * node scripts/coh16-backup-power-shots.mjs [out-dir]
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
const entry = `.coh16-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-coherence-2026-12-10', 'shots'))
let server, browser
const pageErrors = []
const tagged = (value, source) => ({ value, source })
const island = (assumed) => ({ config: { units: {}, requirements: { scenarios: ['ups_bridged'],
  sustained_h: tagged(4, assumed ? 'assumed' : 'datasheet'), bridge_s: tagged(30, 'datasheet'),
  fuel_autonomy_h: tagged(48, assumed ? 'assumed' : 'datasheet'), genset_redundancy_n: tagged(1, 'datasheet') } },
  revision: 'r1', study: null, presets: [], services: [], warnings: [] })
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {BackupAndPowerCard} from './pages/hubDesign/cards/BackupAndPowerCard'
import {DcBackupArchReadOnly} from './pages/hubDesign/cards/DcSetupFields'
import DcBackupSection from './pages/DcBackupSection'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Site A', uiMode: q.get('mode') } as any)
const body = q.get('view') === 'study'
  ? <><DcBackupSection name="Site A" /><div className="mt-2"><DcBackupArchReadOnly only="architecture" /></div></>
  : <BackupAndPowerCard />
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,maxWidth:560}} data-testid="harness">{body}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  const states = [
    ['assumed', { assumed: true }, async () => {}],
    ['set', { assumed: false }, async () => {}],
    ['editing', { assumed: true }, async p => { await p.getByTestId('island-backup-edit').click() }],
    ['error', { assumed: true }, async p => {
      await p.getByTestId('island-backup-edit').click()
      await p.getByLabel('Fuel autonomy (h)').fill('abc')
    }],
    ['no-island', { assumed: true, noIsland: true }, async () => {}],
    ['study', { assumed: true, view: 'study' }, async () => {}],
  ]
  for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) for (const [name, o, act] of states) {
    const page = await browser.newPage({ viewport: { width: 600, height: 420 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message); console.log('PE', e.message) }); page.on('console', m => { if (m.type()==='error') console.log('CE', m.text().slice(0,200)) })
    const json = (b, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(b) })
    await page.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = r.request().url()
      if (u.includes('reliability_goal')) return r.fulfill(json({ target_lole_h: { value: 3, source: 'user' }, ens_cap_permyriad: { value: null, source: 'default' }, mc_draws: { value: 200, source: 'default' }, site_archetype: 'data_center' }))
      if (u.includes('/island')) return o.noIsland ? r.fulfill(json({ detail: 'none' }, 404)) : r.fulfill(json(island(o.assumed)))
      if (u.includes('eh_template')) return r.fulfill(json({ id: 'eh_datacenter', dc_load: { spec: { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'hybrid' } }, assumed: ['backup.mode', 'architecture'] } }))
      return r.fulfill(json({}, 404))
    })
    await page.goto(`${base}?theme=${theme}&mode=${mode}&view=${o.view ?? 'card'}`)
    await page.getByTestId('harness').waitFor()
    await page.waitForTimeout(500)
    await act(page)
    const f = path.join(out, `16-${name}-${mode}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
