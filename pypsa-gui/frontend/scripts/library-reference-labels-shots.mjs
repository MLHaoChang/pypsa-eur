// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** LG-17 PR2 shots: Library cost-reference detail (PV, electrolyser lifecycle, lifecycle unavailable,
 * battery, battery unavailable) and the apply drawer in Guided and Expert, light and dark.
 * API calls are answered by route fixtures. node scripts/library-reference-labels-shots.mjs [out-dir]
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
const entry = `.lib-ref-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'lg17-pr2', 'shots'))
let server, browser
const pageErrors = []

const sum = (technology, basis, code) => ({ scope: 'common', reference_id: 'r', technology, projection_year: 2030,
  currency: 'EUR', currency_year: 2025, capacity_basis: basis, capacity_basis_code: code, includes_grid_connection: true,
  applicability: 'DEA Danish representative technology benchmark', publisher: 'Danish Energy Agency and Energinet',
  licence: 'CC-BY-4.0', attribution: 'Danish Energy Agency / Energinet technology catalogues, August 2026.',
  source_url: 'https://ens.dk/media/8615/download' })
const val = (v, y, s) => ({ key: 'k', label: 'Investment', parameter: 'overnight', value: v, unit: 'EUR/MW', currency: 'EUR',
  currency_year: y, projection_year: 2030, source: s })
const pack = { stamp: 's', version: '2026-10-20', chosen_by: 'latest_generic', note: null }
const LIFE = { source_release: 'August 2026', currency: 'EUR', currency_year: 2025, price_basis: 'real',
  not_stated: ['compression electricity is not stated separately from the stack+BOP figure', 'cooling-water flow and cooling load are not stated',
    'stack replacement cost is not published (note P)', 'pressure above 80 bar and storage are outside the source boundary',
    'a fifth item', 'a sixth item', 'a seventh item'] }
const detail = (tech, extra = {}) => ({ scope: 'common', reference: { ...sum(tech, 'MW_e AC output', 'output_electric_ac'),
  included_costs: 'Total investment includes grid connection.', unmapped_terms: [], source_sheet: 's', source_cells: {} }, pack,
  comparison: [{ parameter: 'overnight', pack_stamp: 'p', differs: true, reference: val(556220, 2025, 'Danish Energy Agency / Energinet; 22 Utility-scale PV!E17'),
    pack: val(482478, 2020, 'Danish Energy Agency, technology-data v0.14.0') }], ...extra })
const NULLS = { scope: 'common', reference: null, pack: null, comparison: null }
const SCEN = {
  pv: ['solar-utility', detail('solar-utility')],
  lifecycle: ['electrolysis-aec-100mw', detail('electrolysis-aec-100mw', { lifecycle: LIFE })],
  'lifecycle-unavailable': ['electrolysis-aec-100mw', detail('electrolysis-aec-100mw', { lifecycle_unavailable: 'boom' })],
  battery: ['li-ion-utility', { ...NULLS, battery: { ...LIFE, money_note: 'EUR 2020, real (2024 prices deflated by 0.84); no conversion to nominal or to another year',
    cycle_life_status: 'reference_only_conditions_unstated', not_stated: LIFE.not_stated.slice(0, 2) } }],
  'battery-unavailable': ['li-ion-utility', { ...NULLS, battery_unavailable: 'malformed' }],
}
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {LibraryReferences} from './pages/results/investment/LibraryReferences'
import {ReferenceApplyDrawer} from './pages/results/investment/ReferenceApplyDrawer'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Demo' } as never)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient()}>
    <div className="bg-panel text-text text-[11px]" style={{padding:16,width:620}} data-testid="harness">
      {q.get('drawer') ? <ReferenceApplyDrawer open onClose={() => {}} componentClass="Generator" name="pv" technology="solar-utility" projectionYear={2030}/>
        : <LibraryReferences/>}
    </div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  const shoot = async (name, theme, mode, scen, drawer) => {
    const [tech, det] = SCEN[scen]
    const page = await browser.newPage({ viewport: { width: 900, height: 900 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.addInitScript(m => { localStorage.setItem('network-diagram:ui-mode', m); localStorage.setItem('network-diagram:ui-mode-explicit', '1') }, mode)
    const json = body => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    await page.route('**/api/library/references', r => r.fulfill(json([sum(tech, 'MW_e AC output', 'output_electric_ac')])))
    await page.route('**/api/library/references/**', r => r.fulfill(json(det)))
    await page.route('**/api/generators**', r => r.fulfill(json([{ name: 'pv' }])))
    await page.route('**/api/library_reference/preview', r => r.fulfill(json({ card: null, needs: [{ confirmation: 'dc_ac', text: 'This PV cost is per MW of AC output. Left unticked, nothing is applied.' }],
      missing: ['dc_ac'], notes: [], rows: [{ field: 'overnight_cost', new: 556220, differs: true, reference: { parameter: 'overnight', value: 556220, unit: 'EUR/MW', currency_year: 2025, projection_year: 2030, source: 'Danish Energy Agency / Energinet; 22 Utility-scale PV!E17', cell: 'E17', label: 'Nominal investment' },
        pack: null }], pack, licence: 'CC-BY-4.0', attribution: 'x' })))
    await page.goto(`${base}?theme=${theme}${drawer ? '&drawer=1' : ''}`)
    if (drawer) { await page.getByTestId('ref-apply-waiting').waitFor() }
    else { await page.getByRole('button', { name: '2030' }).click(); await page.getByTestId('lib-reference-detail').waitFor() }
    const f = path.join(out, `lg17-pr2-${name}-${theme}.png`)
    await (drawer ? page : page.getByTestId('harness')).screenshot({ path: f }); console.log(f)
    await page.close()
  }
  for (const theme of ['light', 'dark']) {
    for (const s of Object.keys(SCEN)) await shoot(s, theme, 'guided', s, false)
    await shoot('drawer-guided', theme, 'guided', 'pv', true)
    await shoot('drawer-expert', theme, 'expert', 'pv', true)
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
