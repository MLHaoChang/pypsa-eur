// DC chain 31 PR B shots: "Three futures" (Expert: the Scenarios tree node and
// its manager; Guided: the Improve line, the compact drawer, the view after Back).
// Component harness: a temporary page under pypsa-gui/frontend/src, served by
// vite with the API route-mocked, removed in `finally`.
// Run: node shoot.mjs, then scripts/coord/shots.sh *.png and keep the .small files.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../../../pypsa-gui/frontend')
const PORT = 5246
const html = path.join(FE, 'src/harness31.tmp.html')
const tsx = path.join(FE, 'src/harness31.tmp.tsx')

fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness31.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { useHubDesignStore, HUB_DESIGN_INITIAL } from './pages/hubDesign/hubDesignStore'
import ScenariosPanel from './pages/ScenariosPanel'
import { ImproveCard } from './pages/hubDesign/cards/ImproveCard'
import { FieldDrawer } from './components/FieldDrawer'
import ScenarioBundleManager from './pages/scenarioBundle/ScenarioBundleManager'
import { FlowReturnButton } from './layout/FlowReturnButton'
const q = new URLSearchParams(location.search)
const mode = (q.get('mode') ?? 'expert') as 'guided' | 'expert'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: mode, currentProject: 'Site', activeSlidePanel: mode === 'guided' ? 'hubDesign' : 'scenarios', activeSection: 'scenarios' })
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Site', ready: true, step: 'improve' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
function Root() {
  if (mode === 'expert') return <div id="frame" style={{ width: 1000, minHeight: 700 }} className="bg-bg text-text flex flex-col"><ScenariosPanel /></div>
  return (
    <div id="frame" style={{ width: 1280, height: 860 }} className="relative bg-bg text-text p-3">
      <div style={{ width: 520 }}><ImproveCard /></div>
      <FieldDrawer>{() => <div className="px-3 py-2"><ScenarioBundleManager project="Site" compact /></div>}</FieldDrawer>
      <FlowReturnButton />
    </div>)
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={qc}><Root /></QueryClientProvider>)
`)

const proj = (name, extra = {}) => ({ name, id: name, created_at: '2026-12-01T00:00:00', has_solver_config: true, bus_count: 6, snapshot_count: 8760, ...extra })
const FUT = [['Site-future-1', 'Mild'], ['Site-future-2', 'High load'], ['Site-future-3', 'Dear fuel']]
const PROJECTS = [proj('Site'), proj('Site-grid-upgrade', { parent_project: 'Site', scenario_type: 'scenario' }),
  ...FUT.map(([n]) => proj(n, { parent_project: 'Site', bundle_owned: true, owner_bundle_id: 'b1' }))]
const stages = (planning, skipped = true) => [
  { stage: 'load', label: 'Load and load-side BESS', status: skipped ? 'skipped' : 'not_run', freshness: 'fresh' },
  { stage: 'time_base', label: 'Time base', status: skipped ? 'skipped' : 'not_run', freshness: 'fresh' },
  { stage: 'ram', label: 'Reliability (RAM)', status: skipped ? 'skipped' : 'not_run', freshness: 'fresh' },
  { stage: 'planning', label: 'Capacity planning', ...planning },
]
const OV = [{ stress_member: 'best', load_growth: 1.0 }, { stress_member: 'average', load_growth: 1.5 }, { stress_member: 'worst', fuel_price: 2, availability_target: 0.995 }]
const fork = (i, planning, skipped, extra = {}) => ({ slot: i + 1, name: FUT[i][0], project_id: FUT[i][0], overrides: OV[i], exists: true, result: null, chain: { stages: stages(planning, skipped) }, ...extra })
const SKIP = ['Load and load-side BESS', 'Time base', 'Reliability (RAM)']
const row = (i, cost, rank, reason = null) => ({ option_id: `future-${i + 1}`, label: FUT[i][0], cost, reason, skipped_stages: cost != null ? SKIP : [], judged_on: null, rank })
const BASE = { override_bounds: { load_growth: [0.5, 3], fuel_price: [0.1, 10], availability_target: [0.9, 0.999999] }, stress_members: ['best', 'average', 'worst'] }
const NOREC = { status: 'not_run', freshness: 'fresh' }
const DONE = { status: 'done', freshness: 'fresh' }
const NONE_CMP = { variant: 'lowest_lifecycle_cost', rule: null, judged: 0, refused: { error_kind: 'too_few', message: 'no lifecycle cost: fewer than two futures have a current planning record, so none is ranked' }, rows: [0, 1, 2].map(i => row(i, null, null, 'no lifecycle cost: the fork has no current planning record')) }
const RUN = (status, extra = {}) => ({ run_id: 'r1', status, reason: null, steps: { 1: { status: 'done' }, 2: { status: 'done' }, 3: { status: 'done' } }, ...extra })
const VIEWS = {
  none: { bundle: null, forks: [], comparison: null, ...BASE },
  ready: { bundle: { bundle_id: 'b1', status: 'ready', run: null }, forks: [0, 1, 2].map(i => fork(i, NOREC, false)), comparison: NONE_CMP, ...BASE },
  running: { bundle: { bundle_id: 'b1', status: 'ready', run: RUN('running', { steps: { 1: { status: 'done' }, 2: { status: 'running' }, 3: { status: 'queued' } } }) },
    forks: [fork(0, DONE), fork(1, NOREC, false), fork(2, NOREC, false)], comparison: NONE_CMP, ...BASE },
  done: { bundle: { bundle_id: 'b1', status: 'ready', run: RUN('done') }, forks: [0, 1, 2].map(i => fork(i, DONE)),
    comparison: { variant: 'lowest_lifecycle_cost', rule: 'lowest first', judged: 3, rows: [row(0, 41_800_000, 1), row(2, 46_300_000, 2), row(1, 52_900_000, 3)] }, ...BASE },
  dwf: { bundle: { bundle_id: 'b1', status: 'ready', run: RUN('done_with_failures', { reason: 'futures 3 did not finish', steps: { 1: { status: 'done' }, 2: { status: 'done' }, 3: { status: 'failed', error_kind: 'fork_deleted' } },
    failed: [{ slot: 3, status: 'failed', error_kind: 'fork_deleted', reason: "the fork 'Site-future-3' was deleted" }] }) },
    forks: [fork(0, DONE), fork(1, DONE), fork(2, NOREC, false, { exists: false })],
    comparison: { variant: 'lowest_lifecycle_cost', rule: 'lowest first', judged: 2, rows: [row(0, 41_800_000, 1), row(1, 52_900_000, 2), row(2, null, null, 'no lifecycle cost: this future is failed in the current run')] }, ...BASE },
  interrupted: { bundle: { bundle_id: 'b1', status: 'ready', run: RUN('interrupted', { reason: 'the app restarted while the bundle ran', steps: { 1: { status: 'done' }, 2: { status: 'stopped' }, 3: { status: 'stopped' } } }) },
    forks: [fork(0, DONE), fork(1, NOREC, false), fork(2, NOREC, false)], comparison: NONE_CMP, ...BASE },
  problem: { bundle: { bundle_id: 'b1', status: 'ready', run: RUN('done') },
    forks: [fork(0, DONE), fork(1, { status: 'out_of_date', freshness: 'stale' }, true, { overrides_problem: 'the scenario overrides cannot be read: load_growth must be between 0.5 and 3, not 7' }), fork(2, DONE)],
    comparison: { variant: 'lowest_lifecycle_cost', rule: 'lowest first', judged: 2, rows: [row(0, 41_800_000, 1), row(2, 46_300_000, 2), row(1, null, null, 'no lifecycle cost: the planning stage is out of date')] }, ...BASE },
}
const SHOTS = [
  ['expert-none', 'expert', 'none'], ['expert-ready', 'expert', 'ready'], ['expert-running', 'expert', 'running'],
  ['expert-done', 'expert', 'done'], ['expert-dwf', 'expert', 'dwf'], ['expert-interrupted', 'expert', 'interrupted'],
  ['expert-problem', 'expert', 'problem'], ['expert-delete', 'expert', 'done'],
  ['guided-line', 'guided', 'done'], ['guided-compact', 'guided', 'done'], ['guided-back', 'guided', 'done'],
]
const DARK = new Set(['expert-dwf', 'guided-compact'])
const ONLY = process.env.ONLY?.split(',')
const TEMPLATE = { id: 'eh_datacenter', name: 'Data Center Energy Hub', recommended_archetype: 'strong_grid' }

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness31.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const [name, mode, state] of SHOTS) for (const theme of ['light', 'dark']) {
    if (theme === 'dark' && !DARK.has(name)) continue
    if (ONLY && !ONLY.includes(name)) continue
    const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    await p.route(`http://127.0.0.1:${PORT}/api/**`, r => {
      const u = r.request().url()
      if (u.includes('/scenario-bundle')) return r.fulfill({ json: VIEWS[state] })
      if (/\/projects\/?(\?|$)/.test(u)) return r.fulfill({ json: PROJECTS })
      if (u.includes('/eh_template')) return r.fulfill({ json: TEMPLATE })
      if (/\/simulation\/queue(\?|$)/.test(u)) return r.fulfill({ json: { jobs: [], paused: false } })
      if (u.includes('/flow/reliability_goal')) return r.fulfill({ json: { target_lole_h: { value: 3, source: 'stored' }, ens_cap_permyriad: { value: null, source: 'default' }, mc_draws: { value: 500, source: 'default' }, site_archetype: { value: 'strong_grid', source: 'template' } } })
      return r.fulfill({ status: 204, body: '' })
    })
    p.on('pageerror', e => console.log('pageerror', name, (e.stack ?? e.message).slice(0, 600)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness31.tmp.html?mode=${mode}&theme=${theme}`)
    let target = '#frame'
    if (mode === 'expert') {
      await p.locator('[data-testid=scenario-bundle-toggle]').click()
      await p.waitForSelector('[data-testid=scenario-bundle-pane] [data-testid=bundle-manager], [data-testid=bundle-empty]')
      if (name === 'expert-delete') { await p.locator('[data-testid=bundle-delete]').click(); await p.waitForTimeout(300); target = null }
    } else {
      await p.waitForSelector('[data-testid=hub-improve-open-futures]', { timeout: 15000 }).catch(async e => { console.log((await p.locator('body').innerText()).slice(0, 600)); throw e })
      if (name !== 'guided-line') {
        await p.locator('[data-testid=hub-improve-open-futures]').click()
        await p.waitForSelector('[data-testid=bundle-manager]')
      }
      if (name === 'guided-back') {
        console.log('back pill:', await p.locator('[data-testid=flow-return]').innerText())
        await p.locator('[data-testid=flow-return]').click()
        await p.waitForTimeout(300)
      }
    }
    await p.waitForTimeout(600)
    const file = path.join(OUT, `${name}-${theme}.png`)
    if (target) await p.locator(target).screenshot({ path: file })
    else await p.screenshot({ path: file })
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  for (const f of [html, tsx]) fs.rmSync(f, { force: true })
}
