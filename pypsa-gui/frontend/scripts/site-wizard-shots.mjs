// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** te 20 slice 4 shots: Set up your own site in the New project wizard (component harness, stubbed API),
 * light. node scripts/site-wizard-shots.mjs [out-dir]   (default: .scratch/template-e2e/shots)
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
const entry = `.site-wizard-${process.pid}.tmp`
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
import NewProjectWizard from './layout/NewProjectWizard'
import {projectsApi} from './api/projects'
import {useUIStore} from './store/uiStore'
import form from './pages/hubDesign/siteFormFixture.json'
import './index.css'
const state = new URLSearchParams(location.search).get('state')
;(projectsApi as any).getSiteTemplateForm = async () => form
;(projectsApi as any).createFromTemplate = async () => { throw { response: { status: 422, data: { detail: {
  code: 'site_params_invalid', field: 'connection_mw', message: 'Connection limit (MW): must be above 0' } } } } }
useUIStore.setState({ uiMode: 'expert', uiModeExplicit: true } as any)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text" style={{maxWidth:820}} data-testid="harness">
      <NewProjectWizard existingProjects={[]} onConfirm={() => {}} onClose={() => {}} isPending={false} initialTab="template" />
    </div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const open = async p => { await p.getByTestId('wizard-template-own-site').click(); await p.getByTestId('site-create').waitFor() }
  const states = {
    'form-open': open,
    'validation': async p => {
      await open(p)
      const f = p.getByLabel('Connection limit (MW)').first()
      await f.fill('0'); await p.getByTestId('site-create').click().catch(() => {})
      await p.getByRole('alert').first().waitFor()
    },
  }
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  for (const [name, act] of Object.entries(states)) {
    const page = await browser.newPage({ viewport: { width: 900, height: 900 }, deviceScaleFactor: 1 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`${base}?state=${name}`)
    await page.getByTestId('wizard-template-own-site').waitFor()
    await act(page)
    if (name === 'validation') await page.getByRole('alert').first().scrollIntoViewIfNeeded()
    else await page.getByTestId('wizard-template-own-site').evaluate(el => el.scrollIntoView({ block: 'start' }))
    const f = path.join(out, `20-site-wizard-${name}.png`)
    await page.screenshot({ path: f, fullPage: false }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
