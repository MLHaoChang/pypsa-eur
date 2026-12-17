/** DC COH 29b shot: the certification note when a sampled pocket's Monte Carlo drew no outage (the generic
 * site's two feeders). Component harness, stubbed API, light theme; the report is the backend's own JSON.
 * node scripts/coh29b-undrawn-shots.mjs <report.json> [out-dir]   (default: .scratch/dc-template-coherence-2026-12-10/shots)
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
const entry = `.coh29b-undrawn-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const report = JSON.parse(await fs.readFile(process.argv[2], 'utf8'))
const out = path.resolve(process.argv[3] || path.join(root, '..', '..', '.scratch', 'dc-template-coherence-2026-12-10', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {EhReferenceDesignPanel} from './pages/results/EhReferenceDesignPanel'
import {resultsApi} from './api/simulation'
import {useUIStore} from './store/uiStore'
import './index.css'
const r = resultsApi as any
for (const k of ['getEhStudy', 'getEhRedundancy', 'getEhLevers', 'getEhDtc', 'getEhDtcPlanning', 'getEhTemplate', 'getEhReadiness']) r[k] = async () => null
r.getEhReferenceDesign = async () => (${JSON.stringify(report)})
useUIStore.setState({ currentProject: 'Site A', uiMode: 'expert' } as any)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,maxWidth:560}} data-testid="harness"><EhReferenceDesignPanel /></div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  const page = await browser.newPage({ viewport: { width: 600, height: 900 }, deviceScaleFactor: 2 })
  page.on('pageerror', e => { pageErrors.push(e.message) })
  await page.route(u => u.pathname.startsWith('/api/'), route => route.fulfill({ status: 404, json: { detail: 'not stubbed' } }))
  await page.goto(base)
  await page.getByTestId('harness').waitFor()
  const toggle = page.getByTestId('eh-reference-design-toggle')
  if (await toggle.count()) await toggle.click()
  const note = page.getByTestId('eh-certification-feeders')
  await note.waitFor()
  console.log('NOTE:', await note.innerText())
  const f = path.join(out, '29b-no-outage-drawn-light.png')
  await note.locator('xpath=..').screenshot({ path: f }); console.log(f)
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
