// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * Screenshot harness of the integrated design's goal page and of its run, as a component-level page (no app chrome, no backend): the
 * real component on the backend's own pages (`src/pages/hubDesign/__fixtures__/integratedGoal.json`),
 * and the assistant's approval card of a changed target (`integratedGoalCard.json`).
 * Writes goal-<theme>-<mode>-<state>.png under outDir; commit only the `.small` copies (scripts/coord/shots.sh). The
 * temporary page and entry are removed in `finally` (UX-RULES-1107).
 *
 * Usage: node scripts/integrated-goal-shots.mjs [outDir]      env: PORT (5199)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(here, '..')
const OUT = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'integrated-design', 'shots-goal'))
const PORT = process.env.PORT || '5199'
const HTML = path.join(root, 'src', 'integrated-goal-shots.tmp.html')
const TSX = path.join(root, 'src', 'integrated-goal-shots.tmp.tsx')

const entry = `
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import { IntegratedGoal } from './pages/hubDesign/IntegratedGoal'
import { IntegratedRun } from './pages/hubDesign/IntegratedRun'
import IntegratedDesignTab from './pages/results/IntegratedDesignTab'
import { useUIStore } from './store/uiStore'
import { EditCardTable } from './components/EditCard'
import card from './pages/hubDesign/__fixtures__/integratedGoalCard.json'
const q = new URLSearchParams(location.search)
useUIStore.setState({ currentProject: 'p', uiMode: q.get('mode') })
document.documentElement.dataset.theme = q.get('theme')
createRoot(document.getElementById('root')).render(
  <QueryClientProvider client={new QueryClient()}>
    <div data-testid="harness" style={{ padding: 16, background: 'var(--color-bg)', color: 'var(--color-text)', width: Number(q.get('w')) }}>
      {q.get('card') ? <EditCardTable card={card} guided={q.get('mode') === 'guided'} />
        : q.get('take') ? <IntegratedDesignTab /> : q.get('run') ? <IntegratedRun changeGoal={() => {}} seeResult={() => {}} /> : <IntegratedGoal />}
    </div>
  </QueryClientProvider>)
`
const page = `<!doctype html><html><head><meta charset="utf-8" /><link rel="stylesheet" href="/brand.css" /></head>
<body><div id="root"></div><script type="module" src="/src/integrated-goal-shots.tmp.tsx"></script></body></html>`
const url = `http://127.0.0.1:${PORT}/src/integrated-goal-shots.tmp.html`

