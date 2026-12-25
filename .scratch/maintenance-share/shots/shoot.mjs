// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-10 shots (Expert only, both panels are): the note before a run and the summary after it. A temporary page under
// the frontend, removed in `finally`; the API's answers are replaced in the page, the sentences are the backend's own.
// Run: node shoot.mjs <out dir>, then scripts/coord/shots.sh on the PNGs; commit only the .small.png copies.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), OUT = process.argv[2]
const FE = path.resolve(HERE, '../../../pypsa-gui/frontend'), PORT = 5261
const html = path.join(FE, 'src/harnessE410.tmp.html'), tsx = path.join(FE, 'src/harnessE410.tmp.tsx')
const REPEATED = 'The modelled hours are repeated over the year, and each window falls on its dates there. The modelled hours have no season, so a window has none either'
const NOTES = {
  runs: `${REPEATED}. The reliability simulation runs up to 4 times, once for each different copy the windows make. Capacity credit (ELCC) with these windows needs a full modelled year.`,
  many: "The study can't run with these windows: they make 41 different copies of the modelled hours, and at most 40 can be simulated. The modelled hours stand for the whole year, so each different copy is a simulation of its own. Let windows share dates, or model a full year.",
}
const SUMMARY = `2 of 2 maintenance windows modelled. ${REPEATED}`
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE410.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { resultsApi } from './api/simulation'
import { McPanel } from './pages/results/McPanel'
import MaintenanceSection from './pages/results/MaintenanceSection'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' } as never)
const NOTES = ${JSON.stringify(NOTES)} as Record<string, string>
const never = async () => null
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = never
Object.assign(resultsApi, {
  getElccCandidates: async () => ({ assets: [], max_assets: 0 }),
  getMaintenance: async () => ({ version: 1, saved: true, horizon_h: 8760, hours_of: 'a 365-day year', max_windows: 100, max_per_component: 12,
    unknown_components: [], candidates: ['genset_1', 'genset_2'].map(name => ({ name, why: null })), simulation_note: NOTES[q.get('note') ?? 'runs'], simulation_refused: q.get('note') === 'many',
    windows: [{ component: 'genset_1', start_h: 0, end_h: 876 - 12 }, { component: 'genset_2', start_h: 1200, end_h: 1368 }] }),
  getMc: async () => q.get('ran') ? ({ status: 'done', error: null, started_at: 1, finished_at: 2, result: { engine: 'mc', fidelity: 'sequential_mc', elcc: [], warning: '', draws: 500,
    maintenance: { summary: ${JSON.stringify(SUMMARY)} },
    goal: { target_lole_h: 3, target_source: 'stored', verdict: 'miss', confident: true },
    metrics: { lole_hours: 9.32, lole_ci: [9.11, 9.54], eue_mwh: 412.5, eue_ci: [388.1, 437], by_period: {}, n_samples: 500, converged: true,
      time_basis: 'hours_per_year', horizon_years: 1, resolution_floor_h: 0.006 } } }) : null,
})
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760, padding: 12 }} className="bg-bg text-text">{q.get('view') === 'editor' ? <MaintenanceSection /> : <McPanel />}</div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn('npx', ['vite', '--port', String(PORT), '--strictPort', '--host', '127.0.0.1'], { cwd: FE, stdio: 'ignore', detached: true })
  for (let i = 0; i < 120; i++) {
    try { if ((await fetch(`http://127.0.0.1:${PORT}/`)).ok) break } catch { /* not up yet */ }
    await new Promise(r => setTimeout(r, 500))
  }
  const b = await chromium.launch()
  for (const [name, query] of [['mc-before-run-light', 'view=mc'], ['mc-too-many-light', 'view=mc&note=many'], ['mc-too-many-dark', 'view=mc&note=many&theme=dark'], ['mc-after-run-light', 'view=mc&ran=1'],
    ['mc-after-run-dark', 'view=mc&ran=1&theme=dark'], ['editor-light', 'view=editor'], ['editor-dark', 'view=editor&theme=dark']]) {
    const p = await b.newPage({ viewport: { width: 800, height: 900 }, deviceScaleFactor: 2 })
    p.setDefaultTimeout(60000)
    p.on('pageerror', e => console.error(name, String(e)))
    await p.route(u => new URL(u).pathname.startsWith('/api/'), r => r.fulfill({ json: null }))
    await p.goto(`http://127.0.0.1:${PORT}/src/harnessE410.tmp.html?${query}`)
    if (query.includes('editor')) await p.getByRole('button', { name: /Maintenance windows/ }).click()
    else await p.getByTestId('mc-toggle').click()
    await p.getByTestId(query.includes('editor') ? 'mw-simulation-note' : 'mc-maintenance-note').waitFor()
    if (query.includes('ran')) await p.getByTestId('mc-maintenance-summary').waitFor()
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}.png`) })
    await p.close()
  }
  await b.close()
} finally {
  if (vite) try { process.kill(-vite.pid) } catch { /* gone */ }
  fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true })
}
