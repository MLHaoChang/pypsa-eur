// DC 12c shots: the Grid-connected control section (each state; Guided in the hub's Control chapter,
// Expert in Results' Grid-forming tab; light and dark), the review card,
// the receipt, and the asset form's Controls block "Proposed:" line. Component harness (UX (av)): a
// temporary harness page under pypsa-gui/frontend/src is served by vite and removed in `finally`; the
// API routes are Playwright mocks with the section test's generic fixtures (no backend).
// Run: NODE_PATH=<global node_modules with playwright> node shoot.mjs [outdir]; then scripts/coord/shots.sh on the PNGs.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const HERE = path.dirname(fileURLToPath(import.meta.url))
const OUT = process.argv[2] ?? HERE
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend')
const PORT = 5236
const html = path.join(FE, 'src/harness12c.tmp.html')
const tsx = path.join(FE, 'src/harness12c.tmp.tsx')

const row = over => ({
  unit: 'BESS1', bus: 'B1', escr_worst: 2.43, band: 'weak', near_edge: false, mode: 'gfm_droop', q_mode: 'inherent_qv',
  q_droop_pct: 4, gfm_droop_pct_range: [2, 12], h_s_range: [0.5, 10], i_max_pu: 1.2, rules: ['R5', 'R8', 'R9', 'R10'],
  sources: ['NERC 2023 GFM BESS white paper', 'EU 2016/631 RfG Art. 21(3)(d) 2-7 % slope'],
  note: 'remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min; screening; confirm in EMT/RMS', ...over,
})
const READY = {
  state: 'ready', reason: '', label: 'screening; confirm in EMT/RMS',
  rows: [row({}), row({ unit: 'PV1', bus: 'B2', escr_worst: 4.2, band: 'moderate', mode: 'gfl_qu', q_mode: null, q_droop_pct: null,
    gfm_droop_pct_range: null, h_s_range: null, i_max_pu: null, rules: ['R2', 'R4', 'R10'],
    sources: ['NERC 2017 low-strength guideline'], note: 'PLL and current-loop tuning must be stable at this ESCR; vendor to confirm; screening; confirm in EMT/RMS' }),
    row({ unit: 'UPS1', bus: 'B3', escr_worst: 6.1, band: 'strong', mode: 'load', q_mode: null, q_droop_pct: null,
    gfm_droop_pct_range: null, h_s_range: null, i_max_pu: null, rules: ['R2', 'R10'], sources: [], note: 'load converter, not a grid-forming source; not screened; screening; confirm in EMT/RMS' })],
  poc: { bus: 'PCC', escr_eff_before: 2.1, escr_eff_after: 3.6, gfm_units: ['BESS1'], note: '' },
  escr_eff: { B1: 3.41, B2: 5.0 }, reachable: true,
  ledger: ['bands on the worst-case ESCR (minimum IEC 60909 case, worst N-1), edges (2, 3, 5)', 'GFM is proposed automatically for BESS only'],
  missing: [], k_gfm_assumed: [],
}
// The Grid-forming tab's stored settings: none recommended yet.
const GFM = { recommendation: null, recommended_at: null }
const STATES = {
  not_run: { ...READY, state: 'not_run', rows: [], poc: null },
  stale: { ...READY, state: 'stale', rows: [], poc: null },
  unknown: { ...READY, state: 'unknown', rows: [], poc: null },
  incomplete: { ...READY, state: 'incomplete', rows: [], poc: null, missing: ['MV2', 'MV3'] },
  ready: READY,
}
const CARD = {
  version: 1, kind: 'settings_edit', tool: 'campus_apply_control_strategy', complete: true, digest: 'd1',
  says: 'Set BESS1 control mode to grid-forming, droop',
  rows: [{ component_class: 'Settings', name: 'BESS1', field: 'control', label: 'Control mode', old: 'gfl_qu', new: 'gfm_droop', unit: '', role: 'typed' },
         { component_class: 'Settings', name: 'Control strategy', field: 'note_0', label: 'Note', old: null, new: null, unit: '', role: 'note',
           note: 'The island study made with the current controls is discarded.' }],
}
const RECEIPT = { version: 1, digest: 'd1', outcome: 'verified', says: CARD.says, results_stale: false,
  undo: { tool: 'undo_last', available: false }, rows: CARD.rows }
const ISLAND = {
  config: null, study: null, revision: 'r1', controls: ['gfl_pq', 'gfl_qu', 'gfm_droop', 'gfm_vsm'],
  control_fields: { gfl_pq: [], gfl_qu: [], gfm_droop: [], gfm_vsm: [] }, pf_choice: [], presets: {},
  unit_controls: { BESS1: { kind: 'bess', control: 'gfl_qu', preset_scope: null, values: { pf_rated: 0.95 }, sources: { pf_rated: 'datasheet' } } },
}

fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harness12c.tmp.tsx"></script></body></html>`)
// The island report Guided's Control chapter reads its findings from (generic figures).
const tbl = (id, columns, rows) => ({ id, group: 'study', title: id, model: 'hub LP', caveat: '', columns, rows, assumed_rows: [] })
const REPORT = { caveat: '', missing: [], tables: [
  tbl('costs', ['scenario', 'status', 'objective', 'cost of island capability'],
    [['baseline (no island rows)', 'ok', 1000000, 0], ['island', 'ok', 1150000, 150000]]),
  tbl('binding', ['scenario', 'row', 'hours binding', 'sum of duals'], [['island', 'reserve', 3, 12.5]]),
] }

fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import ControlsBlock from './layout/properties/ControlsBlock'
const q = new URLSearchParams(location.search)
const view = q.get('view') ?? 'chapter'
// The app's own theme switch (sets <html data-theme>).
useUIStore.getState().setTheme((q.get('theme') ?? 'light') as 'light' | 'dark')
useUIStore.setState({ uiMode: (q.get('mode') ?? 'guided') as 'guided' | 'expert', currentProject: 'Demo' })
// The chapter and the tab load after the app's routes, in the app's own import order: imported
// first, a module cycle through the hub's result cards reads a constant before it is set.
const loaded = view === 'controls' ? null : await import('./routes').then(() => Promise.all([
  import('./pages/hubDesign/ControlChapter'), import('./pages/results/ControlStudyTabs')]))
const View = view === 'controls' ? () => <ControlsBlock name="BESS1" />
  : view === 'tab' ? loaded![1].GridFormingTab : loaded![0].ControlChapter
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: view === 'controls' ? 420 : 1100 }} className="bg-bg text-text p-4">
      <View />
    </div>
  </QueryClientProvider>)
`)

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch({ channel: process.env.PW_CHANNEL || undefined })
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harness12c.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async ({ view, mode, theme, state, name, step }) => {
    const ctx = await b.newContext({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 })
    const p = await ctx.newPage()
    await p.route('**/api/campus-electrical/Demo/island/control-strategy', r => r.fulfill({ json: STATES[state] }))
    await p.route('**/api/campus-electrical/Demo/island/control-strategy/card', r => r.fulfill({ json: CARD }))
    await p.route('**/api/campus-electrical/Demo/island/control-strategy/apply', r => r.fulfill({ json:
      { changes: [{ unit: 'BESS1', pypsa_name: 'BESS1', field: 'control', from: 'gfl_qu', to: 'gfm_droop' }], hub_resolve_needed: true, ledger: [], receipt: RECEIPT } }))
    await p.route('**/api/campus-electrical/Demo/island', r => r.fulfill({ json: ISLAND }))
    await p.route('**/api/campus-electrical/Demo/island/report', r => r.fulfill({ json: REPORT }))
    await p.route('**/api/campus-electrical/Demo/island/gfm-settings', r => r.fulfill({ json: GFM }))
    await p.route('**/api/campus-electrical/Demo', r => r.fulfill({ json: { stale: false } }))
    p.on('pageerror', e => console.log('pageerror', e.message.slice(0, 300)))
    p.on('response', r => r.status() >= 400 && console.log('http', r.status(), r.url()))
    await p.goto(`http://127.0.0.1:${PORT}/src/harness12c.tmp.html?view=${view}&mode=${mode}&theme=${theme}`)
    await p.waitForSelector(view === 'controls' ? '[data-testid=controls-proposed]' : state === 'ready' ? '[data-testid=cs-proposal]' : '[data-testid=cs-state]')
    if (step === 'card' || step === 'receipt') { await p.click('[data-testid=cs-review]'); await p.waitForSelector('[data-testid=cs-card]') }
    if (step === 'receipt') { await p.click('[data-testid=cs-apply]'); await p.waitForSelector('[data-testid=cs-resolve]') }
    if (view !== 'controls' && mode === 'expert' && state === 'ready' && !step) await p.click('[data-testid=cs-expert] summary')
    await p.waitForTimeout(400)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}.png`) })
    await ctx.close()
  }
  // Guided from the hub's Control chapter, Expert from Results' Grid-forming tab; light and dark.
  for (const theme of ['light', 'dark']) {
    const t = theme === 'dark' ? '-dark' : ''
    for (const mode of ['guided', 'expert']) {
      const view = mode === 'guided' ? 'chapter' : 'tab'
      for (const state of Object.keys(STATES)) await shoot({ view, mode, theme, state, name: `section-${state}-${mode}${t}` })
      await shoot({ view, mode, theme, state: 'ready', name: `review-card-${mode}${t}`, step: 'card' })
      await shoot({ view, mode, theme, state: 'ready', name: `receipt-resolve-${mode}${t}`, step: 'receipt' })
      await shoot({ view: 'controls', mode, theme, state: 'ready', name: `controls-block-proposed-${mode}${t}` })
    }
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
