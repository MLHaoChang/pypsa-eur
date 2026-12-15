// DC COH 07b shots: component harness (a temporary page under the frontend, removed in `finally`), API routes mocked.
// Run: node shoot.mjs  → <name>-<mode>-<theme>.png here (full size stays in the scratchpad copy; commit .small only).
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../../../pypsa-gui/frontend')
const PORT = 5234
const html = path.join(FE, 'src/harness07b.tmp.html')
const tsx = path.join(FE, 'src/harness07b.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harness07b.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { GridConnectionCard } from './components/gridReadiness/GridConnectionCard'
import { ConnectionLimitRows } from './pages/hubDesign/cards/SiteCard'
import SummaryTab from './pages/results/SummaryTab'
import { ChaptersSection } from './pages/hubDesign/ChaptersSection'
import { GridReadinessScorecard, useGridReadiness } from './components/gridReadiness/GridReadinessScorecard'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
const mode = (q.get('mode') ?? 'guided') as 'guided' | 'expert'
useUIStore.setState({ uiMode: mode, currentProject: 'Demo' })
const Scorecard = () => { const { data } = useGridReadiness(); return data ? <GridReadinessScorecard data={data} mode={mode} /> : null }
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      {q.get('view') === 'card' ? <GridConnectionCard mode={mode} />
        : q.get('view') === 'site' ? <GridConnectionCard mode={mode} limits={<ConnectionLimitRows />} />
        : q.get('view') === 'summary' ? <SummaryTab onOpenTab={() => {}} onOpenGroup={() => {}} />
        : q.get('view') === 'chapters' ? <ChaptersSection reliability={{ hasResults: false, running: false, lole: null, target: null, verdict: null } as never} />
        : <Scorecard />}
    </div>
  </QueryClientProvider>)
