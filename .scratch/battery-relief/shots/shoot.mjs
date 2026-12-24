// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Pictures of a battery's control and of how results count the batteries: the app's own components on a temporary
// page (removed in `finally`), with the engine's answers for the hub of tests/test_energy_hub_battery_rule.py.
// Run: node shoot.mjs <dir with eh.json (one entry per case, and the server's `notes`) and catalogue.json>, then scripts/coord/shots.sh on the PNGs.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5238
const html = path.join(FE, 'src/harnessBattery.tmp.html'), tsx = path.join(FE, 'src/harnessBattery.tmp.tsx'), compare = path.join(FE, 'src/pages/harnessCompare.tmp.tsx')
const EH = JSON.parse(fs.readFileSync(path.join(OUT, 'eh.json'))), CATALOGUE = JSON.parse(fs.readFileSync(path.join(OUT, 'catalogue.json')))
// The comparison's study table is private to its page: a copy that also exports it.
fs.writeFileSync(compare, fs.readFileSync(path.join(FE, 'src/pages/CompareView.tsx'), 'utf8') + '\nexport { StudyTable }\n')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessBattery.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { useEffect, useState } from 'react'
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
import { usePanelView } from './catalogue/panelStore'
import * as displayed from './api/displayedResults'
import { displayedFromRoutes } from './test/displayedFromRoutes'
import { LoopPanel } from './pages/results/LoopPanel'
import { MarginLoopPanel } from './pages/results/MarginLoopPanel'
import { ReserveMarginPanel } from './pages/results/ReserveMarginPanel'
import FmeaTab from './pages/results/FmeaTab'
import { EhReferenceDesignPanel } from './pages/results/EhReferenceDesignPanel'
import { StudyTable } from './pages/harnessCompare.tmp'
import { AssetFieldsEdit } from './layout/properties/AssetFields'
import schemas from './test/fixtures/assetSchema.json'
const q = new URLSearchParams(location.search), D = (window as any).__EH as Record<string, any>
const view = q.get('view')!, kase = q.get('case')!, c = D[kase]
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: view.startsWith('guided') ? 'guided' : 'expert', currentProject: 'Demo' } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'results' } as never)
for (const api of [resultsApi, simulationApi]) for (const k of Object.keys(api)) if (k.startsWith('get')) (api as never)[k] = async () => null
// A result from before BATTERY-RELIEF-2 has no batteries; one off the grid counts them all.
const cert = c?.cert
const held = D.held.cert.batteries
if (kase === 'off-grid') { const b = { uses: [{ ...held.uses[0], use: 'off_grid', code: null, reason: null }], connection_unknown: [], rule_notes: 0,
  notes: ['No grid connection found: treated as off the grid, so “bess” counts in full. If the site has a grid connection, add it.'] }
  c.review.summary.batteries = b; cert.batteries = b }
if (kase === 'old') { delete c.review.summary.batteries; delete cert.batteries }
const row = (over = {}) => ({ solve_status: 'ok', condition: 'optimal', cost_eur: 1234567, ens_mwh: 12.5, cap_mwh: 40, binding: 'system_cap', plateau: false,
  mc: { engine: 'mc', fidelity: 'sequential_mc', lole_hours: 453.6, lole_ci: [420, 487], eue_mwh: 412.5, eue_ci: [388, 437], n_samples: 500, by_period: {}, batteries: held }, ...over })
const loop = { status: 'unreachable', target_lole_h: 350, basis: 'hours_per_horizon', horizon_years: 1, draws: 500, seed: 0, max_solves: 8, restore: 'base', base_restored: true,
  confident: false, resolution_floor_h: 0.07, solves_used: 2, final: null, verdict: 'This search did not reach the target; a larger plan may.', warning: '', error: null, started_at: 1, finished_at: 2, batteries: held }
