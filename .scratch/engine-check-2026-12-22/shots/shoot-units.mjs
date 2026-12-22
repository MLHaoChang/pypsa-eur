// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4 PR 2 shots, filled-in figures: a temporary page under the frontend (removed in `finally`), the API's answers replaced in the page.
// Run: node shoot-units.mjs <out dir>, then scripts/coord/shots.sh on the PNGs and commit only the .small.png copies here.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5237
const html = path.join(FE, 'src/harnessE4b.tmp.html'), tsx = path.join(FE, 'src/harnessE4b.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE4b.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { REPORT } from './pages/hubDesign/testFixtures'
import { resultsApi } from './api/simulation'
import FmeaTab from './pages/results/FmeaTab'
import { CoptChips } from './pages/results/adequacy'
import { EngineComparison } from './pages/results/McPanel'
import { EhReferenceDesignPanel } from './pages/results/EhReferenceDesignPanel'
import * as displayed from './api/displayedResults'
import { displayedFromRoutes } from './test/displayedFromRoutes'
const q = new URLSearchParams(location.search), view = q.get('view')
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' } as never)
const TWO = 'Nearly equal to another row: the order of the two is not certain.'
const row = (name: string, crit: number, eue: number, order_note?: string) => ({ mode_id: 'gen:' + name + ':forced_outage', name, failure_class: 'A',
  component_class: 'Generator', occurrence_per_year: 4.2, occurrence_basis: 'FOR', severity_eur: crit / 4.2, criticality_eur_per_year: crit,
  delta_eue_mwh: eue, in_metric_scope: true, engine: 'copt', fidelity: 'analytic_convolution', ...(order_note ? { order_note } : {}) })
const rows = [row('gas_engine_1', 912000, 304), row('gas_engine_2', 641000, 213.7, TWO), row('gas_engine_3', 640500, 213.5, TWO), row('biogas_chp', 118000, 39.3)]
const range = { lole_hours: [302.9, 303.6], eue_mwh: [11512, 11526] }
const copt = { engine: 'copt', fidelity: 'analytic_convolution', voll_eur_per_mwh: 3000, per_mode: rows, fleet: { units: 40, must_take: 0, delta_mw: 1 },
  metrics: { lole_hours: 303.6, eue_mwh: 11526, lolp_max: 0.2, time_basis: 'hours_per_year', horizon_years: 1, range } }
const marks = { edited_since_study: false, outage_rows_corrected_text: 'An app update corrected the generator outage figures after the study ran.' }
const report = { ...REPORT, completeness: { ...REPORT.completeness, fmea_top: 'ok' }, sections: { ...REPORT.sections, fmea_top: { status: 'ok', note: null,
  payload: { top: rows.map((r, i) => ({ ...r, rank: i + 1 })), rows, copt_metrics: { range } } } } }
const never = async () => null
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = never
Object.assign(resultsApi, {
  getEhStudy: async () => ({ status: 'done', study: 'eh_study', archetype: 'weak_flexible', report, ...marks }),
  getEhReferenceDesign: async () => ({ ...report, stale: false, ...marks }),
  getFmeaModes: async () => ({ per_mode: rows, source: 'live', voll_eur_per_mwh: 3000, rounding_note: 'rounded' }),
  getWorksheet: async () => ({ version: 1, manual_rows: [], overlays: {} }),
  getFmeca: async () => { throw new Error('mock') },
  getStressScenarios: async () => ({ scenarios: [] }),
})
Object.assign(displayed.displayedResultsApi, displayedFromRoutes(displayed).displayedResultsApi)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 960 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {view === 'chips' ? <><CoptChips copt={copt as never} proxyEnsMwh={null} /><EngineComparison adequacy={null} copt={copt as never} mc={null} /></>
        : view === 'fmea' ? <FmeaTab /> : <EhReferenceDesignPanel />}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessE4b.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, toggle, wait, crop, height) => {
    const p = await (await b.newContext({ viewport: { width: 1000, height: 1000 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE4b.tmp.html?view=${view}&theme=${theme}`, { timeout: 100000 })
    try {
      if (toggle) await p.click(toggle, { timeout: 60000 })
      await p.waitForSelector(wait, { timeout: 60000 })
    } catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    const box = await p.locator(wait).first().boundingBox().catch(() => null)
    const top = Math.max(0, (box?.y ?? 0) + (await p.evaluate(() => scrollY)) - crop)
    await p.setViewportSize({ width: 1000, height: 4000 }); await p.waitForTimeout(200)
    await p.screenshot({ path: path.join(OUT, `${name}.png`), clip: { x: 0, y: top, width: 984, height } })
    await p.context().close()
  }
  const EH = '[data-testid=eh-reference-design-toggle]', OUTAGE = '[data-testid=eh-fmea-outage-rows-corrected]'
  await Promise.all([
    shoot('chips-rounded', 'chips', 'light', null, '[data-testid=copt-rounding-note]', 60, 320),
    shoot('worksheet-order-note', 'fmea', 'light', null, '[data-testid=fmea-order-note]', 330, 480),
    shoot('risks-outage-rows-corrected', 'eh', 'light', EH, OUTAGE, 120, 420),
    shoot('risks-outage-rows-corrected-dark', 'eh', 'dark', EH, OUTAGE, 120, 420),
  ])
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
