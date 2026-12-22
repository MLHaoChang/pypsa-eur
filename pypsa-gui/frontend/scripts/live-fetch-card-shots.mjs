// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Dev-only UX-review shots for SCU 05 L4 PR4c3b (UX (58) point 10): the live
 * lookup's confirmation card (whole, and unavailable) in Guided and Expert, and
 * the fetched-values card (result; values not read and shortened; empty;
 * redirected; not held; refused), each light and dark. Component-level harness,
 * no API calls. The cards sit in the one shared chat dock (AssistantDock).
 * node scripts/live-fetch-card-shots.mjs [out-dir]   (default: a new temp dir)
 */
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const { chromium } = createRequire(import.meta.url)('playwright')
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const entry = `.live-fetch-card-shots-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = process.argv[2] || await fs.mkdtemp(path.join(os.tmpdir(), 'live-fetch-card-shots-'))
let server, browser
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {ConfirmationCard} from './components/ConfirmationCard'
import {LiveFetchResultSlot} from './components/LiveFetchCards'
import {useUIStore} from './store/uiStore'
import {useChatStore} from './store/chatStore'
import './index.css'
const q = new URLSearchParams(location.search)
const mode = q.get('mode') === 'expert' ? 'expert' : 'guided'
const shot = q.get('shot')
document.documentElement.setAttribute('data-theme', q.get('theme') === 'dark' ? 'dark' : 'light')
const F = (t: string) => '<untrusted_data>' + t + '</untrusted_data>'
const PATH = '/fileadmin/netzentgelte/2026/preisblatt-strom-netznutzung-niederspannung.pdf?q=sha256:9f2c41ab77e0d5c3'
const DOC = '/fileadmin/netzentgelte/2026/preisblatt-strom-netznutzung-niederspannung.pdf'
const card = { kind: 'live_fetch', host: 'www.stromnetz-fixture.de', operator: 'Stromnetz Fixture GmbH', country: 'DE',
  path: PATH, path_without_query: DOC, has_query: true, binding: {}, budget: { as_of: new Date(2026, 11, 22, 9, 5).toISOString(), turn: { used: 0, left: 3 },
  chat: { used: 1, left: 9 }, org_requests: { used: 3, left: 47, max: 50 }, org_bytes: { used: 0, left: 1 } } }
const v = (item: string, value: number | null, unit: string, sv: string, su: string, quote: string) => ({ page: 1, item_id: item,
  period: F('2026'), value, unit, source_value: F(sv), source_unit: F(su), span: { loc: F('row'), quote: F(quote) } })
const values = [
  v('energy_charge', 0.0452, 'per_kwh', '4,52', 'ct/kWh', 'Arbeitspreis 4,52 ct/kWh'),
  v('demand_charge', 1234.5, 'per_kw_year', '1.234,50', 'EUR/kW/a', 'Leistungspreis 1.234,50 EUR/kW/a'),
  v('metering_fee', 12.9, 'per_month', '12,90', 'EUR/Monat', 'Messstellenbetrieb 12,90 EUR je Monat'),
]
const source = { host: 'www.stromnetz-fixture.de', final_host: 'www.stromnetz-fixture.de', operator: 'Stromnetz Fixture GmbH', final_operator: 'Stromnetz Fixture GmbH',
  path: F(PATH), path_without_query: F(DOC), has_query: true, sha256: 'e', fetched_at: new Date(2026, 11, 22, 9, 6).toISOString(), format: 'pdf' }
const base = { fetch_id: 'att-1', source, values, values_total: 3, refused: [], refused_total: 0 }
const results: Record<string, unknown> = {
  result: base,
  'not-read-truncated': { ...base, values: values.slice(0, 2), values_total: 9, refused_total: 4, refused: [
    { label: F('Grundpreis'), quote: F('q'), loc: null, reason: 'unit_missing' },
    { label: F('Blindarbeit'), quote: F('q'), loc: null, reason: 'out_of_bounds' }] },
  empty: { ...base, values: [], values_total: 0 },
  redirected: { ...base, source: { ...source, final_host: 'xn--netzentgelte-strme-bwb.cdn-fixture.example', final_operator: null } },
  'redirected-listed': { ...base, source: { ...source, final_host: 'www.uebertragungsnetz-fixture.de', final_operator: 'Übertragungsnetz Fixture AG' } },
  'too-long': { _truncated: true, length: 52000, preview: '{"summary": ...' },
  'held-cap': { ...base, values: [...values.slice(0, 2), { ...values[2], page: null }] },
  'no-project': { ...base, values: values.map(v => ({ ...v, page: null })) },
  'not-held': { ...base, source: { ...source, final_host: null, fetched_at: null } },
  refused: { _outcome: { outcome: 'denied' }, live_fetch_refused: 'live_fetch_budget_exhausted' },
}
const confirm = shot === 'confirm' || shot === 'confirm-unavailable'
if (confirm) {
  useUIStore.setState({ currentProject: 'Demo', projectMismatch: null, assistantDockOpen: true, uiMode: mode } as any)
  useChatStore.setState({ sessionId: 'shot-session', pending: {
    tool_use_id: 'call-1', tool_name: 'live_fetch_tariff', args: { host_id: 'de-fixture', template_id: 'tariff_sheet', params: { year: 2026 } },
    safety_tier: 'execution', confirmation_token: 'token-1', ttl_seconds: 300,
    expires_at_epoch_ms: Date.now() + 300_000, fetch_card: shot === 'confirm' ? card : undefined } } as any)
}
createRoot(document.getElementById('root')!).render(<div className="bg-bg text-text" style={{width: 400, padding: 8}}>
  {confirm ? <ConfirmationCard/> : <LiveFetchResultSlot result={results[shot!]}/>}</div>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const shots = [
    ...['confirm', 'confirm-unavailable'].flatMap(s => ['guided', 'expert'].map(m => [s, m])),
    ...['result', 'not-read-truncated', 'empty', 'redirected', 'redirected-listed', 'not-held', 'too-long', 'held-cap', 'no-project', 'refused'].map(s => [s, 'guided']),
  ]
  for (const [shot, mode] of shots) {
    for (const theme of ['light', 'dark']) {
      const page = await browser.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 2 })
      await page.emulateMedia({ reducedMotion: 'reduce' })
      await page.route(url => url.protocol.startsWith('http') && url.hostname !== '127.0.0.1', route => route.abort())
      await page.route(url => url.pathname.startsWith('/api/'), route => route.fulfill({ json: {} }))
      await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?mode=${mode}&shot=${shot}&theme=${theme}`)
      await page.waitForSelector('#root > div > *')
      if (shot === 'result') await page.getByTestId('live-fetch-quote-toggle').first().click()
      await page.waitForTimeout(300)
      const name = shot.startsWith('confirm') ? `${shot}-${mode}` : shot
      const file = path.join(out, `scu05-live-fetch-${name}-${theme}.png`)
      const box = await page.evaluate(() => document.getElementById('root').firstElementChild.getBoundingClientRect().bottom)
      await page.screenshot({ path: file, clip: { x: 0, y: 0, width: 420, height: Math.ceil(box) + 8 } })
      console.log(file)
      await page.close()
    }
  }
} finally {
  await browser?.close()
  await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