Object.assign(resultsApi, {
  getCouplingLoop: async () => ({ ...loop, study: 'coupling_loop', eps0: 100, eps_star: null, iterations: [row({ eps_permyriad: 100 }), row({ eps_permyriad: 25 })] }),
  getMarginLoop: async () => ({ ...loop, study: 'margin_loop', lever: 'reserve_margin', lever_label: 'planning reserve margin', lever_unit: '%', margin0: 0.21, margin_tight: 0.2, margin_ceiling: 2.2,
    lever_star: null, probe_solves: 1, iterations: [row({ lever_value: 0.21 }), row({ lever_value: 0.84 })] }),
  getReserveMargin: async () => ({ margin: 0.15, horizon_wide: true, battery_note: D.notes.margin, derating_bases: { FOR: 1 },
    by_period: [{ period: 'ALL', peak_mw: 80, required_mw: 92, firm_mw: 107, margin_achieved: 0.34, met: true, binding: false, n_peak_hours: 1, peak_snapshots: ['2030-01-01 18:00:00'], max_achievable_mw: 107, max_achievable_unbounded: false, net_window: null }],
    assets: [{ name: 'bess', period: 'ALL', kind: 'storage', capacity_mw: 25, derate: 0.98, basis: 'FOR', source: 'asset', extendable: false, firm_mw: 24.5, energy_limited: true, profile_kind: 'none', nettable: false, netted: false, derate_net: null }] }),
  getFmeaModes: async () => ({ source: 'eh_study', study_finished_at: 1790000000, voll_eur_per_mwh: 5000, battery_note: D.notes.sweep, per_mode: ['grid_import', 'grid_import_2'].map((name, i) => ({ mode_id: 'link:' + name + ':forced_outage', name, failure_class: 'B', component_class: 'Link',
    occurrence_per_year: 4 - i, occurrence_basis: 'FOR', severity_eur: 9000, criticality_eur_per_year: 9000 * (4 - i), delta_eue_mwh: 1.8, in_metric_scope: true, engine: 'lp', fidelity: 'dispatch' })) }),
  getFmeca: async () => { throw new Error('not in this picture') }, getWorksheet: async () => ({ version: 1, manual_rows: [], overlays: {} }), getStressScenarios: async () => ({ scenarios: [] }),
  getEhReferenceDesign: async () => c.report,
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
Object.assign(displayed.displayedResultsApi, displayedFromRoutes(displayed as never).displayedResultsApi)
const study = (name: string, notes: string[], hours: number) => ({ name, eh_study: { status: 'done', edited_since_study: false, achieved_ens_permyriad: 1.2, ens_cap_permyriad: 5, mc_lole_h: hours, certified: false, verdict: 'fail', battery_notes: notes } })
const Panel = ({ loop: LoopPanel, margin: MarginLoopPanel, reserve: ReserveMarginPanel, fmea: FmeaTab, hub: EhReferenceDesignPanel } as Record<string, () => JSX.Element>)[view]
function Form() {
  // The way the results' link opens the field in Guided.
  useEffect(() => { if (view === 'guided-form') usePanelView.getState().setReveal({ scope: 'StorageUnit', asset: 'bess', key: 'relief_control' } as never) }, [])
  const [fs, set] = useState<Record<string, string>>(kase === 'none' ? { name: 'bess', relief_control: 'none' } : kase === 'automatic' ? { name: 'bess', relief_control: 'automatic' }
    : kase === 'filled' ? { name: 'bess', relief_control: 'automatic', relief_protects: '["grid_import","old_tie"]', relief_response_s: '1', relief_failure_on_demand: '1', relief_source: 'site test' } : { name: 'bess' })
  return <div className="grid grid-cols-2 gap-x-2 gap-y-1.5"><AssetFieldsEdit schema={(schemas as any).StorageUnit} fs={fs} set={set as never} current={fs} carriers={[]} buses={[]} /></div>
}
const front = record()
for (const p of (front.result as any).points) p.mc = { ...p.mc, batteries: D.held.cert.batteries }
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: view.endsWith('form') ? 300 : 760 }} className="bg-bg text-text p-3">
      {Panel ? <Panel /> : view === 'compare' ? <StudyTable a={study('Without a control', held.notes, 453.6) as never} b={study('With a control', D.controlled.cert.batteries.notes, 86.2) as never} />
        : view === 'guided' ? <ResultsCard /> : view === 'expert' ? <McPanel /> : view.endsWith('form') ? <Form /> : <FrontView front={front} eh={null} testId="front-view" />}
    </div>
  </QueryClientProvider>)
