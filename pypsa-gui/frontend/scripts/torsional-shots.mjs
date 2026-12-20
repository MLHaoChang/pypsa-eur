// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC 08 PR 2 shots: the step-2 shaft-oscillation line (Guided all-pass, one fail) and the Expert band table,
 * light and dark (component harness, no API).
 * node scripts/torsional-shots.mjs [out-dir]   (default: .scratch/dc08-torsional-ui)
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
const entry = `.torsional-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc08-torsional-ui'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {Torsional} from './pages/hubDesign/cards/LoadSmoothingCard'
import './index.css'
if (new URLSearchParams(location.search).get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const R = (o: object) => ({ machine: 'genset_1', mode_hz: 9.5, f_lo_hz: 8.5, f_hi_hz: 10.5, limit_mw: 0.25, before_mw: 1.5, after_mw: 0.1, state: 'pass_shaped', reason: '', assumed: [], ...o })
const ok = [R({}), R({ machine: 'genset_2', mode_hz: 14.2, f_lo_hz: 13.2, f_hi_hz: 15.2, limit_mw: 0.31, before_mw: 0.2, after_mw: 0.2, state: 'pass', assumed: ['eps'] })]
const bad = [...ok, R({ machine: 'genset_3', state: 'fail', after_mw: 0.6, reason: "Even after shaping, the connection point still exceeds this band's limit. The ramp limit or the battery's charge recovery brings the oscillation back." }),
  R({ machine: null, mode_hz: null, limit_mw: null, before_mw: null, after_mw: null, state: 'emt', reason: 'A sub-synchronous resonance lies close to this band, so a detailed (EMT) study is needed. This check cannot judge it.' })]
const Box = ({ id, children }: any) => <div data-testid={id} className="bg-panel text-text text-xs border border-border rounded" style={{padding:16,width:760}}>{children}</div>
createRoot(document.getElementById('root')!).render(<div className="flex flex-col gap-3" style={{padding:8}}>
  <Box id="guided-pass"><Torsional run={{ torsional: ok } as any} expert={false} /></Box>
  <Box id="guided-fail"><Torsional run={{ torsional: bad } as any} expert={false} /></Box>
  <Box id="expert"><Torsional run={{ torsional: bad } as any} expert /></Box>
</div>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const theme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: 800, height: 700 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}`)
    await page.getByTestId('expert').waitFor()
    for (const id of ['guided-pass', 'guided-fail', 'expert']) {
      if (theme === 'dark' && id !== 'expert') continue
      const f = path.join(out, `dc08-torsional-${id}-${theme}.png`)
      await page.getByTestId(id).screenshot({ path: f }); console.log(f)
    }
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
