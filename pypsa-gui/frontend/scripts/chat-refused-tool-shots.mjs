// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Dev-only UX-review shots for project-viewer-role 09 + 10: a viewer asks for
 * an edit; the refused tool row reads plain words (never `tool_not_offered` or
 * `project_view_only`) and the assistant relays the unnamed viewer sentence. A
 * second row shows an editor's tool_not_offered in words, under one existing
 * Done line for comparison. Component-level
 * harness (as scripts/chat-plain-names-shots.mjs), rows built by the same
 * TOOL_OUTCOME_DENIED_DETAIL_WORDS lookup ChatPanel uses, API mocked, no model
 * calls. Guided and Expert, dark and light.
 * NODE_PATH=/opt/node-tools/node_modules node scripts/chat-refused-tool-shots.mjs [out-dir]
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
const entry = `.chat-refused-tool-shots-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
const out = process.argv[2] || await fs.mkdtemp(path.join(os.tmpdir(), 'chat-refused-tool-shots-'))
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
import {TOOL_OUTCOME_DENIED_DETAIL_WORDS} from './components/activityWords'
import './index.css'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') === 'light' ? 'light' : 'dark'
const t0 = new Date(2026, 10, 28, 14, 2).getTime()
const row = (kind: string) => '✗ update_component — ' + TOOL_OUTCOME_DENIED_DETAIL_WORDS[kind]
const messages: any[] = [
  { id: 'u', role: 'user', content: 'Raise G1 marginal cost to 99', ts: t0 },
  { id: 't0', role: 'tool', content: '✓ bulk_update_components', tool_use_id: 'tu0', tool_name: 'bulk_update_components', tool_result: { _outcome: { version: 1, outcome: 'completed' } }, ts: t0 },
  { id: 't1', role: 'tool', content: row('project_view_only'), tool_use_id: 'tu1', tool_name: 'update_component', ts: t0 },
  { id: 'a', role: 'assistant', content: 'You can view this project. Ask its owner for edit access.', ts: t0 },
  { id: 't2', role: 'tool', content: row('tool_not_offered'), tool_use_id: 'tu2', tool_name: 'update_component', ts: t0 },
]
useUIStore.setState({ currentProject: 'Demo', projectMismatch: null, assistantDockOpen: true, uiMode: q.get('mode') === 'guided' ? 'guided' : 'expert' } as any)
useChatStore.setState({ sessionId: 'shot-session', messages, streaming: false, error: null, pending: null } as any)
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
  <div style={{display:'flex',height:'100vh'}}><ChatPanel/></div></QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const mode of ['guided', 'expert']) for (const theme of ['dark', 'light']) {
    const page = await browser.newPage({ viewport: { width: 420, height: 760 }, deviceScaleFactor: 2 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.route(url => url.protocol.startsWith('http') && url.hostname !== '127.0.0.1', route => route.abort())
    await page.route(url => url.pathname.startsWith('/api/'), route => {
      const p = new URL(route.request().url()).pathname
      if (p.endsWith('/chat/history')) return route.fulfill({ json: { turns: [], last_session_id: 'shot-session',
        bound_project: 'Demo', history_gap: 0, pending_turn: null } })
      if (p.endsWith('/chat/reliability/capabilities')) return route.fulfill({ json: { version: 1, mode: 'disabled', profiles: {} } })
      return route.fulfill({ json: {} })
    })
    await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}&mode=${mode}`)
    await page.getByText('Raise G1 marginal cost to 99').waitFor()
    const shown = await page.locator('body').innerText()
    for (const bad of ['tool_not_offered', 'project_view_only', '@']) {
      if (shown.includes(bad)) throw new Error(`panel shows "${bad}": ${shown}`)
    }
    await page.waitForTimeout(400)
    const file = path.join(out, `pvr-09-10-refused-row-${mode}-${theme}.png`)
    await page.screenshot({ path: file, fullPage: true })
    console.log(file)
    await page.close()
  }
} finally {
  await browser?.close()
  await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