`)
const FLOW = { sections: [{ section: 'connection', connection_limit: { mw: 60, refusal: null, links: ['grid_import', 'grid_import_2'] } }], run_request: {}, deferred: false }
const SHOTS = [
  ['guided-held', 'guided', 'light', 'held'], ['guided-held-dark', 'guided', 'dark', 'held'], ['guided-undecided', 'guided', 'light', 'undecided'],
  ['expert-held', 'expert', 'light', 'held'], ['expert-controlled', 'expert', 'light', 'controlled'], ['expert-incomplete', 'expert', 'light', 'incomplete'],
  ['expert-unknown-undecided-dark', 'expert', 'dark', 'undecided'], ['expert-unknown-decided', 'expert', 'light', 'decided'],
  ['form-not-stated', 'form', 'light', 'empty'], ['form-none', 'form', 'light', 'none'], ['form-automatic', 'form', 'light', 'automatic'], ['form-filled-dark', 'form', 'dark', 'filled'],
  ['cost-curve', 'front', 'light', 'held'],
  ['loop', 'loop', 'light', 'held'], ['margin-loop', 'margin', 'light', 'held'], ['reserve-margin', 'reserve', 'light', 'held'], ['failure-check', 'fmea', 'light', 'held'],
  ['hub-design', 'hub', 'light', 'held'], ['compare', 'compare', 'light', 'held'],
  ['guided-off-grid', 'guided', 'light', 'off-grid'], ['guided-old-study', 'guided', 'light', 'old'],
  ['guided-form', 'guided-form', 'light', 'filled'], ['form-links-unread', 'form', 'light', 'automatic', 'unread'], ['form-no-links', 'form', 'light', 'automatic', 'none']]
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnessBattery.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const only = process.argv[3]
  for (const [name, view, theme, kase, links] of SHOTS.filter(s => !only || s[0].includes(only))) {
    const isForm = view.endsWith('form')
    try {
      const p = await (await b.newContext({ viewport: { width: isForm ? 324 : 800, height: 1100 }, deviceScaleFactor: 2 })).newPage()
      p.on('pageerror', e => console.log(name, 'pageerror', String(e.stack).slice(0, 900)))
      await p.addInitScript(d => { window.__EH = d }, EH)
      await p.route(/:\d+\/api\//, r => { const u = r.request().url()
        return /\/catalogue(\?|$)/.test(u) ? r.fulfill({ json: CATALOGUE }) : /\/flow(\?|$)/.test(u) ? (links ? r.fulfill({ status: 404, json: {} }) : r.fulfill({ json: FLOW }))
          : /\/links/.test(u) ? links ? r.fulfill(links === 'none' ? { json: [] } : { status: 500, json: { detail: 'mock' } }) : r.fulfill({ json: [{ name: 'grid_import' }, { name: 'grid_import_2' }] }) : r.fulfill({ status: 404, json: { detail: 'mock' } }) })
      await p.goto(`http://127.0.0.1:${PORT}/src/harnessBattery.tmp.html?view=${view}&theme=${theme}&case=${kase}`)
      if (view === 'expert') await p.getByTestId('mc-toggle').click({ timeout: 60000 })
      const toggle = { loop: 'loop-toggle', margin: 'margin-loop-toggle', hub: 'eh-reference-design-toggle' }[view]
      if (toggle && await p.getByTestId(toggle).waitFor({ timeout: 60000 }).then(() => true, () => false)) await p.getByTestId(toggle).click()
      if (isForm && view !== 'guided-form') { await p.getByTestId('panel-lens').selectOption('adequacy'); await p.getByTestId('panel-depth').getByRole('button').last().click() }
      const at = isForm ? p.getByTestId('asset-enum-relief_control') : view === 'front' ? p.getByTestId('front-view-batteries') : view === 'compare' ? p.getByTestId('compare-study-batteries').last()
        : kase === 'old' ? p.getByText('Expected shortfall').first() : view === 'reserve' || view === 'fmea' ? p.getByTestId('battery-line') : p.getByTestId('battery-note')
      await at.waitFor({ timeout: 25000 })
      if (view === 'compare') for (const d of await p.getByTestId('compare-study-batteries').locator('summary').all()) await d.click()
      if (links) await p.getByText(links === 'none' ? /has no links/ : /could not be read/).waitFor({ timeout: 25000 })
      await p.waitForTimeout(400)
      if (view === 'guided-form') { await at.scrollIntoViewIfNeeded(); await p.waitForTimeout(300) }
      const z = await at.boundingBox()
      const from = { expert: 'mc-metrics', loop: null, margin: null, hub: null }[view]
      const top = from ? (await p.getByTestId(from).boundingBox()).y - 8 : isForm ? z.y - 24 : view === 'guided' || view === 'compare' ? 0 : Math.max(0, z.y - (view === 'front' ? 560 : 420))
      const height = isForm ? 330 : z.y + z.height - top + 40
      await p.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true, clip: { x: 0, y: top, width: isForm ? 324 : 784, height } })
      console.log(name, 'ok')
    } catch (e) { console.log(name, String(e).slice(0, 200), (await b.contexts().at(-1)?.pages()[0]?.innerText('body').catch(() => ''))?.slice(0, 500)); }
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }); fs.rmSync(compare, { force: true }) }
