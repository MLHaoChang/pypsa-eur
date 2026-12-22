// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E7-02 shots: a temporary page under the frontend (removed in `finally`), fed the app's own answers for solved templates.
// Run: node shoot.mjs <payloads.json> <out dir>, then scripts/coord/shots.sh on the PNGs; commit only the .small.png copies.
import fs from 'node:fs'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright')
const HERE = path.dirname(fileURLToPath(import.meta.url)), [, , DATA, OUT] = process.argv
const FE = path.resolve(HERE, '../../../../pypsa-gui/frontend'), PORT = 5237
const html = path.join(FE, 'src/harnessE7.tmp.html'), tsx = path.join(FE, 'src/harnessE7.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/harnessE7.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { useUIStore } from './store/uiStore'
import { resultsApi } from './api/simulation'
import { CoptChips } from './pages/results/adequacy'
import { EngineComparison } from './pages/results/McPanel'
import FmeaTab from './pages/results/FmeaTab'
import { ResultsFilterProvider } from './pages/results/filterContext'
import * as displayed from './api/displayedResults'
import { displayedFromRoutes } from './test/displayedFromRoutes'
const data = ${fs.readFileSync(DATA, 'utf8')}
const q = new URLSearchParams(location.search), view = q.get('view')!, { copt, fmea } = data[view]
document.documentElement.dataset.theme = q.get('theme')!
useUIStore.setState({ uiMode: q.get('mode'), currentProject: 'Demo' } as never)
for (const k of Object.keys(resultsApi)) if (k.startsWith('get')) (resultsApi as never)[k] = async () => null
Object.assign(displayed.displayedResultsApi, displayedFromRoutes(displayed).displayedResultsApi)
Object.assign(resultsApi, { getFmeaModes: async () => fmea, getCopt: async () => copt, getFmeca: () => new Promise(() => {}) })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div id="frame" style={{ width: 760 }} className="bg-bg text-text flex flex-col gap-3 p-3">
      <CoptChips copt={copt} proxyEnsMwh={null} />
      {view === 'years' && <EngineComparison adequacy={null} copt={copt} mc={null} />}
      {q.get('fmea') && <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: null }}><FmeaTab /></ResultsFilterProvider>}
    </div>
  </QueryClientProvider>)
`)
let vite
try {
  vite = spawn(path.join(FE, 'node_modules/.bin/vite'), ['--port', String(PORT), '--host', '127.0.0.1', '--strictPort'], { cwd: FE, stdio: 'ignore' })
  const b = await chromium.launch(), url = `http://127.0.0.1:${PORT}/src/harnessE7.tmp.html`
  for (let i = 0; i < 60; i++) { try { if ((await fetch(url)).ok) break } catch {} await new Promise(r => setTimeout(r, 1000)) }
  const shoot = async (name, view, theme, mode, fmea) => {
    const p = await (await b.newContext({ viewport: { width: 800, height: 900 }, deviceScaleFactor: 2 })).newPage()
    p.on('pageerror', e => console.log(name, 'pageerror', String(e).slice(0, 300)))
    await p.route(/:\d+\/api\//, r => r.fulfill({ status: 404, json: { detail: 'mock' } }))
    await p.goto(`${url}?view=${view}&theme=${theme}&mode=${mode}${fmea ? '&fmea=1' : ''}`)
    try { await p.waitForSelector(fmea ? '[data-testid=fmea-table]' : '[data-testid=copt-scope]', { timeout: 90000 }) }
    catch (e) { console.log(name, String(e).slice(0, 200), (await p.locator('body').innerText()).slice(0, 600)) }
    await p.waitForTimeout(700)
    await p.locator('#frame').screenshot({ path: path.join(OUT, `${name}.png`) })
    await p.context().close()
  }
  await Promise.all([
    shoot('link-counted-guided', 'counted', 'light', 'guided', false),
    shoot('link-open-expert', 'open', 'light', 'expert', false),
    shoot('link-not-marked-dark', 'unmarked', 'dark', 'expert', false),
    shoot('several-years-with-failure-modes', 'years', 'light', 'expert', true),
    shoot('most-sentences-guided', 'longest', 'light', 'guided', false),
    shoot('most-sentences-with-failure-modes', 'longest', 'light', 'expert', true),
  ])
  await b.close()
} finally { vite?.kill(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
