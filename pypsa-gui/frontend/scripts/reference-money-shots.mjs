// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Shots: the Library's cost references (list line, comparison table) and the apply drawer with its
 * reference picker (component harness, no API).
 * node scripts/reference-money-shots.mjs [out-dir]   (default: .scratch/money-notation/shots)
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
const entry = `.reference-money-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'money-notation', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {LibraryReferences} from './pages/results/investment/LibraryReferences'
import {libraryReferencesApi} from './api/libraryReferences'
import {networkApi} from './api/network'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Demo', uiMode: q.get('mode'), mode: q.get('mode') } as never)
const SOURCE = 'Danish Energy Agency / Energinet; 22 Utility-scale PV!E17'
const PV = { scope: 'common', reference_id: 'r', technology: 'solar-utility', projection_year: 2030, currency: 'EUR', currency_year: 2025,
  capacity_basis: 'MW_e AC output', capacity_basis_code: 'output_electric_ac', includes_grid_connection: true,
  applicability: 'DEA Danish representative technology benchmark', publisher: 'Danish Energy Agency and Energinet', licence: 'CC-BY-4.0',
  attribution: 'Danish Energy Agency / Energinet technology catalogues, August 2026.', source_url: 'https://ens.dk' }
const value = (v, year, source) => ({ value: v, unit: 'EUR/MW', currency_year: year, projection_year: 2030, source })
const pack = { stamp: 's', version: '2026-10-20', chosen_by: 'latest_generic', note: null }
Object.assign(libraryReferencesApi, {
  list: async () => [PV],
  detail: async () => ({ scope: 'common', pack, reference: { ...PV, included_costs: 'Fixed-tilt total investment includes grid connection.', unmapped_terms: [], source_sheet: 's', source_cells: {} },
    comparison: [{ parameter: 'overnight', pack_stamp: 'p', differs: true, reference: value(556220.85, 2025, SOURCE), pack: value(482478.5, 2020, 'Danish Energy Agency, technology-data v0.14.0') }] }),
  preview: async () => ({ card: null, missing: ['money_year'], notes: [], pack, licence: 'CC-BY-4.0', attribution: PV.attribution,
    needs: [{ confirmation: 'money_year', text: '2025 EUR price data, read as 2020 money: not adjusted for inflation. Compared with the default it replaces (2020 EUR). Left unticked, nothing is applied.' }],
    rows: [{ field: 'overnight_cost', new: 556220.85, differs: true, reference: { ...value(556220.85, 2025, SOURCE), parameter: 'overnight', cell: 'E17', label: 'Nominal investment' }, pack: value(482478.5, 2020, 'technology-data v0.14.0') }] }),
})
Object.assign(networkApi, { getGenerators: async () => [{ name: 'pv' }], getLinks: async () => [] })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient()}><div data-testid="harness" className="p-4 text-[11px]" style={{ width: 640 }}><LibraryReferences /></div></QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const mode of ['guided', 'expert']) {
    for (const theme of ['light', 'dark']) {
      const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 })
      page.on('pageerror', e => { pageErrors.push(e.message) })
      await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&mode=${mode}`)
      const shoot = async (locator, name) => {
        const f = path.join(out, `${name}-${mode}-${theme}.png`)
        await locator.screenshot({ path: f }); console.log(f)
      }
      await page.getByRole('button', { name: 'Utility-scale PV, fixed tilt, 2030' }).click()
      await page.getByTestId('lib-reference-comparison').waitFor()
      await shoot(page.getByTestId('lib-reference-group'), 'library')
      await page.getByTestId('lib-reference-asset').selectOption('pv')
      await page.getByTestId('lib-reference-use').click()
      await page.getByTestId('ref-apply-comparison').waitFor()
      await shoot(page.getByTestId('ref-apply-drawer'), 'drawer')
      await page.close()
    }
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
