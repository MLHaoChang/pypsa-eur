// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Shots: dialog panel edges, the "Read failed" pill beside a real "not in this run" case, an
 * unreadable study stage and the Island tab's unchecked freshness (component harness, no API).
 * node scripts/dialog-read-failed-shots.mjs [out-dir]   (default: .scratch/dialog-read-failed/shots)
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
const entry = `.dialog-read-failed-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dialog-read-failed', 'shots'))
let server, browser
const pageErrors = []
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {ConfirmDialog} from './components/ConfirmDialog'
import RescaleDialog from './components/RescaleDialog'
import VintagePeriodBoundsModal from './components/VintagePeriodBoundsModal'
import ResultState from './components/ResultState'
import Kpi from './components/Kpi'
import StudyChainStepper from './components/studyChain/StudyChainStepper'
import {IslandTab} from './pages/results/ControlStudyTabs'
import {networkApi} from './api/network'
import {campusApi} from './api/campusElectrical'
import {displayedResultsApi} from './api/displayedResults'
import {studyStagesApi} from './api/studyChain'
import {useUIStore} from './store/uiStore'
import './index.css'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
useUIStore.setState({ currentProject: 'Hub A', uiMode: q.get('mode') || 'expert', mode: q.get('mode') || 'expert' } as never)
const none = () => new Promise<never>(() => {})
Object.assign(networkApi, { getInvestmentPeriods: async () => ({ periods: [2030, 2040] }), listVintageBounds: async () => ({ bounds: {} }) })
Object.assign(campusApi, { islandReport: none, controlStrategy: none, gfmSettings: none, islandCuts: none, islandCutsStatus: none, state: none })
Object.assign(studyStagesApi, { get: async () => ({ started: true, readable: true, stages: [
  { stage: 'load', label: 'Load', status: 'unreadable', stale_because: [], problem: null }] }) })
Object.assign(displayedResultsApi, { island: async () => ({
  data: { study: {}, report: null, cuts: { limit: 'Bridge-energy and pickup failures get no cut.', max_trials: 3, proposed: [], applied: [], trials: [] } },
  binding: { study_state: 'ok', report_state: 'unreadable', cuts_state: 'ok', study_at: '2026-10-21T09:30:00+00:00', freshness: 'unreadable' } }) })
const preview = { name: 'L1', old_length: 1.78, new_length: 476.3, old: { r: 3, x: 17.5, b: 0.00015 }, new: { r: 802.7, x: 4682.6, b: 0.04013 }, rel_change: 266.6, skipped_reason: null }
const views: Record<string, React.ReactNode> = {
  confirm: <ConfirmDialog open title="Delete scenario?" message="The scenario and its results are removed." confirmLabel="Delete" danger onConfirm={() => {}} onCancel={() => {}} />,
  rescale: <RescaleDialog previews={[preview]} blocked={[]} onAccept={() => {}} onDecline={() => {}} />,
  vintage: <VintagePeriodBoundsModal componentClass="Generator" name="pv" onClose={() => {}} />,
  states: <div data-testid="harness" className="flex flex-col gap-3 p-4" style={{ width: 560 }}>
    <ResultState state="read_failed" reason="The curtailment could not be read. Try again in a moment." />
    <Kpi label="Curtailed energy" value="" state="unavailable" reason="The solve returned no curtailment series." />
  </div>,
  stepper: <div data-testid="harness" className="p-4" style={{ width: 640 }}><StudyChainStepper /></div>,
  island: <div data-testid="harness" style={{ width: 700, height: 420 }}><IslandTab /></div>,
}
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{views[q.get('view')!]}</QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const shots = [['confirm'], ['rescale'], ['vintage'], ['states'], ['stepper', 'guided'], ['stepper', 'expert'], ['island', 'guided'], ['island', 'expert']]
  for (const [view, mode] of shots) {
    for (const theme of ['light', 'dark']) {
      const page = await browser.newPage({ viewport: { width: 760, height: 520 }, deviceScaleFactor: 2 })
      page.on('pageerror', e => { pageErrors.push(e.message) })
      await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?view=${view}&theme=${theme}&mode=${mode || 'expert'}`)
      const dialog = ['confirm', 'rescale', 'vintage'].includes(view)
      const target = dialog ? page.getByRole('dialog').locator(':scope > div') : page.getByTestId('harness')
      await target.waitFor()
      if (view === 'stepper') await page.getByText('could not be read').first().waitFor()
      if (view === 'island') await page.getByText('Could not check').waitFor()
      if (view === 'vintage') await page.getByText('2030').waitFor()
      const f = path.join(out, `${view}${mode ? `-${mode}` : ''}-${theme}.png`)
      if (dialog) { // the panel with a little of the scrim around it, so its edge shows
        const b = await target.boundingBox()
        await page.screenshot({ path: f, clip: { x: b.x - 16, y: b.y - 16, width: b.width + 32, height: b.height + 32 } })
      } else await target.screenshot({ path: f })
      console.log(f)
      await page.close()
    }
  }
  if (pageErrors.length) throw new Error('page error: ' + pageErrors[0])
} finally {
  await browser?.close(); await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
