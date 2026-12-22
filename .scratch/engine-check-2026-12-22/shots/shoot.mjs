// E8-01 to E8-04 shots: the design-intent comparison with an existing transformer (the loop's note, a failed check's
// reason, a grid code warning), the cost note, the refused transformer sizes, and the picked sheet that is out of date
// or cannot be checked. Component harness: a temporary page under pypsa-gui/frontend is served by vite and removed in
// `finally`; every API answer is a route mock with synthetic values, the sentences are the backend's own.
// Run: SHOTS_OUT=<scratch dir> node shoot.mjs, then scripts/coord/shots.sh on the output; commit the .small copies.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const OUT = process.env.SHOTS_OUT ?? path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const PORT = 5247
const html = path.join(FE, 'src/harnesse8.tmp.html')
const tsx = path.join(FE, 'src/harnesse8.tmp.tsx')
const SHEET = { chosen: true, error: null, state_reason: 'transformer_cost', intent: 'B', outcome: 'pass', sheet_ok: true, sheet_flag_count: 0,
  chosen_at: 1, job_id: 'j1', status_counts: { set: 3, ok: 2, flagged: 0, 'not checked': 1, 'needs EMT': 4 },
  files: [{ name: 'control_settings.csv', size: 2048 }, { name: 'control_settings.json', size: 4096 }] }
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnesse8.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import IntentComparisonSection from './pages/IntentComparisonSection'
import { ControlSettingsBlock } from './pages/ControlSettingsSheet'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: (q.get('mode') ?? 'guided') === 'expert' ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 900, padding: 16 }} className="bg-bg text-text">{q.get('sheet')
      ? <ControlSettingsBlock name="Demo" sheet={{ ...${JSON.stringify(SHEET)}, state: q.get('sheet') } as never} />
      : <IntentComparisonSection name="Demo" gridCode="eu_rfg_dcc_ce" />}</div>
  </QueryClientProvider>)
