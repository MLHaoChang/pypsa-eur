// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** DC 36 shots: the study chain stepper (Next marker, assumed chips, input openers) in Guided and Expert, light and
 * dark, at four points of the chain: start, midway, needs attention (out of date and failed), all done.
 * Component harness: the queries are seeded, no API.
 * node scripts/dc36-study-chain-stepper-shots.mjs [out-dir]   (default: .scratch/dc-template-study-chain/shots)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const { chromium } = createRequire(import.meta.url)('playwright')
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const entry = `.dc36-stepper-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-study-chain', 'shots'))
const STATES = ['start', 'midway', 'attention', 'done']
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import StudyChainStepper from './components/studyChain/StudyChainStepper'
import {studyStagesKey, studyAssumptionsKey} from './api/studyChain'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const state = q.get('state')
const ORDER = [['inputs','Inputs and assumptions'],['load','Load and load-side BESS'],['time_base','Time base'],['ram','Reliability (RAM)'],['planning','Capacity planning'],['dispatch','Resilient dispatch'],['dynamics','Dynamics'],['report','Report']]
const status = { start: {}, midway: { inputs: 'done', load: 'done' },
  attention: { inputs: 'done', load: 'done', time_base: 'done', ram: 'out_of_date', dispatch: 'failed' },
  done: Object.fromEntries(ORDER.map(([s]) => [s, 'done'])) }[state]
const because = { ram: ['ledger:x', 'upstream:load:changed'] }
const stages = ORDER.map(([stage, label]) => ({ stage, label, status: status[stage] ?? 'not_run', stale_because: because[stage] ?? [], problem: null,
  attempt: stage === 'dispatch' && status[stage] === 'failed' ? { status: 'failed', reason: 'solver error' } : null,
  record: status[stage] === 'done' ? { ran_at: '2026-12-10T09:00:00Z' } : null }))
const row = (key, stage, provenance) => ({ key, stage, label: key, shown: '', provenance, moves_result: null, source: null, moves_source: 'unknown' })
const assumptions = state === 'done' ? [] : [row('a', 'inputs', 'assumed'), row('b', 'inputs', 'assumed'), row('c', 'load', 'assumed'), row('check:pq', 'load', 'assumed')]
useUIStore.setState({ currentProject: 'Site A', uiMode: q.get('mode') === 'expert' ? 'expert' : 'guided' })
const qc = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
qc.setQueryData(studyStagesKey('Site A'), { started: true, readable: true, stages })
qc.setQueryData(studyAssumptionsKey('Site A'), assumptions)
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div className="bg-panel text-text" style={{padding:16,maxWidth:560}} data-testid="harness"><StudyChainStepper/></div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const state of STATES) for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: 600, height: 800 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&state=${state}&mode=${mode}`)
    await page.getByTestId('study-chain-stepper').waitFor()
    const f = path.join(out, `dc36-stepper-${state}-${mode}-${theme}.png`)
    await page.getByTestId('harness').screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
