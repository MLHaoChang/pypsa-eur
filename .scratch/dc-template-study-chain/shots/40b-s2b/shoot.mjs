// DC chain 40b S2b shots: Expert's override row (edit, refusal), the boundary edit, per-row source.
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
const PORT = 5245
const html = path.join(FE, 'src/harness40b2.tmp.html')
const tsx = path.join(FE, 'src/harness40b2.tmp.tsx')

fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness40b2.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { useHubDesignStore, HUB_DESIGN_INITIAL } from './pages/hubDesign/hubDesignStore'
import { GoalCard } from './pages/hubDesign/cards/GoalCard'
import { ReliabilityAssumptions } from './pages/SolverSettings'
import { StudyBasisTable } from './components/studyBasis/StudyBasis'
const q = new URLSearchParams(location.search)
const mode = (q.get('mode') ?? 'guided') as 'guided' | 'expert'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ readOnly: q.get('viewer') === '1', uiMode: mode, currentProject: 'Demo', activeSlidePanel: 'hubDesign', activeSection: 'scenarios' })
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'goal' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
function ExpertGoal() {
  const [draft, setDraft] = useState({ voll: 5000, ens_cap_permyriad: null, ens_zone_cap_multiple: null, reserve_margin: null,
    target_lole_h: 3, mc_draws: null, site_archetype: null, co2_limit_t_per_yr: null, min_cfe_share: null } as never)
  return <ReliabilityAssumptions draft={draft} studyBasis={<StudyBasisTable />} patch={p => setDraft(d => ({ ...(d as object), ...p }) as never)} />
}
function Root() {
  return (
    <div id="frame" style={{ width: mode === 'guided' ? 460 : 900 }} className="bg-bg text-text p-3 flex flex-col gap-2">
      {mode === 'guided' ? <GoalCard /> : <ExpertGoal />}
    </div>)
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={qc}><Root /></QueryClientProvider>)
`)

const GOAL = { target_lole_h: { value: 3, source: 'stored' }, ens_cap_permyriad: { value: null, source: 'default' },
  mc_draws: { value: 500, source: 'default' }, site_archetype: { value: 'weak_flexible', source: 'template' } }
const scope = () => ({
  scope: { version: 1, groups: ['capacity', 'reliability'], source: 'project', preset_id: 'eh_datacenter',
    options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: ['goal_study'], commercial: [], handoff: [] } },
  cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'], sections: ['assets', 'scenarios'],
    chip: 'Reliability', options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
  preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub', preset: { version: 1, groups: [], options: {} },
})
const TEMPLATE = { id: 'eh_datacenter', name: 'Data Center Energy Hub', recommended_archetype: 'weak_flexible', ledger: [] }
// The data-centre template default (`basis.default_basis`), generic values only.
const uc = (value, unit, pass_rule, note, extra = {}) => ({ value, unit, pass_rule, source: 'user_choice', note, ...extra })
const BASIS = {
  schema_version: 1,
  boundary: { poc: { bus: 'grid', link: 'grid_import' }, assets_in: ['every component in the project network'],
    assets_out: ['the public network beyond the point of connection'], grid_role: 'both' },
  criteria: {
    availability: uc(3, 'h/yr', '<=', "assumed: the weak_flexible pack's own LOLE target", { metric: 'LOLE' }),
    poc_ramp: uc(4, 'MW/min', '<=', 'assumed: 10% of the connection per minute; RfG/DCC set no ramp limit for a load connection'),
    thd: uc(3, '%', '<=', 'generic placeholder until a real code is supplied: IEC TR 61000-3-6 indicative planning level'),
    pst: uc(0.8, 'Pst', '<=', 'generic placeholder until a real code is supplied: IEC TR 61000-3-7 indicative planning level'),
    unbalance: uc(2, '%', '<=', 'generic engineering placeholder: EN 50160 negative-sequence unbalance up to 2 %'),
    frequency_band: { value: [49, 51], unit: 'Hz', pass_rule: 'within', source: 'code',
      cite: 'EU RfG (2016/631) and DCC (2016/1388), Continental Europe: DCC Art. 12(1) and Annex I, Table 1' },
    voltage_band: uc([0.9, 1.1], 'pu', 'within', 'generic placeholder until a real code is supplied: +/-10 % at every voltage'),
    co2: uc(null, 't/yr', 'reported', 'no CO₂ limit set in Goal: emissions are reported, not judged'),
    cfe: uc(null, '%', 'reported', 'no carbon-free energy target set in Goal: the share is reported, not judged'),
    cost_basis: uc(2025, 'EUR money year', 'reported', "the project's cost basis: EUR of 2025 (finance settings)"),
  },
}
const STORED = { basis: { ...BASIS, criteria: { ...BASIS.criteria, thd: uc(2.5, '%', '<=', 'the connection offer, clause on harmonics') } }, default: false, problem: null, overridden: ['thd'] }
STORED.basis.criteria.frequency_band = uc([49.5, 50.5], 'Hz', 'within', 'the site study, a narrower band')
STORED.overridden = ['frequency_band', 'thd']
STORED.defaults = { frequency_band: BASIS.criteria.frequency_band, thd: BASIS.criteria.thd }
STORED.basis.boundary = { ...BASIS.boundary, note: 'checked against the single-line diagram' }
const REVERTED = { basis: BASIS, default: false, problem: null, overridden: [], defaults: {} }
const STATES = { stored: STORED, edit: STORED, refused: STORED, boundary: STORED, reverted: REVERTED, viewer: STORED, override: STORED }
const GUIDED = ['override']
const ONLY = process.env.ONLY?.split(',')

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness40b2.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  for (const mode of ['expert', 'guided']) for (const theme of ['light', 'dark']) for (const name of Object.keys(STATES)) {
    if ((mode === 'guided') !== GUIDED.includes(name)) continue
    if (name === 'nonchain' && mode === 'expert') continue
    if (ONLY && !ONLY.includes(name)) continue
    const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 })
    const p = await ctx.newPage()
    await p.route(`http://127.0.0.1:${PORT}/api/**`, r => {
      const u = r.request().url()
      if (/\/basis\/criteria\//.test(u)) return r.fulfill({ status: 422, json: { detail: { message: 'criterion thd: the value is outside 0 to 100' } } })
      if (/\/study-chain(\?|$)/.test(u)) return r.fulfill({ json: { basis: STATES[name], stages: [] } })
      if (/\/eh_template(\?|$)/.test(u)) return r.fulfill({ json: name === 'nonchain' ? { ...TEMPLATE, id: 'eh_hospital', name: 'Hospital Energy Hub' } : TEMPLATE })
      if (/\/simulation\/queue(\?|$)/.test(u)) return r.fulfill({ json: { jobs: [], paused: false } })
      if (u.includes('/flow/reliability_goal')) return r.fulfill({ json: GOAL })
      if (u.includes('/flow/scope')) return r.fulfill({ json: scope() })
      if (/\/flow(\?|$)/.test(u)) return r.fulfill({ json: { sections: [] } })
      if (u.includes('/simulation/solver_config')) return r.fulfill({ json: { voll: 5000, co2_limit_t_per_yr: null, min_cfe_share: null } })
      return r.fulfill({ status: 204, body: '' })
    })
    p.on('pageerror', e => console.log('pageerror', name, (e.stack ?? e.message).slice(0, 900)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness40b2.tmp.html?mode=${mode}&theme=${theme}&viewer=${name === 'viewer' ? 1 : 0}`)
    const sel = mode === 'guided' ? '[data-testid=study-basis-card]' : '[data-testid=study-basis-table]'
    if (name === 'nonchain') await p.waitForSelector('[data-testid=hub-goal-run-hint]')
    else await p.waitForSelector(`${sel} ${name === 'problem' ? '[data-testid$=-problem]' : 'li, tr'}`)
    if (name === 'edit') {
      await p.click('[data-testid=study-basis-row-frequency_band-change]')
      await p.fill('[data-testid=study-basis-edit-frequency_band-note]', 'the site study, a narrower band')
    }
    if (name === 'refused') {
      await p.click('[data-testid=study-basis-row-thd-change]')
      await p.fill('[data-testid=study-basis-edit-thd-value]', '-1')
      await p.fill('[data-testid=study-basis-edit-thd-note]', 'the connection offer, clause on harmonics')
      if (name === 'refused') { await p.click('[data-testid=study-basis-edit-thd-save]'); await p.waitForSelector('[data-testid=study-basis-edit-thd-error]') }
    }
    if (name === 'boundary') await p.click('[data-testid=study-basis-boundary-change]')
    await p.waitForTimeout(700)
    const file = path.join(OUT, `${name}-${mode}-${theme}.png`)
    const target = mode === 'guided' ? p.locator('#frame') : p.locator('#solver-voll')
    await target.screenshot({ path: file })
    await ctx.close()
  }
  await b.close()
} finally {
  vite?.kill()
  for (const f of [html, tsx]) fs.rmSync(f, { force: true })
}
