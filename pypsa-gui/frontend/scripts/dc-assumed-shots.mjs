// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** te 20 S2 shots: the DC set-up's "Assumed" chips and their one key per panel (UX 36 U6).
 * Component harness, stubbed API, light theme. node scripts/dc-assumed-shots.mjs [out-dir]   (default: .scratch/template-e2e/shots)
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
const entry = `.dc-assumed-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'template-e2e', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {DcBackupArchFields, DcLoadFields} from './pages/hubDesign/cards/DcSetupFields'
import DcArchitectureSection from './pages/DcArchitectureSection'
import {campusApi} from './api/campusElectrical'
import {resultsApi} from './api/simulation'
import {useUIStore} from './store/uiStore'
import './index.css'
const state = new URLSearchParams(location.search).get('state') || ''
const ONE = [{ cod: '2030-01-01', it_mw: 36 }]
const STAGED = [{ cod: '2027-01-01', it_mw: 12 }, { cod: '2030-01-01', it_mw: 24 }, { cod: '2035-01-01', it_mw: 36 }]
const spec: any = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' },
  phases: state === 'staged' ? STAGED : ONE }
// A fresh project: every template field still the template's (the server's list).
let assumed = ['phases', 'pue_at_design', 'critical_share', 'backup.mode', 'architecture']
;(resultsApi as any).getEhTemplate = async () => ({ dc_load: { spec: { ...spec }, assumed: [...assumed] } })
;(campusApi as any).setDcLoad = async (_p: string, patch: any) => {
  Object.assign(spec, patch)
  assumed = assumed.filter(f => !(f in patch))
  return { spec, series_changed: true }
}
const guided = state === 'guided-fresh'
useUIStore.setState({ currentProject: 'Site A', uiMode: guided ? 'guided' : 'expert',
  readOnly: state === 'viewer', readOnlyReason: state === 'viewer' ? 'locked-by-user' : 'writable' } as any)
const body = state === 'expert-arch'
  ? <><DcBackupArchFields only="architecture" /><DcArchitectureSection name="Site A" /></>
  : state === 'guided-fresh' ? <><DcLoadFields /><DcBackupArchFields /></>
  : <DcLoadFields />
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text text-[11px] flex flex-col gap-2" style={{padding:16,maxWidth:560}} data-testid="harness">{body}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const states = {
    'guided-fresh': async p => { await p.getByLabel('PUE at design').waitFor() },
    'staged': async p => { await p.getByLabel('IT load from 2035').waitFor() },
    'expert-arch': async p => { await p.getByTestId('dc-architecture-own-assumed').waitFor() },
    'after-pue-save': async p => {
      await p.getByLabel('PUE at design').fill('1.35'); await p.getByRole('button', { name: 'Save' }).click()
      await p.getByTestId('dc-assumed-pue_at_design').waitFor({ state: 'detached' })
    },
    'expert-load': async p => { await p.getByLabel('PUE at design').waitFor() },
    'viewer': async p => { await p.getByTestId('dc-load-assumed-key').waitFor() },
  }
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  for (const [name, act] of Object.entries(states)) {
    const page = await browser.newPage({ viewport: { width: 600, height: 420 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`${base}?state=${name}`)
    await act(page)
    const f = path.join(out, `20-assumed-${name}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
