// DC chain 24 shots: the carbon-free energy target field (Guided Goal card, Expert editor) and its Issues hint.
// Component harness: a temporary page under pypsa-gui/frontend/src, served by vite, removed in `finally`.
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
const PORT = 5244
const html = path.join(FE, 'src/harness24cfe.tmp.html')
const tsx = path.join(FE, 'src/harness24cfe.tmp.tsx')

fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness24cfe.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { useHubDesignStore, HUB_DESIGN_INITIAL } from './pages/hubDesign/hubDesignStore'
import { GoalCard } from './pages/hubDesign/cards/GoalCard'
import { ReliabilityAssumptions } from './pages/SolverSettings'
import IssuesPanel from './pages/IssuesPanel'
import { useSimulationStore } from './store/simulationStore'
import { FullPageTab } from './App'
import { FlowReturnButton } from './layout/FlowReturnButton'
const q = new URLSearchParams(location.search)
const mode = (q.get('mode') ?? 'guided') as 'guided' | 'expert'
const view = q.get('view') ?? 'goal'
const appView = view === 'issues' || view === 'dest'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: mode, currentProject: 'Demo', activeSlidePanel: appView ? 'issues' : 'hubDesign', activeSection: appView ? 'readiness' : 'scenarios' })
if (appView) useSimulationStore.getState().setLastFailure({ category: 'infeasible', title: 'No feasible solution',
  hint: 'The model has no solution that meets every constraint.', detail: 'infeasible',
  constraint_hints: [{ constraint: 'Carbon-free energy target', setting: 'goal',
    text: '90 % hourly-matched carbon-free energy needs 2,160 MWh of the site\\'s 2,400 MWh met by carbon-free supply in the same hour. Carbon-free supply can match at most 80 MWh, so it is 2,080 MWh short.' }] } as never)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'goal' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
function ExpertGoal() {
  const [draft, setDraft] = useState({ voll: 5000, ens_cap_permyriad: null, ens_zone_cap_multiple: null, reserve_margin: null,
    target_lole_h: 3, mc_draws: null, site_archetype: null, co2_limit_t_per_yr: null, min_cfe_share: null } as never)
  return <ReliabilityAssumptions draft={draft} patch={p => setDraft(d => ({ ...(d as object), ...p }) as never)} />
}
function Root() {
  const panel = useUIStore(s => s.activeSlidePanel)
  if (appView) return (
    <div id="frame" style={{ width: 1280, height: 900 }} className="bg-bg text-text flex flex-col">
      <FullPageTab panel={panel ?? 'issues'} onClose={() => {}} /><FlowReturnButton />
    </div>)
  return (
    <div id="frame" style={{ width: mode === 'guided' ? 460 : 900 }} className="bg-bg text-text p-3 flex flex-col gap-2">
      {mode === 'guided' ? <GoalCard /> : <ExpertGoal />}
    </div>)
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={qc}><Root /></QueryClientProvider>)
`)

const GOAL = { target_lole_h: { value: 3, source: 'stored' }, ens_cap_permyriad: { value: null, source: 'default' },
  mc_draws: { value: 500, source: 'default' }, site_archetype: { value: 'strong_grid', source: 'template' } }
const scope = () => ({
  scope: { version: 1, groups: ['capacity', 'reliability'], source: 'project', preset_id: 'eh_datacenter',
    options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: ['goal_study'], commercial: [], handoff: [] } },
  cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'], sections: ['assets', 'scenarios'],
    chip: 'Reliability', options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
  preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub', preset: { version: 1, groups: [], options: {} },
})
const SHOTS = [['empty', null], ['set', '80'], ['error', '120'], ['issues', null], ['dest', null]]
const ONLY = process.env.ONLY?.split(',')

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness24cfe.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) for (const [name, typed] of SHOTS) {
    if ((name === 'issues' || name === 'dest') && theme === 'dark') continue
    if (ONLY && !ONLY.includes(name)) continue
    const view = name === 'issues' || name === 'dest' ? name : 'goal'
    const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    await p.route(`http://127.0.0.1:${PORT}/api/**`, r => {
      const u = r.request().url()
      if (/\/simulation\/queue(\?|$)/.test(u)) return r.fulfill({ json: { jobs: [], paused: false } })
      if (/\/sites(\?|$)/.test(u)) return r.fulfill({ json: { version: 1, sites: [] } })
      if (u.includes('/flow/reliability_goal')) return r.fulfill({ json: GOAL })
      if (u.includes('/flow/scope')) return r.fulfill({ json: scope() })
      if (/\/flow(\?|$)/.test(u)) return r.fulfill({ json: { sections: [] } })
      if (u.includes('/simulation/solver_config')) return r.fulfill({ json: { voll: 5000, co2_limit_t_per_yr: null, min_cfe_share: null } })
      if (u.includes('/results/co2_limit')) return r.fulfill({ status: 204, body: '' })
      if (/\/network\/(buses|lines|transformers|generators|loads|links|stores|storage_units|global_constraints)(\?|$)/.test(u)) return r.fulfill({ json: [] })
      if (u.includes('/network/carriers')) return r.fulfill({ json: [] })
      if (u.includes('/preflight')) return r.fulfill({ json: { ok: true, errors: 0, warnings: 0, issues: [] } })
      return r.fulfill({ status: 204, body: '' })
    })
    p.on('pageerror', e => console.log('pageerror', name, (e.stack ?? e.message).slice(0, 900)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness24cfe.tmp.html?mode=${mode}&theme=${theme}&view=${view}`)
    if (view === 'dest') {
      await p.locator('[data-testid=failure-constraint-hint-goal]').click()
      await p.waitForSelector('[data-testid=flow-return]')
      const cfe = mode === 'guided' ? '#hub-goal-cfe' : '#solver-goal-cfe'
      await p.waitForSelector(cfe)
      await p.waitForTimeout(1000)
      console.log(name, mode, 'pill:', await p.locator('[data-testid=flow-return]').innerText(), '| focused:', await p.evaluate(() => document.activeElement?.id))
    } else if (view === 'goal') {
      const cfe = mode === 'guided' ? '[data-testid=hub-goal-cfe]' : '[data-testid=solver-goal-cfe]'
      await p.waitForSelector(`${cfe}:not([disabled])`)
      if (typed != null) { await p.fill(cfe, typed); await p.locator(cfe).blur() }
    } else await p.waitForSelector('[data-testid=failure-constraint-hint-goal]')
    await p.waitForTimeout(700)
    const file = path.join(OUT, `${name}-${mode}-${theme}.png`)
    if (view === 'issues') {
      console.log('link text:', await p.locator('[data-testid=failure-constraint-hint-goal]').innerText())
      await p.locator('[data-testid=failure-constraint-hint-goal]').locator('xpath=ancestor::*[self::li or self::div][2]').screenshot({ path: file })
    } else await p.locator('#frame').screenshot({ path: file })
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  for (const f of [html, tsx]) fs.rmSync(f, { force: true })
}
