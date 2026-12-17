// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC 48 PR3 shots: a PSS/E case's model assignment, Expert table (open) and Guided list, plus the
 * older-run line, light and dark (component harness, no API).
 * node scripts/model-assignment-shots.mjs [out-dir]   (default: .scratch/dc-template-study-chain/shots)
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
const entry = `.model-assignment-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-study-chain', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {ModelAssignment} from './pages/CampusModelAssignment'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const ROWS = [
  { unit_id: 'GRID', kind: 'grid', records: 'GENCLS', status: 'modelled', note: 'infinite bus (H = 0) until the islanding trip' },
  { unit_id: 'GT1', kind: 'genset', records: 'GENROU GGOV1 ESST4B IEEEST', status: 'placeholder', note: 'typical or assumed values: ESST4B 12, GGOV1 31, IEEEST 9 (see Drafted values)' },
  { unit_id: 'GT2', kind: 'genset', records: 'GENROU GGOV1 ESST4B IEEEST', status: 'placeholder', note: 'typical or assumed values: ESST4B 12, GGOV1 31, IEEEST 9 (see Drafted values)' },
  { unit_id: 'BESS1', kind: 'bess', records: '', status: 'pending', note: 'REGFM_A1: parameters by name in gfm_models.csv, record pending (no public layout)' },
  { unit_id: 'PV1', kind: 'pv', records: '', status: 'placeholder', note: 'omitted from this .dyr (see Omissions); the PSS/E v35 pack gives it the generic WECC converter set (assumed), not OEM parameters' },
  { unit_id: 'LOAD1', kind: 'load', records: '', status: 'pending', note: 'DC load model (constant-power electronic share): parameters by name in dc_load_models.csv, record pending (no public layout); the load is static in the .raw' },
]
const EVERY = [...ROWS,
  { unit_id: 'SC1', kind: 'compensator', records: '', status: 'missing', note: 'a STATCOM: no dynamic model is drafted for it' },
  { unit_id: 'X1', kind: 'genset', records: '', status: 'some_new_status', note: 'a note this view has no words for' },
]
// DC 48 CC: a combined-cycle unit as its gas turbine and its own steam-turbine machine
const CC = [...ROWS.filter(r => r.unit_id !== 'GT2'),
  { unit_id: 'GEN1', kind: 'genset', records: 'GENSAL GGOV1 SEXS', status: 'placeholder', note: 'typical or assumed values: GENSAL 9, GGOV1 34, SEXS 5 (see Drafted values)' },
  { unit_id: 'GEN1_ST', kind: 'genset', records: 'GENSAL TGOV1 SEXS', status: 'placeholder', note: 'steam turbine of combined-cycle GEN1; GENSAL for a round-rotor GENROU (assumed); typical or assumed values: GENSAL 12, SEXS 6, TGOV1 7 (see Drafted values)' },
]
const guided = q.get('mode') === 'guided'
const state = q.get('state')
const rows = state === 'older-run' ? null : state === 'every-status' ? EVERY : state === 'cc' ? CC : ROWS
createRoot(document.getElementById('root')!).render(
  <div className="bg-panel text-text text-[12px]" style={{padding:16,maxWidth:900}} data-testid="harness">
    <div className="flex items-center gap-3"><span>Period 2030, hour 12</span><span className="text-muted">7 files, 41 kB</span></div>
    <ModelAssignment rows={rows} guided={guided} />
  </div>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const theme of ['light', 'dark']) for (const [mode, state] of [['expert', 'today'], ['guided', 'today'], ['expert', 'every-status'], ['guided', 'every-status'], ['expert', 'older-run'], ['expert', 'cc']]) {
    const page = await browser.newPage({ viewport: { width: 940, height: 420 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&mode=${mode}&state=${state}`)
    await page.getByTestId('harness').waitFor()
    await page.evaluate(() => document.querySelector('details')?.setAttribute('open', ''))
    const f = path.join(out, `dc48-pr3-model-assignment-${mode}-${state}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
