// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** te 20 slice 1 shots: the IT load field on the data-centre set-up (component harness, stubbed API),
 * light. node scripts/it-load-shots.mjs [out-dir]   (default: .scratch/template-e2e/shots)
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
const entry = `.it-load-${process.pid}.tmp`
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
import {DcLoadFields} from './pages/hubDesign/cards/DcSetupFields'
import {campusApi} from './api/campusElectrical'
import {resultsApi} from './api/simulation'
import {useUIStore} from './store/uiStore'
import './index.css'
const state = new URLSearchParams(location.search).get('state') || ''
const ONE = [{ cod: '2030-01-01', it_mw: 36 }]
const STAGED = [{ cod: '2027-01-01', it_mw: 12 }, { cod: '2030-01-01', it_mw: 24 }, { cod: '2035-01-01', it_mw: 36 }]
const spec = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' },
  phases: state.startsWith('staged') ? STAGED : ONE }
;(resultsApi as any).getEhTemplate = async () => ({ dc_load: { spec } })
;(campusApi as any).setDcLoad = state === 'refusal'
  ? async () => { throw { response: { status: 422, data: { detail: { error_kind: 'dc_load_invalid', field: 'dc_load.phases',
      message: 'dc_load.phases: the 2030 peak is 71.2 MW (at 2030-07-03 15:00), above the 40.0 MW grid connection.' } } } } }
  : async () => ({ spec, series_changed: true })
useUIStore.setState({ currentProject: 'Site A', readOnly: state === 'viewer', readOnlyReason: state === 'viewer' ? 'locked-by-user' : 'writable' } as any)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,maxWidth:420}} data-testid="harness"><DcLoadFields /></div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const states = {
    'single': async () => {},
    'staged': async () => {},
    'staged-invalid': async p => { await p.getByLabel('IT load from 2030').fill('0'); await p.getByTestId('dc-load-invalid').waitFor() },
    'refusal': async p => {
      await p.getByLabel('IT load').fill('60'); await p.getByRole('button', { name: 'Save' }).click()
      await p.getByTestId('dc-load-refusal').waitFor()
    },
    'viewer': async () => {},
    'saved': async p => {
      await p.getByLabel('IT load').fill('30'); await p.getByRole('button', { name: 'Save' }).click()
      await p.getByText('Nothing changed yet.', { exact: false }).waitFor()
    },
  }
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  for (const [name, act] of Object.entries(states)) {
    const page = await browser.newPage({ viewport: { width: 460, height: 300 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`${base}?state=${name}`)
    await page.getByLabel('PUE at design').waitFor()
    await act(page)
    const f = path.join(out, `20-it-load-${name}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
