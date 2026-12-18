// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Shots of checked-answer cards (assistant-assurance 36), mocked API, no model calls.
 * The answers file maps a name to { question, text, approval } as the backend built them
 * (the `answer_approved` frame and the streamed text of a real checked turn).
 *   node scripts/checked-answer-card-shots.mjs <answers.json> <out-dir>
 * Writes <name>-<light|dark>.png. The one-time touch hint is marked as shown first, so the
 * paste-tip banner is not in the shot.
 */
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const { chromium } = createRequire(import.meta.url)('playwright')
const [answersPath, outDir] = process.argv.slice(2)
assert(answersPath && outDir, 'usage: checked-answer-card-shots.mjs <answers.json> <out-dir>')
const answers = JSON.parse(await fs.readFile(answersPath, 'utf8'))
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const entry = `.checked-card-shots-${process.pid}.tmp`
const html = path.join(root, `${entry}.html`)
const source = path.join(root, 'src', `${entry}.tsx`)
await fs.mkdir(outDir, { recursive: true })
let server, browser
try {
  await fs.writeFile(html, `<!doctype html><html><body><div id="root"></div><script type="module" src="/src/${entry}.tsx"></script></body></html>`)
  await fs.writeFile(source, `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import AssistantDock from './components/AssistantDock'
import {useUIStore} from './store/uiStore'
import './index.css'
document.documentElement.dataset.theme = new URLSearchParams(location.search).get('theme') ?? 'light'
useUIStore.setState({currentProject:'Demo', projectMismatch:null, assistantDockOpen:true})
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
  <div style={{display:'flex',height:'100vh'}}><AssistantDock/></div></QueryClientProvider>)
`)
  server = await createServer({ configFile: false, root, appType: 'mpa', plugins: [react(), tailwindcss()],
    server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  for (const [name, answer] of Object.entries(answers)) {
    const { receipt, answer_id, turn_id, verdict } = answer.approval
    assert.equal(createHash('sha256').update(answer.text).digest('hex'), receipt.content_sha256, name)
    const scope = receipt.request_scope
    for (const theme of ['light', 'dark']) {
      const page = await browser.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 2 })
      await page.addInitScript(() => { localStorage.setItem('chat:touchHintShown', '1') })
      await page.emulateMedia({ reducedMotion: 'reduce', colorScheme: theme })
      await page.route(url => url.protocol.startsWith('http') && url.hostname !== '127.0.0.1', route => route.abort())
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      await page.route(url => url.pathname.startsWith('/api/'), async route => {
        const p = new URL(route.request().url()).pathname
        let data = {}
        if (p.endsWith('/reliability/context')) data = { version: 1, project_id: scope.project_id }
        else if (p.endsWith(`/chat/answers/${answer_id}`)) data = { version: 1, answer_id, turn_id,
          project_id: scope.project_id, text: answer.text, verdict, receipt }
        else if (p.endsWith('/reliability/capabilities')) data = { version: 1, mode: 'pilot',
          profiles: { [scope.profile]: { enabled: true } } }
        else if (p.endsWith('/chat/profiles')) data = { active_profile_id: 'fixture',
          profiles: [{ id: 'fixture', label: 'Fixture model', model: 'fixture', wire: 'openai', chat_ready: true }] }
        else if (p.endsWith('/chat/health')) data = { chat_ready: true,
          active_profile: { id: 'fixture', label: 'Fixture model', wire: 'openai' } }
        else if (p.endsWith('/chat/history')) data = { turns: [], last_session_id: null,
          bound_project: 'Demo', history_gap: 0, pending_turn: null }
        else if (p.endsWith('/chat/workflows')) data = { workflows: [] }
        else if (p.endsWith('/uploads')) data = []
        else if (p.endsWith('/dictation/config')) data = { available: false, languages: ['en'],
          max_bytes: 10485760, max_recording_seconds: 120 }
        else if (p.endsWith('/network/meta')) data = { name: 'Demo', bus_count: 1, snapshot_count: 3 }
        else if (p.endsWith('/simulation/status')) data = { running: false, status: 'completed', condition: 'optimal', dispatch: 'fresh' }
        else if (p.endsWith('/chat/stream')) {
          const frame = (event, d) => `event: ${event}\ndata: ${JSON.stringify(d)}\n\n`
          const body = frame('session_init', { session_id: 'shot-session', model: 'fixture', turn_id,
            assurance: { version: 1, mode: 'strict', state: 'checking' } })
            + frame('answer_approved', answer.approval) + frame('token', { delta: answer.text })
            + frame('turn_done', { answer_id })
          return route.fulfill({ contentType: 'text/event-stream', body })
        }
        await route.fulfill({ json: data })
      })
      await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/${entry}.html?theme=${theme}`)
      await page.waitForFunction(() => {
        const toggle = document.querySelector('[data-testid="checked-answer-control"] input')
        return toggle && !toggle.disabled
      })
      await page.getByRole('checkbox', { name: 'Check answers', exact: true }).check()
      await page.getByTestId('chat-input').fill(answer.question)
      await page.getByTestId('chat-send').click()
      await page.getByText('Requested results checked', { exact: true }).waitFor()
      assert.equal(await page.getByTestId('chat-touch-hint').count(), 0, 'paste-tip banner shown')
      assert.deepEqual(errors, [])
      const file = path.join(outDir, `${name}-${theme}.png`)
      await page.screenshot({ path: file })
      console.log(file)
      await page.close()
    }
  }
} finally {
  await browser?.close()
  await server?.close()
  await Promise.all([fs.rm(html, { force: true }), fs.rm(source, { force: true })])
}
