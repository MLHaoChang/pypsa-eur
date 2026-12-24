// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Pictures of a battery's control and of how results count the batteries: the app's own components on a temporary
// page (removed in `finally`), with the engine's answers for the hub of tests/test_energy_hub_battery_rule.py.
// Run: node shoot.mjs <dir with eh.json and catalogue.json>, then scripts/coord/shots.sh on the PNGs.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5238
const html = path.join(FE, 'src/harnessBattery.tmp.html'), tsx = path.join(FE, 'src/harnessBattery.tmp.tsx')
const EH = JSON.parse(fs.readFileSync(path.join(OUT, 'eh.json'))), CATALOGUE = JSON.parse(fs.readFileSync(path.join(OUT, 'catalogue.json')))
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessBattery.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { resultsApi, simulationApi } from './api/simulation'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from './pages/hubDesign/hubDesignStore'
import { ResultsCard } from './pages/hubDesign/cards/ResultsCard'
import { McPanel } from './pages/results/McPanel'
import { FrontView } from './pages/results/front/FrontView'
import { record } from './pages/results/front/testFixtures'
import { AssetFieldsEdit } from './layout/properties/AssetFields'
import schemas from './test/fixtures/assetSchema.json'
const q = new URLSearchParams(location.search), D = (window as any).__EH as Record<string, any>
const view = q.get('view')!, kase = q.get('case')!, c = D[kase]
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: view === 'guided' ? 'guided' : 'expert', currentProject: 'Demo' } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' } as never)
for (const api of [resultsApi, simulationApi]) for (const k of Object.keys(api)) if (k.startsWith('get')) (api as never)[k] = async () => null
const cert = c?.cert
Object.assign(resultsApi, {
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getEhStudy: async () => ({ status: 'done', archetype: 'strong_grid', report: c.report, edited_since_study: false }),
  getEhReview: async () => ({ status: 'ok', source: 'stored report', stale: false, ...c.review }),
  getMc: async () => ({ status: 'done', error: null, started_at: 1, finished_at: 2, edited_since_study: false,
    result: { engine: 'mc', fidelity: 'sequential_mc', elcc: [], warning: '',
      goal: { target_lole_h: cert.target_lole_h, verdict: cert.verdict === 'inconclusive' ? 'not_confident' : cert.verdict === 'fail' ? 'miss' : 'pass', settle_draws: null, target_source: 'stored',
        ...(cert.undecided_by_battery && { undecided_by_battery: true, settle_reason: 'the goal is met by only one of the two results, with and without the batteries\\' help' }) },
      metrics: { lole_hours: cert.mc_lole_h, lole_ci: cert.lole_ci, eue_mwh: cert.eue_mwh ?? 900, eue_ci: cert.eue_ci ?? [850, 950], by_period: {}, n_samples: 400, converged: true,
        time_basis: 'hours_per_year', horizon_years: 1, resolution_floor_h: 0.07,
        batteries: { ...cert.batteries, beside: cert.batteries.beside && { ...cert.batteries.beside, lole_hours: cert.batteries.beside.lole_h_per_year } } } } }),
})
function Form() {
  const [fs, set] = useState<Record<string, string>>(kase === 'none' ? { name: 'bess', relief_control: 'none' } : kase === 'automatic' ? { name: 'bess', relief_control: 'automatic' }
    : kase === 'filled' ? { name: 'bess', relief_control: 'automatic', relief_protects: '["grid_import","old_tie"]', relief_response_s: '1', relief_failure_on_demand: '0.01', relief_source: 'site test' } : { name: 'bess' })
  return <div className="grid grid-cols-2 gap-x-2 gap-y-1.5"><AssetFieldsEdit schema={(schemas as any).StorageUnit} fs={fs} set={set as never} current={fs} carriers={[]} buses={[]} /></div>
}
const front = record()
for (const p of (front.result as any).points) p.mc = { ...p.mc, batteries: D.held.cert.batteries }
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: view === 'form' ? 300 : 760 }} className="bg-bg text-text p-3">
      {view === 'guided' ? <ResultsCard /> : view === 'expert' ? <McPanel /> : view === 'form' ? <Form /> : <FrontView front={front} eh={null} testId="front-view" />}
    </div>
  </QueryClientProvider>)
`)
const FLOW = { sections: [{ section: 'connection', connection_limit: { mw: 60, refusal: null, links: ['grid_import', 'grid_import_2'] } }], run_request: {}, deferred: false }
const SHOTS = [
  ['guided-held', 'guided', 'light', 'held'], ['guided-held-dark', 'guided', 'dark', 'held'], ['guided-undecided', 'guided', 'light', 'undecided'],
  ['expert-held', 'expert', 'light', 'held'], ['expert-controlled', 'expert', 'light', 'controlled'], ['expert-incomplete', 'expert', 'light', 'incomplete'],
  ['expert-unknown-undecided-dark', 'expert', 'dark', 'undecided'], ['expert-unknown-decided', 'expert', 'light', 'decided'],
  ['form-not-stated', 'form', 'light', 'empty'], ['form-none', 'form', 'light', 'none'], ['form-automatic', 'form', 'light', 'automatic'], ['form-filled-dark', 'form', 'dark', 'filled'],
  ['cost-curve', 'front', 'light', 'held']]
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessBattery.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const only = process.argv[3]
  for (const [name, view, theme, kase] of SHOTS.filter(s => !only || s[0].includes(only))) {
    try {
      const p = await (await b.newContext({ viewport: { width: view === 'form' ? 324 : 800, height: 1100 }, deviceScaleFactor: 2 })).newPage()
      p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
      await p.addInitScript(d => { window.__EH = d }, EH)
      await p.route(/:\d+\/api\//, r => { const u = r.request().url()
        return /\/catalogue(\?|$)/.test(u) ? r.fulfill({ json: CATALOGUE }) : /\/flow(\?|$)/.test(u) ? r.fulfill({ json: FLOW })
          : /\/links/.test(u) ? r.fulfill({ json: [{ name: 'grid_import' }, { name: 'grid_import_2' }] }) : r.fulfill({ status: 404, json: { detail: 'mock' } }) })
      await p.goto(`http://127.0.0.1:${PORT}/src/harnessBattery.tmp.html?view=${view}&theme=${theme}&case=${kase}`)
      if (view === 'expert') await p.getByTestId('mc-toggle').click({ timeout: 60000 })
      if (view === 'form') { await p.getByTestId('panel-lens').selectOption('adequacy'); await p.getByTestId('panel-depth').getByRole('button').last().click() }
      const at = view === 'form' ? p.getByTestId('asset-enum-relief_control') : view === 'front' ? p.getByTestId('front-view-batteries') : p.getByTestId('battery-note')
      await at.waitFor({ timeout: 25000 }); await p.waitForTimeout(400)
      const z = await at.boundingBox()
      const top = view === 'expert' ? (await p.getByTestId('mc-metrics').boundingBox()).y - 8 : view === 'front' ? Math.max(0, z.y - 560) : view === 'form' ? z.y - 24 : 0
      const height = view === 'form' ? 330 : z.y + z.height - top + 40
      await p.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true, clip: { x: 0, y: top, width: view === 'form' ? 324 : 784, height } })
      console.log(name, 'ok')
    } catch (e) { console.log(name, String(e).slice(0, 200), (await b.contexts().at(-1)?.pages()[0]?.innerText('body').catch(() => ''))?.slice(0, 500)); }
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
