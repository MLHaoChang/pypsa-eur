// E8-01 to E8-04 shots: the design-intent comparison with the sizing loop's own notes on its rows, beside a row with
// a real grid-code warning. Guided and Expert, light and dark. Component harness: a temporary page under
// pypsa-gui/frontend is served by vite and removed in `finally`; every API answer is a route mock with synthetic
// values. Run: node shoot.mjs, then scripts/coord/shots.sh on the output.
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
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title>
<link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div>
<script type="module" src="/src/harnesse8.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import IntentComparisonSection from './pages/IntentComparisonSection'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: (q.get('mode') ?? 'guided') === 'expert' ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 900, padding: 16 }} className="bg-bg text-text"><IntentComparisonSection name="Demo" gridCode="eu_rfg_dcc_ce" /></div>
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
const existing = 'transformer poc is existing (110 MVA, assumed rating): it was not resized, and the transformer sizes entered were not used'
const library = 'library sizes not yet in the cost (the last round was solved before they were fixed): poc 125'
const rows = [
  { ...row('B'), transformer_mva: 110, warnings: [existing], loop_warnings: [existing] },
  { ...row('C'), transformer_mva: 125, warnings: [library], loop_warnings: [library] },
  { ...row('D'), transformer_mva: 110, warnings: ['no ride-through curve', existing], loop_warnings: [existing] },
]
const done = job('done', { B: 'done', C: 'done', D: 'done' }, rows)

let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch()
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harnesse8.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 200)) }
  for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const p = await (await b.newContext({ viewport: { width: 940, height: 1400 }, deviceScaleFactor: 2 })).newPage()
    await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
      const u = new URL(r.request().url()).pathname
      if (u.endsWith('/intent-comparison/defaults')) return r.fulfill({ json: defaults })
      if (u.endsWith('/intent-comparison')) return r.fulfill({ json: done })
      if (u.endsWith('/bess-requirement')) return r.fulfill({ json: null })
      return r.fulfill({ json: [] })
    })
    await p.goto(`http://127.0.0.1:${PORT}/src/harnesse8.tmp.html?mode=${mode}&theme=${theme}`)
    const table = p.locator('table').filter({ has: p.getByTestId('intent-row-B') })
    await table.waitFor()
    await table.screenshot({ path: path.join(OUT, `loop-notes-${mode}-${theme}.png`) })
  }
  await b.close()
} finally {
  vite?.kill()
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
