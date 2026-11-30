import { createRequire } from 'module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
import fs from 'fs'
const OUT = new URL('.', import.meta.url).pathname
const pw = fs.readFileSync(process.env.HOME+'/.local/share/PyPSA Studio/dev-admin-password','utf8').trim()
const sse = (frames) => frames.map(([e, d, id]) => `${id ? `id: ${id}\n` : ''}event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('')
const json = (route, body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
const SSE_HDR = { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' }
const mocked = new Set()
const b = await chromium.launch()
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, colorScheme: 'light' })
const p = await ctx.newPage()
const mock = (pat, fn) => { mocked.add(pat); return p.route(pat, fn) }
await mock('**/api/chat/health', r => json(r, { ok: true, anthropic_api_key_present: true, default_model: 'claude-sonnet', confirmation_ttl_seconds: 300, active_profile: { id: 'claude', label: 'Claude', wire: 'anthropic' }, chat_ready: true }))
await mock('**/api/chat/settings/api-key', r => json(r, { configured: true, source: 'environment', hint: '…wxyz', overridden_by_environment: false, storage_path: '/x' }))
await mock('**/api/chat/profiles', r => json(r, { profiles: [{ id: 'claude', label: 'Claude', wire: 'anthropic', chat_ready: true }], active_profile_id: 'claude' }))
await mock('**/api/chat/history*', r => json(r, { sessions: [], messages: [], items: [] }))
import http from 'http'
let chatRes = null
const CORS = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
const srv = http.createServer((req, res) => {
  if (req.method === 'OPTIONS') { res.writeHead(204, CORS); return res.end() }
  if (req.url.startsWith('/stream')) {
    res.writeHead(200, { ...SSE_HDR, ...CORS })
    chatRes = res
    res.write(sse([
      ['session_init', { session_id: 'sess-shot', model: 'claude', turn_id: 't1' }],
      ['tool_request', { tool_name: 'run_simulation', tool_use_id: 'tu-sim', input: {} }],
      ['tool_progress', { tool_use_id: 'tu-sim', kind: 'PHASE', line: 'Building model' }],
      ['tool_progress', { tool_use_id: 'tu-sim', kind: 'PHASE', line: 'Presolve' }]]))
    return
  }
  res.writeHead(200, { ...SSE_HDR, 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' })
  res.write(sse([
    ['tool_progress', { tool_use_id: 'tu-sim', kind: 'PHASE', line: 'Optimising' }, '1:1'],
    ['tool_progress', { tool_use_id: 'tu-sim', kind: 'PHASE', line: 'Writing results' }, '1:2']]))
  // stream stays open: the monitor line stays in its "monitoring" state
})
await new Promise(r => srv.listen(9100, '127.0.0.1', r))
await mock('**/api/chat/stream', r => r.continue({ url: 'http://127.0.0.1:9100/stream' }))
await mock('**/api/chat/sess-shot/progress', r => r.continue({ url: 'http://127.0.0.1:9100/progress' }))
await p.goto('http://127.0.0.1:5173/'); await p.waitForTimeout(2000)
await p.fill('input[type=email],input[name=email]', 'admin@example.com')
await p.fill('input[type=password]', pw)
await p.keyboard.press('Enter'); await p.waitForTimeout(6000)
await p.getByText('Blank', { exact: true }).first().click(); await p.waitForTimeout(1000)
await p.getByRole('button', { name: 'Create blank project' }).click(); await p.waitForTimeout(6000)
console.log('url', p.url())

const PROG = '[data-testid="chat-tool-progress"]'
async function send(mode) {
  const sw = p.locator('[data-testid="ui-mode-switch"]')
  await sw.getByRole('button', { name: new RegExp(mode, 'i') }).first().click(); await p.waitForTimeout(800)
  await p.locator('textarea[placeholder^="message"]').first().fill('solve please'); await p.keyboard.press('Enter')
  await p.waitForSelector(PROG, { timeout: 10000 }); await p.waitForTimeout(800)
}
async function check(name, extra) {
  const n = await p.locator(PROG).count()
  const open = await p.locator(PROG).first().evaluate(el => el.open)
  console.log(name, 'count', n, 'open', open, extra ?? '')
  if (n !== 1) process.exitCode = 1
  await p.screenshot({ path: `${OUT}${name}.png` })
  return open
}
// 1. expert mid-run
await send('expert')
const rowText = await p.locator(PROG).first().evaluate(el => {
  let r = el.parentElement; while (r && !/run_simulation/.test(r.textContent.replace(el.textContent, ''))) r = r.parentElement
  return r ? r.textContent.replace(el.textContent, '') : ''
})
const reqOk = rowText.includes('→ run_simulation')
console.log('row contains "→ run_simulation":', reqOk, JSON.stringify(rowText.slice(0, 80)))
if (!reqOk) process.exitCode = 1
await p.locator(PROG + ' summary').click(); await p.waitForTimeout(400)
await check('expert-midrun')
// 2. settle, same page
chatRes.write(sse([
  ['tool_result', { tool_name: 'run_simulation', tool_use_id: 'tu-sim', result: { status: 'started', detached_progress: true, _outcome: { version: 1, outcome: 'running', job_id: 'job-1' } } }],
  ['turn_done', {}], ['session_done', { reason: 'completed' }]]))
chatRes.end(); await p.waitForTimeout(1500)
const open2 = await check('expert-settled')
if (open2 !== true) { console.log('FAIL: not open after settle'); process.exitCode = 1 }
// 3. guided settled (fresh page; stream completes at once)
await p.reload(); await p.waitForTimeout(6000)
await send('guided')
chatRes.write(sse([
  ['tool_result', { tool_name: 'run_simulation', tool_use_id: 'tu-sim', result: { status: 'started', detached_progress: true, _outcome: { version: 1, outcome: 'running', job_id: 'job-1' } } }],
  ['turn_done', {}], ['session_done', { reason: 'completed' }]]))
chatRes.end(); await p.waitForTimeout(1500)
if (!(await p.locator(PROG).first().evaluate(el => el.open))) await p.locator(PROG + ' summary').click()
await p.waitForTimeout(400)
await check('guided-settled')
await b.close(); srv.closeAllConnections?.(); srv.close()