// theme, mode, state, width, the part Guided stands on
const SHOTS = [
  ['light', 'guided', 'eh_datacenter', 560, 'Cost'], ['light', 'guided', 'eh_microgrid', 560, 'Reliability'],
  ['light', 'guided', 'eh_h2_hub_staged', 560, 'Reliability'], ['light', 'guided', 'eh_ipp_hybrid', 560, 'Reliability'],
  ['light', 'guided', 'left_out', 560, 'Sustainability'], ['light', 'guided', 'eh_datacenter', 560, 'Limits'],
  ['light', 'guided', 'eh_datacenter', 560, 'Assumed values'], ['light', 'guided', 'nothing_ticked', 560, 'Reliability'],
  ['light', 'guided', 'eh_microgrid', 340, 'Reliability'],
  ['light', 'expert', 'eh_concentrator_staged', 1080, ''], ['light', 'expert', 'too_much', 1080, ''],
  ['dark', 'expert', 'every_row', 1080, ''], ['dark', 'guided', 'nothing_more', 560, 'Reliability'], ['light', 'guided', 'typed', 560, 'Reliability'],
  ['light', 'guided', 'too_much', 560, 'Cost'], ['light', 'guided', 'card', 480, ''],
  ['light', 'guided', 'stricter', 560, 'Reliability'], ['light', 'guided', 'no_product', 560, 'Reliability'],
  ['light', 'guided', 'run_first', 640, ''], ['light', 'guided', 'run_waits', 640, ''], ['dark', 'guided', 'run_upgrades', 640, ''],
  ['light', 'expert', 'run_failed', 640, ''], ['light', 'guided', 'run_unsaved', 640, ''], ['light', 'guided', 'run_upgrades', 340, ''], ['light', 'expert', 'run_stop', 640, ''],
  ['light', 'guided', 'run_stopped', 640, ''], ['light', 'guided', 'run_finished', 640, ''], ['light', 'guided', 'run_all_once', 640, ''],
  ['light', 'guided', 'take_button', 900, ''], ['light', 'guided', 'take_list', 900, ''], ['dark', 'expert', 'take_staged', 900, ''], ['light', 'guided', 'take_staged', 360, ''],
  ['light', 'guided', 'take_open', 900, ''], ['light', 'guided', 'take_refused', 900, ''], ['light', 'guided', 'take_done', 900, ''],
]
const STEPS = ['baseline', 'upgrade', 'compliance']
/** A run in its step number `n`. */
const run = (state, n = -1, more = {}) => ({ state, sets_done: null, sets: null, job_id: 'x', reason: null, ended_in: null, ended_at: null, started_at: n < 0 ? null : new Date(Date.now() - 372_000).toISOString(), steps: STEPS.map((id, i) => ({ id, state: i < n ? 'done' : i === n ? 'running' : 'waiting' })), ...more })
const RUNS = {
  run_first: run('idle'), run_waits: run('queued'), run_upgrades: run('running', 1, { sets_done: 23, sets: 70 }), run_all_once: run('running', 1, { sets_done: 70, sets: 70 }), run_unsaved: run('idle'), run_stop: run('running', 2), run_finished: run('idle'),
  run_stopped: run('stopped', -1, { reason: 'The run was stopped. A new run starts from the beginning.', ended_in: 'upgrade', ended_at: '2026-12-24T08:50:00+00:00' }),
  run_failed: run('failed', -1, { reason: 'The run ended early, for example because the app was restarted. A new run starts from the beginning.', ended_in: 'upgrade', ended_at: '2026-12-24T08:50:00+00:00' }),
}
const UNSAVED = { detail: { error_kind: 'integrated_design_unsaved', message: 'The project has changes that are not saved. Save it first.' } }
const OLD = { state: 'out_of_date', text: 'This result is out of date: the project has changed since the run. Run the integrated design again.', answer: {} }
const assumed = (section, card, message) => ({ code: 'assumed_x', severity: 'warning', section, card, message, acknowledged: false, target: { section, entity: message } })
const FLOW = { sections: [{ section: 'assets', items: [
  assumed('assets', 'capacity', 'Transformer repair time 1,178.5 h: confirm it.'), assumed('assets', 'commercial', 'Generator price € 0.9 m per MW: confirm it.')] }] }

const NO_LIST = { ready: false, reason: '“genset_new” is also named in the common causes of failures, in “Engines on one gas line”. The app cannot carry that over to the new units yet. Take it out there and run the integrated design again, or enter the new units by hand.' }