`)
const tgt = (section) => ({ section, panel: null, component: null, entity: null, field: null })
const row = (id, requirement, verdict, over = {}) => ({ id, requirement, limit: null, unit: null, source: 'grid code', project_value: null,
  verdict, assumed: false, note: null, section: 'connection', target: tgt('connection'), ...over })
const count = (run, sagc) => ({
  before_run: { red_flags: 1, unknown: 1, assumed: 1, pass: 2, pass_after_mitigation: 0, total: 4 },
  after_run: run === 'ready' ? { state: 'ready', pass: 3, judged: 4, without_limit: 0, not_checked: 0 }
    : run === 'stale' ? { state: 'stale', pass: 3, judged: 4, without_limit: 0, not_checked: 0 }
    : { state: 'not_run', pass: null, judged: null, without_limit: null, not_checked: null },
  text: { guided: '1 thing to look at · 1 not yet known · ' + (run === 'ready' ? 'grid checks after the run: 3 of 4 pass' : 'grid checks fill in after the run'),
    expert: '1 red flag · 1 unknown · 1 assumed · ' + (run === 'ready' ? 'grid checks after the run: 3 of 4 pass' : 'grid checks fill in after the run'),
    headline: '2 of 4 grid-readiness checks pass · 1 red flag' },
})
const readiness = (run, sagc) => ({ schema: 1, profile: { id: sagc ? 'sagc_2026_05' : 'eu_rfg_dcc_ce', title: sagc ? 'SAGC (May 2026)' : 'EU RfG (DCC)', error: null },
  template_id: null, envelope: false, network: 'live', excluded: [], basis: 'x',
  summary: { pass: 2, warn: 0, fail: 1, unknown: 1, assumed: 1, red_flags: 1 },
  rows: [row('scr', 'Short-circuit ratio at the PoC', 'fail', { limit: 3, project_value: 2.1 }), row('ramp', 'Connection ramp limit', 'pass', { limit: 5, unit: 'MW/min', project_value: 4 }),
    row('fault', 'Voltage step', 'unknown', { note: 'Fault level not known' }), row('pf', 'Power factor range', 'pass', { limit: 0.9, project_value: 0.95 })],
  count: count(run, sagc) })
const comp = (applies) => ({ applies, basis: 'grid_code', grid_code: { id: 'x', title: 'x', source: 'set', missing: false }, kept: 0, note: 'Grid compliance follows the grid code.',
  statuses: [], phases: {}, has_campus_input: true, deliverables: [], docs: [] })
const campus = { results: { compliance: [
  { check: 'pcc_voltage', status_as_is: 'pass', status_with_measures: 'pass', value: 1.01, limit: 1.1, unit: 'pu', worst_period: 2030, worst_hour: 4 },
  { check: 'pcc_reactive', status_as_is: 'pass', status_with_measures: 'pass', value: 3, limit: 5, unit: 'Mvar', worst_period: 2030, worst_hour: 4 },
  { check: 'transformer_loading', status_as_is: 'fail', status_with_measures: 'pass', value: 90, limit: 100, unit: '%', worst_period: 2030, worst_hour: 4 },
  { check: 'switchgear', status_as_is: 'pass', status_with_measures: 'fail', value: 31, limit: 25, unit: 'kA', worst_period: 2030, worst_hour: 4 }], compliance_invested: null }, stale: false }
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness07b.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async ({ view, mode, theme, run, sagc, tab, name, noFault }) => {
    const ctx = await b.newContext({ viewport: { width: 900, height: 1000 }, deviceScaleFactor: 2 })
    const p = await ctx.newPage()
    await p.route(/:\d+\/api\//, r => r.fulfill({ json: [] }))
    await p.route('**/api/campus-electrical/Demo/grid-readiness*', r => r.fulfill({ json: readiness(run, sagc) }))
    await p.route('**/api/campus-electrical/Demo', r => r.fulfill({ json: campus }))
    await p.route('**/api/grid-compliance/Demo', r => r.fulfill({ json: comp(!!sagc) }))
    await p.route('**/api/network/undo/info', r => r.fulfill({ json: { depth: 0, unsaved: false, network_revision: 1 } }))
    await p.route('**/api/simulation/queue', r => r.fulfill({ json: { jobs: [], paused: false } }))
    await p.route('**/api/results/process_view', r => r.fulfill({ status: 404, json: { detail: 'none' } }))
    await p.route('**/api/projects/Demo/flow/scope', r => r.fulfill({ json: { scope: { version: 1, groups: ['capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff'], options: { capacity: [], grid: ['grid_code'], control: [], reliability: ['goal_study'], commercial: [], handoff: [] }, source: 'project', preset_id: 'x' }, cards: [], preset_id: 'x', preset_label: 'x', preset: { version: 1, groups: [], options: {} } } }))
    await p.route('**/api/projects/Demo/flow', r => r.fulfill({ json: { sections: [{ section: 'connection', label: 'Connection & grid', state: 'ok', required: true, items: [],
      connection_limit: { mw: 60, rating_mw: 60, refusal: null, links: ['Grid'] }, energization: [{ link: 'Grid', by_period: { '2030': 20, '2035': 60 } }] }] } }))
    await p.route('**/api/network/links', r => r.fulfill({ json: [{ name: 'Grid', bus: 'PoC', carrier: 'AC', p_nom: 60, p_nom_extendable: false, p_nom_min: 0, p_nom_max: null }] }))
    await p.route('**/api/network/buses', r => r.fulfill({ json: noFault ? [] : [{ name: 'PoC', eh_poc: true, eh_sk_mva: 850 }] }))
    p.on('pageerror', e => console.log('pageerror', String(e.stack ?? e).slice(0, 700))); p.on('console', m => m.type() === 'error' && console.log('console', m.text().slice(0, 160)))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness07b.tmp.html?view=${view}&mode=${mode}&theme=${theme}`)
    await p.waitForSelector(view === 'card' || view === 'site' ? '[data-testid=gc-card-verdict]' : view === 'summary' ? '[data-testid=summary-row-grid]' : view === 'chapters' ? '[data-testid=hub-chapter-grid_plan-kpi]' : '[data-testid=grid-readiness-scorecard]', { state: 'attached', timeout: 15000 }).catch(async e => { console.log((await p.locator('body').innerText()).slice(0, 500)); throw e })
    if (process.env.DBG) console.log((await p.locator('body').innerText()).slice(0, 400))
    if (tab) await p.click(`[data-testid=gr-tab-${tab}]`)
    await p.waitForTimeout(700)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}-${mode}-${theme}.png`) })
    await ctx.close()
  }
  for (const mode of ['guided', 'expert']) for (const theme of ['light']) {
    await shoot({ view: 'site', mode, theme, run: 'ready', name: 'inplace-card-limits' })
    if (mode === 'guided') await shoot({ view: 'chapters', mode, theme, run: 'ready', name: 'section10-grid-checks' })
    await shoot({ view: 'card', mode, theme, run: 'not_run', name: 'card-before-run' })
    await shoot({ view: 'card', mode, theme, run: 'ready', name: 'card-after-run' })
    await shoot({ view: 'card', mode, theme, run: 'not_run', noFault: true, name: 'card-missing-input' })
    await shoot({ view: 'scorecard', mode, theme, run: 'ready', name: 'scorecard-eu-rfg' })
    await shoot({ view: 'scorecard', mode, theme, run: 'stale', sagc: true, name: 'scorecard-sagc-checks' })
    await shoot({ view: 'scorecard', mode, theme, run: 'ready', sagc: true, tab: 'compliance', name: 'scorecard-sagc-trgc' })
  }
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
