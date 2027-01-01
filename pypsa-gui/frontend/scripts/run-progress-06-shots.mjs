// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Dev-only UX-review shots for run progress slice 6, PR B: the chat line for
 * a finished, a failed and a restart-stopped run, and one wait_for_job tool
 * row with the run estimate. Component-level harness (the chat panel, as
 * scripts/chat-plain-names-shots.mjs), API calls mocked, no model calls. The
 * lines arrive through the real path: a notice pushed to the run-notices store.
 * NODE_PATH=/opt/node-tools/node_modules node scripts/run-progress-06-shots.mjs [out-dir]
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
const entry = `.run-progress-06-shots-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = process.argv[2] || await fs.mkdtemp(path.join(os.tmpdir(), 'run-progress-06-shots-'))
let server, browser
try {
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(html, `<!doctype html><html><body><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import ChatPanel from './components/ChatPanel'
import {useUIStore} from './store/uiStore'
import {useChatStore} from './store/chatStore'
import {noticeFromJob, useRunNotices} from './components/runStatus/runNoticeStore'
document.documentElement.dataset.theme = 'dark'
import './index.css'
const t0 = new Date(2026, 10, 30, 14, 2).getTime()
const messages: any[] = [
  { id: 'u', role: 'user', content: 'Run the campus study and tell me when it is done.', ts: t0 },
  { id: 'a', role: 'assistant', content: 'The campus study is queued. I will keep an eye on it.', ts: t0 },
]
useUIStore.setState({ currentProject: 'Campus A', projectMismatch: null, assistantDockOpen: true, uiMode: 'expert' } as any)
useChatStore.setState({ sessionId: 'shot-session', messages, streaming: false, error: null, pending: null } as any)
const job = (over: any) => ({ id: 'j', project_id: 'Campus A', project_key: 'o:p', kind: 'campus', status: 'completed',
  position: null, objective: null, solve_time: null, condition: null, error: null, enqueued_at: 100,
  started_at: 1000, finished_at: 1360, can_dismiss: true, started_by_me: true, ...over })
;(window as any).shot = {
  end: (status: string) => useRunNotices.getState().push(noticeFromJob(job({ id: status, status }) as any)!),
  eta: () => useChatStore.getState().appendMessage({ role: 'tool', content: '✓ wait_for_job', tool_name: 'wait_for_job',
    tool_use_id: 'tu-1', tool_result: { _outcome: { version: 1, outcome: 'running' }, job: { status: 'queued', position: 2 }, terminal: false, completed: false,
      timed_out: true, wait_cancelled: false, estimate: { state: 'known', seconds: 312.4, samples: 3,
        run_ids: ['r1', 'r2', 'r3'], basis: 'Based on your last 3 runs of this project.',
        words: 'Waiting in the queue at position 2. A run like this usually takes about 5 min.' } } } as any),
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
  <div style={{display:'flex',height:'100vh'}}><ChatPanel/></div></QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 420, height: 620 }, deviceScaleFactor: 2 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.route(url => url.protocol.startsWith('http') && url.hostname !== '127.0.0.1', route => route.abort())
  await page.route(url => url.pathname.startsWith('/api/'), route => {
    const p = new URL(route.request().url()).pathname
    if (p.endsWith('/chat/history')) return route.fulfill({ json: { turns: [], last_session_id: 'shot-session',
      bound_project: 'Campus A', history_gap: 0, pending_turn: null } })
    return route.fulfill({ json: {} })
  })
  await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html`)
  await page.getByText('Run the campus study').waitFor()
  const steps = [
    ['a-finished', "shot.end('completed')", 'Campus study finished: Campus A · 6 min'],
    ['b-failed', "shot.end('failed')", 'Campus study failed: Campus A'],
    ['c-restart', "shot.end('interrupted')", 'Run stopped when the app restarted: Campus A'],
    ['d-eta-tool-row', 'shot.eta()', 'Waiting in the queue at position 2. A run like this usually takes about 5 min. Based on your last 3 runs of this project.'],
  ]
  for (const [name, call, want] of steps) {
    await page.evaluate(call)
    await page.getByText(want, { exact: true }).waitFor()
    await page.waitForTimeout(300)
    const file = path.join(out, `run-progress-06-${name}.png`)
    await page.screenshot({ path: file })
    console.log(file)
  }
} finally {
  await browser?.close()
  await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