let vite
const problems = []
try {
  const examples = JSON.parse(await fs.readFile(path.join(root, 'src/pages/hubDesign/__fixtures__/integratedGoal.json'), 'utf8'))
  const read = async f => JSON.parse(await fs.readFile(path.join(root, `src/pages/results/__fixtures__/${f}.json`), 'utf8'))
  const designs = await read('integratedDesign'), lists = await read('integratedDesignTake')
  const budget = 'The design costs more than the project\'s budget: € 4.9 m in 2027 (budget € 1 m).'
  const TAKE = { take_button: lists.eh_datacenter, take_list: lists.eh_datacenter, take_open: lists.eh_datacenter, take_staged: { ...lists.eh_datacenter_staged, budget }, take_refused: NO_LIST, take_done: NO_LIST }
  await fs.writeFile(TSX, entry); await fs.writeFile(HTML, page)
  vite = spawn('npx', ['vite', '--port', PORT, '--strictPort', '--host', '127.0.0.1'], { cwd: root, stdio: 'ignore', detached: true })
  for (let i = 0; i < 60; i++) { try { if ((await fetch(url)).ok) break } catch {} await new Promise(r => setTimeout(r, 500)) }
  await fs.mkdir(OUT, { recursive: true })
  const browser = await chromium.launch()
  for (const [theme, mode, st, w, part] of SHOTS) {
    const ctx = await browser.newContext({ viewport: { width: w + 40, height: 900 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    const p = await ctx.newPage()
    p.on('pageerror', e => problems.push(`${theme}/${mode}/${st}: ${e.message}`))
    await p.route('**/api/projects/p/**', r => r.fulfill({ json: r.request().url().endsWith('/flow') ? FLOW : r.request().url().includes('/goal') ? examples[st] : { state: 'none', answer: null } }))
    const running = RUNS[st]
    if (running) {
      await p.route('**/api/projects/p/integrated-design', r => r.fulfill({ json: ['run_first', 'run_waits', 'run_stopped'].includes(st) ? { state: 'none', answer: null } : st === 'run_finished' ? { ...OLD, state: 'current', text: '' } : OLD }))
      await p.route('**/api/projects/p/integrated-design/goal', r => r.fulfill({ json: examples.confirmed }))
      await p.route('**/api/projects/p/integrated-design/run', r => r.request().method() === 'POST' ? r.fulfill({ status: 409, json: UNSAVED }) : r.fulfill({ json: running }))
    }
    const take = TAKE[st]
    if (take) {
      const taken = { ...designs.out_of_date, taken_at: '2026-12-24T10:00:00+00:00', text: 'The units of this design are in the project now. This result was calculated before that. Studies made earlier do not have them. Run them again.' }
      await p.route('**/api/projects/p/integrated-design', r => r.fulfill({ json: st === 'take_done' ? taken : st === 'take_open' ? designs.not_reached : Object.values(designs).find(d => d.state === 'current') }))
      await p.route('**/api/projects/p/integrated-design/run', r => r.fulfill({ json: RUNS.run_first }))
      await p.route('**/api/projects/p/integrated-design/take', r => r.fulfill({ json: take }))
    }
    await p.goto(`${url}?theme=${theme}&mode=${mode}&w=${w}${st === 'card' ? '&card=1' : take ? '&take=1' : running ? '&run=1' : ''}`)
    if (take) await p.getByTestId('design-answer').waitFor()
    else if (running) await p.getByText(examples.confirmed.sentence, { exact: false }).waitFor()
    else await p.getByTestId(st === 'card' ? 'chat-edit-card' : 'integrated-goal').waitFor()
    if (st === 'run_stop') await p.getByRole('button', { name: 'Stop the run' }).click()
    if (st === 'run_unsaved') { await p.getByRole('button', { name: 'Run integrated design' }).click(); await p.getByRole('alert').waitFor() }
    if (take && !['take_button', 'take_done'].includes(st)) {
      await p.getByRole('button', { name: 'Use this design' }).click()
      await p.getByRole('dialog').getByText(take.headline ?? take.reason).waitFor()
    }
    if (part) await p.getByRole('button', { name: new RegExp(`${part}$`) }).first().click()
    await p.waitForTimeout(400)
    const at = (part || running || take) && w < 500 ? '-narrow' : part ? `-${part.toLowerCase().replace(' ', '-')}` : ''
    // A dialog covers the window, not the page's own part.
    await (take ? p : p.getByTestId('harness')).screenshot({ path: path.join(OUT, `goal-${theme}-${mode}-${st}${at}.png`) })
    await ctx.close()
  }
  await browser.close()
} finally {
  if (vite) process.kill(-vite.pid)
  await fs.rm(TSX, { force: true }); await fs.rm(HTML, { force: true })
}
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
