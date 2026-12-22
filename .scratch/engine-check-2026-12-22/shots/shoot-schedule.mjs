// E8-11 and E8-12 shots: the import-cap comparison (a cap of 0 MW, a refused one, a plain one, one above the solved
// size, one without effect), the week view with a fixed and a varying connection schedule, and the RAM stage that an app
// update made out of date. Component harness: a temporary page under pypsa-gui/frontend is served by vite and removed in
// `finally`; every API answer is a route mock. SHOTS_DATA is a JSON file {levers, fixed, varying} with the engine's own
// answers: `compare_lever_scenarios` on `tests.test_energization_extendable.network(30, p_nom_min=20, p_nom_max=62)` with
// caps 0, 10, 25, 50 and 80 MW, and `load_shape` of a 40 MW connection with a 30 MW and a 10 to 40 MW schedule.
// Run: SHOTS_DATA=<file> SHOTS_OUT=<scratch dir> node shoot-schedule.mjs, then scripts/coord/shots.sh; commit .small only.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')

const OUT = process.env.SHOTS_OUT
const DATA = JSON.parse(fs.readFileSync(process.env.SHOTS_DATA, 'utf8'))
const FE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const PORT = 5248
const html = path.join(FE, 'src/harnesssched.tmp.html')
const tsx = path.join(FE, 'src/harnesssched.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnesssched.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { EhReferenceDesignPanel } from './pages/results/EhReferenceDesignPanel'
import LoadShapeTab from './pages/results/LoadShapeTab'
import StudyChainStepper from './components/studyChain/StudyChainStepper'
import StudyChainWorkspace from './components/studyChain/StudyChainWorkspace'
const q = new URLSearchParams(location.search)
const mode = q.get('mode') === 'expert' ? 'expert' : 'guided'
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: mode, currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
const view = { levers: <EhReferenceDesignPanel />, week: <LoadShapeTab />,
  chain: mode === 'expert' ? <StudyChainWorkspace /> : <StudyChainStepper /> }[q.get('view') as 'levers' | 'week' | 'chain']
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}><div id="frame" style={{ width: 800, padding: 16 }} className="bg-bg text-text">{view}</div></QueryClientProvider>)
`)

const skipped = { status: 'skipped', note: null, payload: null }
const report = { archetype: 'weak_flexible', pack_hash: 'a', assumptions_hash: 'b', ens_cap_permyriad: 1000, achieved_ens_permyriad: 0,
  cost_at_target_eur: 72456000, excludes_shed_cost: true,
  completeness: { target: 'ok', certification: 'skipped', cost: 'ok', frontier: 'skipped', sizing: 'ok', redundancy: 'skipped', levers: 'ok',
    dtc: 'skipped', fmea_top: 'skipped', tea: 'ok', gates: 'skipped', multi_energy: 'skipped' },
  sections: { frontier: skipped }, tea: { lcoe_eur_per_mwh: 83, lcoh_eur_per_kg: null, notes: null } }
const stage = (s, label, status = 'not_run', stale_because = []) => ({ stage: s, label, status, stale_because, problem: null,
  record: status === 'not_run' ? null : { ran_at: '2026-12-10T09:30:00Z' } })
const chain = { started: true, readable: true, stages: [stage('inputs', 'Inputs and assumptions', 'done'), stage('load', 'Load and load-side BESS', 'done'),
  stage('time_base', 'Time base', 'done'), stage('ram', 'Reliability (RAM)', 'out_of_date', ['connection_schedule']),
  stage('planning', 'Capacity planning'), stage('dispatch', 'Resilient dispatch'), stage('dynamics', 'Dynamics'), stage('report', 'Report')] }

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnesssched.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  const open = async (query, week) => {
    const p = await (await b.newContext({ viewport: { width: 840, height: 1600 }, deviceScaleFactor: 2 })).newPage()
    p.setDefaultTimeout(20000)
    p.on('pageerror', e => console.log('pageerror', e.message))
    await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = new URL(r.request().url()).pathname
      if (u.endsWith('/results/eh_study')) return r.fulfill({ json: { status: 'done', study: 'eh_study', archetype: 'weak_flexible', report } })
      if (u.endsWith('/results/eh_levers')) return r.fulfill({ json: { kind: 'import_cap', ...DATA.levers } })
      if (u.endsWith('/results/displayed/loadshape')) return r.fulfill({ json: { status: 'ok', data: DATA[week],
        binding: { version: 1, project_id: 'p', scope: 'current', view: 'loadshape', data_sha256: 'a'.repeat(64) } } })
      if (u.endsWith('/study-chain')) return r.fulfill({ json: chain })
      if (/results\/eh_|assumptions$/.test(u)) return u.endsWith('assumptions') ? r.fulfill({ json: [] }) : r.fulfill({ status: 204 })
      return r.fulfill({ status: 404, json: { detail: 'not mocked' } })
    })
    await p.goto(`http://127.0.0.1:${PORT}/src/harnesssched.tmp.html?${query}`)
    return p
  }
  const shot = (loc, name) => loc.screenshot({ path: path.join(OUT, `${name}.png`) })
  for (const theme of ['light', 'dark']) {
    const p = await open(`view=levers&theme=${theme}`)
    await p.getByTestId('eh-reference-design-toggle').click()
    await p.getByTestId('eh-lever-note-4').waitFor()
    await shot(p.getByTestId('eh-levers'), `import-cap-${theme}`)
  }
  for (const w of ['fixed', 'varying']) {
    const p = await open('view=week&theme=light', w)
    await p.getByTestId('ls-flags').waitFor()
    await p.waitForTimeout(500)
    await shot(p.getByTestId('ls-week'), `week-limit-${w}-light`)
  }
  for (const mode of ['guided', 'expert']) {
    const p = await open(`view=chain&theme=light&mode=${mode}`)
    await p.getByTestId('stage-ram-why').waitFor()
    await shot(p.getByTestId('stage-ram'), `ram-out-of-date-${mode}-light`)
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