`)

const sourced = (value, kind = 'assumed') => ({ value, source: 'generic engineering', kind })
const defaults = {
  link: { value: 'poc', source: 'project', kind: 'project' }, ramp_mw_per_min: sourced(4), pst_limit: sourced(0.8),
  envelope: sourced({ phases: [{}], max: { swing_mw: 20, oscillation_amplitude_mw: 5, oscillation_period_s: 2 } }, 'load_envelope'),
  pq: { x_pu: sourced(0.12), pf: sourced(0.95), pf_req: sourced(0.95), s_n_mva: sourced(40), p_cap_mw: sourced(40), statcom_capital_cost: sourced(11000) },
  grid_code: { value: 'eu_rfg_dcc_ce', title: 'EU RfG and DCC', source: 'saved' },
}
const row = intent => ({
  intent, status: 'converged', outcome: 'pass', verdict: '', cost_eur: 1.2e6, assets: { 'store:bess': { value: 30, unit: 'MWh' } },
  transformer_mva: 50, statcom_mvar: 8, checks: [{ name: 'escr', state: 'ok', value: null, limit: null, note: '' }],
  basis_note: 'same LP; UC/MIP options not reproduced', warnings: [], backup_autonomy_h: null, backup_energy_mwh: null,
})
const job = (status, progress, rows) => ({ job_id: 'j1', status, progress, rows, error: null })
const existing = 'The transformer “poc” is an existing one (110 MVA, assumed rating), so it was not resized. The transformer sizes you entered were not used.'
const costNote = 'Not the cost of the final sizes: the last round was solved before “poc” was set to 125 MVA.'
const refusal = "None of the transformer sizes (40, 63 MVA) fits the capacity limits of the link “poc” (80 to 125 MW). Enter a size within the limits, or change the link's limits."
const above = 'The cost counts only the capacity of “poc” above the 40 MW already there. Replacing the old transformer completely costs more.'
const set = 'You set the size of the transformer “poc” to 110 MW, so it was not resized. That size is in the cost. Its rating is 125 MVA. The transformer sizes you entered were not used.'
const check = (name, state, note = '') => ({ name, state, value: null, limit: null, note })
const old = { transformer_mva: 110, loop_warnings: [], loop_notes: [existing] }
const lost = "The cost fell from 80,590,177 to 68,090,177 EUR a year in round 3, which should not happen: a limit may have been lost. Don't rely on this row."
const TABLES = {
  existing: [
    { ...row('B'), ...old, grid_code_warnings: [], checks: [check('transformer', 'ok', 'existing transformer, not resized (assumed rating)'), check('escr', 'ok')] },
    { ...row('C'), ...old, grid_code_warnings: [], status: 'not_converged', outcome: 'not_converged', verdict: 'not converged after 6 rounds; failing: transformer',
      checks: [check('transformer', 'fail', "The flow needs 124 MVA, more than the existing transformer's assumed rating of 110 MVA. If its real rating is higher, enter it under “Transformer rating (MVA)”."), check('escr', 'ok')] },
    { ...row('D'), ...old, grid_code_warnings: ['This grid code has no ride-through curve.'], checks: [check('transformer', 'ok'), check('escr', 'ok')] },
  ],
  cost: [
    { ...row('B'), transformer_mva: 125, grid_code_warnings: [], loop_warnings: [], cost_note: costNote },
    { ...row('C'), transformer_mva: 125, grid_code_warnings: [], loop_warnings: [], cost_note: costNote, status: 'aborted', outcome: 'aborted',
      verdict: 'aborted before the full-year solve' },
  ],
  size: [
    { ...row('B'), cost_eur: 76590177, transformer_mva: 125, grid_code_warnings: [], loop_warnings: [], loop_notes: [above] },
    { ...row('C'), cost_eur: 79090177, transformer_mva: 125, grid_code_warnings: [], loop_warnings: [], loop_notes: [set] },
  ],
  warning: [
    { ...row('B'), cost_eur: 68090177, transformer_mva: 125, grid_code_warnings: [], loop_warnings: [lost] },
    { ...row('C'), cost_eur: 80590177, transformer_mva: 125, grid_code_warnings: [], loop_warnings: [] },
  ],
}
for (const t of Object.values(TABLES)) for (const r of t) r.warnings = [...r.grid_code_warnings, ...r.loop_warnings, ...(r.loop_notes ?? [])]
const jobs = Object.fromEntries(Object.entries(TABLES).map(([k, t]) => [k, job('done', Object.fromEntries(t.map(r => [r.intent, 'done'])), t)]))

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnesse8.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  const open = async (query, table) => {
    const p = await (await b.newContext({ viewport: { width: 940, height: 1400 }, deviceScaleFactor: 2 })).newPage()
    await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = new URL(r.request().url()).pathname
      if (u.endsWith('/intent-comparison/defaults')) return r.fulfill({ json: defaults })
      if (u.endsWith('/intent-comparison')) return r.request().method() === 'POST'
        ? r.fulfill({ status: 422, json: { detail: refusal } }) : r.fulfill({ json: table ? jobs[table] : null })
      if (u.endsWith('/bess-requirement')) return r.fulfill({ json: null })
      return r.fulfill({ json: u.endsWith('/links') ? [{ name: 'poc', eh_role: 'grid_import' }] : [] })
    })
    p.setDefaultTimeout(90000)
    await p.goto(`http://127.0.0.1:${PORT}/src/harnesse8.tmp.html?${query}`)
    return p
  }
  for (const [name, table, mode, theme] of [['existing-expert-light', 'existing', 'expert', 'light'], ['existing-expert-dark', 'existing', 'expert', 'dark'],
    ['existing-guided-light', 'existing', 'guided', 'light'], ['cost-note-expert-light', 'cost', 'expert', 'light'],
    ['cost-note-expert-dark', 'cost', 'expert', 'dark'], ['loop-warning-expert-light', 'warning', 'expert', 'light'],
    ['size-notes-expert-light', 'size', 'expert', 'light']]) {
    const p = await open(`mode=${mode}&theme=${theme}`, table)
    await p.getByTestId('intent-row-B').waitFor()
    await p.getByTestId('intent-table').screenshot({ path: path.join(OUT, `${name}.png`) })
  }
  const p = await open('mode=expert&theme=light', null)
  await p.getByLabel(/^B\. /).check(); await p.getByLabel(/^C\. /).check()
  for (const [k, v] of [['critical', '30'], ['sk', '2000'], ['library', '40, 63']]) await p.getByTestId(`intent-in-${k}`).fill(v)
  await p.getByTestId('intent-run').click()
  await p.getByTestId('intent-error-field').waitFor()
  await p.getByTestId('intent-error').screenshot({ path: path.join(OUT, 'refused-sizes-expert-light.png') })
  await p.getByTestId('intent-error-field').click()
  if (await p.evaluate(() => document.activeElement?.getAttribute('data-testid')) !== 'intent-in-library') throw new Error('the link did not focus the field')
  for (const [state, name] of [['stale', 'sheet-out-of-date'], ['unknown', 'sheet-cannot-tell']]) {
    const s = await open(`mode=expert&theme=light&sheet=${state}`)
    await s.getByTestId(`sheet-${state}`).waitFor()
    await s.locator('#frame').screenshot({ path: path.join(OUT, `${name}-expert-light.png`) })
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
