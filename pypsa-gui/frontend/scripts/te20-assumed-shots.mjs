// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** te 20 shots: one allowed-shortfall label in both modes, and defaults shown as "Assumed" (goal editor, goal
 * summary, Grid study pack settings). Component harness, stubbed API, light theme.
 * node scripts/te20-assumed-shots.mjs [out-dir]   (default: .scratch/template-e2e/shots)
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
const entry = `.te20-assumed-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'template-e2e', 'shots'))
// Nothing stored: every field is its default (the GET …/reliability_goal shape).
const dflt = v => ({ value: v, source: 'default' })
const GOAL = {
  target_lole_h: { value: 3, source: 'stored' }, ens_cap_permyriad: dflt(null),
  mc_draws: dflt(500), site_archetype: dflt('strong_grid'),
}
const GOAL_WEAK = { ...GOAL, site_archetype: { value: 'weak_flexible', source: 'stored' } }
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {ReliabilityGoalEditor} from './components/reliabilityGoal/ReliabilityGoalEditor'
import {ReliabilityGoalSummary} from './components/reliabilityGoal/ReliabilityGoalSummary'
import {EhReferenceDesignPanel} from './pages/results/EhReferenceDesignPanel'
import {resultsApi} from './api/simulation'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
const state = q.get('state') ?? ''
const mode = state.endsWith('guided') ? 'guided' : 'expert'
const GOAL = ${JSON.stringify(GOAL)}
const r = resultsApi as any
for (const k of ['getEhStudy', 'getEhReferenceDesign', 'getEhRedundancy', 'getEhLevers', 'getEhDtc', 'getEhDtcPlanning', 'getEhTemplate']) r[k] = async () => null
r.getEhReadiness = async (archetype: string, budget?: number) => ({
  archetype, import: { rule: 'eh_role', links: ['import'], applied: true }, critical_buses: ['hub'],
  dtc: { derivable: true, reason: null }, scr: { status: 'ok', note: null, min_scr: null }, storage_units: 1,
  class_b: { k: 2, closed_import_links: [], error: null }, mc_boundary: { ok: true, error: null },
  budget_solves: budget ?? 30, estimated_solves: 9, stages: [], warnings: [] })
useUIStore.setState({ currentProject: 'Site A', uiMode: mode } as any)
function Editor() {
  const [edits, setEdits] = useState({})
  return <ReliabilityGoalEditor mode={mode} goal={GOAL} edits={edits} onChange={setEdits} />
}
const body = state.startsWith('shortfall') ? <Editor />
  : state.startsWith('goal-summary') ? <ReliabilityGoalSummary testId="goal" items={['site', 'target', 'ens', 'draws']} />
  : <EhReferenceDesignPanel />
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <div className={(mode === 'guided' ? 'bg-bg' : 'bg-panel') + ' text-text text-[11px]'} style={{padding:16,maxWidth:560}} data-testid="harness">{body}</div>
  </QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const openPack = async p => {
    await p.getByTestId('eh-reference-design-toggle').click()
    await p.getByTestId('eh-pack-settings-toggle').click()
    await p.waitForFunction(() => document.querySelector('[data-testid="eh-pack-budget"]')?.placeholder === '30 solves')
  }
  const states = {
    'shortfall-guided': [async () => {}, 'harness'],
    'shortfall-expert': [async () => {}, 'harness'],
    'goal-summary-guided': [async p => p.getByTestId('goal-key').waitFor(), 'harness'],
    'goal-summary-expert': [async p => p.getByTestId('goal-key').waitFor(), 'harness'],
    'grid-study-blank': [openPack, 'eh-pack-settings'],
    'grid-study-set': [async p => {
      await openPack(p)
      await p.getByTestId('eh-pack-budget').fill('40')
      await p.getByTestId('eh-pack-import-mw').fill('80')
      await p.getByTestId('eh-pack-dtc-attribution').selectOption('per_load')
      await p.getByTestId('eh-pack-lever-redundancy').selectOption('on')
      await p.getByTestId('eh-pack-stages-default').uncheck()
    }, 'eh-pack-settings'],
  }
  const base = `http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`
  for (const [name, [act, target]] of Object.entries(states)) {
    const page = await browser.newPage({ viewport: { width: 600, height: 420 }, deviceScaleFactor: 2 })
    page.on('pageerror', e => { pageErrors.push(e.message) })
    const goal = name.startsWith('grid-study') ? GOAL_WEAK : GOAL
    await page.route(u => u.pathname.startsWith('/api/'), route => route.request().url().includes('/reliability_goal')
      ? route.fulfill({ json: goal }) : route.fulfill({ status: 404, json: { detail: 'not stubbed' } }))
    await page.goto(`${base}?state=${name}`)
    await page.getByTestId('harness').waitFor()
    await act(page)
    const f = path.join(out, `20-${name}.png`)
    await page.getByTestId(target).screenshot({ path: f }); console.log(f)
    await page.close()
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
