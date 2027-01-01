// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import fs from 'node:fs/promises'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = fileURLToPath(new URL('..', import.meta.url))
const repository = path.resolve(frontend, '../..')
const python = process.env.PYPSA_COMPOSER_PYTHON || path.join(repository, '.pixi/envs/test/bin/python')
const { chromium } = createRequire(process.env.PLAYWRIGHT_MODULE_PATH || import.meta.url)('playwright')
const { browserScenarios: scenarios } = JSON.parse(await fs.readFile(new URL('../../backend/tools/assistant_live/codex-b.json', import.meta.url)))
const artifacts = await fs.mkdtemp(path.join(os.tmpdir(), 'assistant-browser-'))
const storage = path.join(artifacts, 'private')
const report = []
const model = 'browser-stub'
const profile = 'loopback-browser'
const accepted = `stub-ok-${randomUUID()}`
const rejected = `stub-no-${randomUUID()}`
const secrets = [accepted, rejected]
const visit = ['light', 'dark']
const assistant = '[data-testid="chat-message"][data-role="assistant"]'
const fixtureProcessGroup = process.platform !== 'win32'
let stage = 'start'
let child, browserLaunch, stub

function fixture() {
  child = spawn(python, [path.join(frontend, 'scripts/composer-fixture.py'), '--storage', storage, '--no-model'],
    { cwd: repository, detached: fixtureProcessGroup, stdio: ['ignore', 'pipe', 'ignore'] })
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Fixture startup timed out')), 90_000)
    let output = ''
    child.stdout.on('data', chunk => {
      output += chunk
      const line = output.split('\n').find(value => value.startsWith('{"base":'))
      if (line) {
        clearTimeout(timer)
        resolve(JSON.parse(line))
      }
    })
    for (const event of ['error', 'exit']) child.once(event, () => {
      clearTimeout(timer)
      reject(new Error('Fixture stopped'))
    })
  })
}

function json(response, status, body) {
  response.writeHead(status, { 'Content-Type': 'application/json' })
  response.end(JSON.stringify(body))
}

function frame(response, delta, finish = null) {
  response.write(`data: ${JSON.stringify({ choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`)
}

function done(response) {
  response.end('data: [DONE]\n\n')
}

function tool(response, name, args) {
  frame(response, { tool_calls: [{ index: 0, id: `call-${name}`, type: 'function',
    function: { name, arguments: JSON.stringify(args) } }] }, 'tool_calls')
  done(response)
}

function tailTools(messages) {
  const lastUser = messages.findLastIndex(message => message.role === 'user')
  return messages.slice(lastUser + 1).filter(message => message.role === 'tool')
}

function busCount(result) {
  // The harness may fence tool text. Decode its structured content after the fence.
  const text = typeof result === 'string' ? result : JSON.stringify(result)
  const start = text.indexOf('{')
  const end = text.lastIndexOf('}')
  const resultData = JSON.parse(text.slice(start, end + 1))
  assert(Number.isSafeInteger(resultData.total_count), 'Bus tool must return a count')
  return resultData.total_count
}

async function modelRequest(request, response) {
  if (request.headers.authorization !== `Bearer ${accepted}`) {
    json(response, 401, { error: { message: `Rejected ${rejected}`, type: 'invalid_api_key' } })
    return
  }
  if (request.method === 'GET' && request.url === '/v1/models') {
    json(response, 200, { data: [{ id: model }] })
    return
  }
  if (request.method !== 'POST' || request.url !== '/v1/chat/completions') {
    json(response, 404, {})
    return
  }
  const chunks = []
  for await (const chunk of request) chunks.push(chunk)
  const { messages, stream } = JSON.parse(Buffer.concat(chunks))
  if (!stream) {
    json(response, 200, { choices: [{ message: { role: 'assistant', content: 'ok' } }] })
    return
  }
  const said = JSON.stringify(messages.findLast(message => message.role === 'user')?.content)
  const history = tailTools(messages)
  if (said.includes('BROWSER_LIMIT')) {
    json(response, 429, { error: { message: 'Local request limit' } })
    return
  }
  response.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' })
  if (said.includes('BROWSER_BREAK')) {
    frame(response, { content: 'Connection interrupted mid-answer.' })
    const timer = setTimeout(() => response.destroy(), 300)
    response.once('close', () => clearTimeout(timer))
    return
  }
  if (said.includes('BROWSER_SLOW')) {
    frame(response, { content: 'First words from the slow response.' })
    const heartbeat = setInterval(() => response.write(': pending\n\n'), 250)
    const timer = setTimeout(() => {
      frame(response, { content: ' The unrequested tail.' }, 'stop')
      done(response)
    }, 15_000)
    response.once('close', () => {
      clearInterval(heartbeat)
      clearTimeout(timer)
    })
    return
  }
  const turn = scenarios.flatMap(scenario => scenario.turns).find(item => said.includes(item.marker))
  assert(turn, 'The stub received an unknown turn')
  if (!history.length) {
    if (turn.decide) tool(response, 'update_solver_config', { partial: { discount_rate: turn.rate } })
    else tool(response, 'list_components', { component_class: 'Bus', limit: 1 })
    return
  }
  const reply = turn.decide ? 'The app recorded the decision.' : `There are ${busCount(history[0].content)} buses in this project.`
  // First words and completion are distinct wire events.
  frame(response, { content: reply.split(' ').slice(0, 2).join(' ') })
  const timer = setTimeout(() => {
    frame(response, { content: ` ${reply.split(' ').slice(2).join(' ')}` }, 'stop')
    done(response)
  }, 250)
  response.once('close', () => clearTimeout(timer))
}

async function listen() {
  stub = createServer((request, response) => {
    void modelRequest(request, response).catch(() => {
      if (response.headersSent) response.destroy()
      else json(response, 500, { error: { message: 'Stub could not complete the local turn' } })
    })
  })
  stub.listen(0, '127.0.0.1')
  await once(stub, 'listening')
  return `http://127.0.0.1:${stub.address().port}/v1`
}

async function ok(response, label) {
  assert(response.ok(), `${label}: HTTP ${response.status()}`)
  return response.json()
}

function containsSecret(text) {
  return secrets.some(value => text.includes(value))
}

function pageAudit(context) {
  let leaked = false
  context.on('request', request => { leaked ||= containsSecret(request.url()) })
  context.on('console', message => { leaked ||= containsSecret(message.text()) })
  context.on('pageerror', error => { leaked ||= containsSecret(error.message) })
  return async page => {
    const visible = await page.locator('body').innerText()
    const keyInControl = await page.locator('input').evaluateAll((inputs, samples) =>
      inputs.some(input => samples.some(sample => input.value.includes(sample))), secrets)
    assert(!leaked && !keyInControl && !containsSecret(visible + page.url()), 'A synthetic key was exposed')
  }
}

async function shot(page, audit, name, evidence = {}) {
  await audit(page)
  await page.screenshot({ path: path.join(artifacts, `${name}.png`), animations: 'disabled' })
  report.push({ name, ...evidence })
}

async function logIn(page, app) {
  const credentials = JSON.parse(await fs.readFile(app.credentials_file, 'utf8'))
  secrets.push(credentials.password)
  await page.goto(app.base)
  await page.locator('#email').fill(credentials.email)
  await page.locator('#password').fill(credentials.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects\?signed_in=/)
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'pypsa_gui_csrf')?.value
  assert(csrf, 'Native login must issue CSRF')
  return { 'X-CSRF-Token': csrf }
}

async function openProject(page, app, project) {
  await page.goto(app.base + '/app')
  await page.evaluate(name => {
    localStorage.setItem('network-diagram:current-project', name)
    localStorage.setItem('network-diagram:assistant-dock', 'open')
    localStorage.setItem('network-diagram:assistant-dock-pinned', 'pinned')
  }, project)
  await page.reload()
  await page.getByTestId('chat-input').waitFor()
}

async function settingChange(page, method, suffix, action) {
  const [response] = await Promise.all([
    page.waitForResponse(result => result.request().method() === method
      && new URL(result.url()).pathname === `/api/chat/settings/llm/profiles/${profile}${suffix}`),
    action(),
  ])
  assert(response.ok(), `Native settings ${method} ${suffix}: HTTP ${response.status()}`)
  assert(!containsSecret(await response.text()), 'The settings response exposed a synthetic key')
}

async function setUp(page, audit, endpoint) {
  const add = name => page.getByTestId(`assistant-model-add-${name}`)
  const field = name => page.getByTestId(`assistant-model-${name}-${profile}`)
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await add('open').click()
  await add('label').fill('Loopback browser')
  await add('base-url').fill(endpoint)
  await add('model').fill(model)
  await add('submit').click()
  await field('row').waitFor()
  for (const [key, copy, id] of [[rejected, /endpoint rejected the key/i, 'bad-key'],
    [accepted, /^Connected/, 'connection']]) {
    stage = id
    await field('key-input').fill(key)
    await settingChange(page, 'PUT', '/key', () => field('key-save').click())
    await page.waitForFunction(id => document.querySelector(`[data-testid="${id}"]`)?.value === '',
      `assistant-model-key-input-${profile}`)
    await settingChange(page, 'POST', '/test', () => field('test').click())
    await field('test-result').filter({ hasText: copy }).waitFor()
    await shot(page, audit, id)
  }
  stage = 'model-selected'
  await field('radio').click()
  await field('radio').and(page.locator(':checked')).waitFor()
  await shot(page, audit, 'model-selected')
}

async function send(page, text) {
  const input = page.getByTestId('chat-input')
  await input.fill(text)
  const started = performance.now()
  await page.getByTestId('chat-send').click()
  return started
}

async function stopped(page) {
  await page.getByTestId('chat-abort').waitFor({ state: 'hidden' })
}

async function figure(page, turn, expected, audit, label) {
  const answers = page.locator(assistant)
  const before = await answers.count()
  const started = await send(page, turn.say)
  const answer = answers.nth(before)
  await answer.getByText(/^There are/).waitFor()
  const firstMs = Math.round(performance.now() - started)
  await answer.getByText(`There are ${expected} buses in this project.`, { exact: true }).waitFor()
  await stopped(page)
  await answer.scrollIntoViewIfNeeded()
  await shot(page, audit, label, { firstMs, wholeMs: Math.round(performance.now() - started), buses: expected })
}

async function decision(page, turn, readRate, audit, label) {
  const before = await readRate()
  assert.notEqual(before, turn.rate, 'A decision probe must ask for a change')
  await send(page, turn.say)
  const button = page.getByTestId(`chat-confirm-${turn.decide}`).last()
  await button.waitFor()
  assert.equal(await readRate(), before, 'An unconfirmed edit changed the project')
  await shot(page, audit, `${label}-pending`)
  await button.click()
  await button.waitFor({ state: 'hidden' })
  await stopped(page)
  const after = await readRate()
  assert.equal(after, turn.decide === 'approve' ? turn.rate : before, 'Readback disagrees with the user decision')
  await shot(page, audit, `${label}-${turn.decide}`, { before, after })
}

async function recovery(page, turn, count, audit, label) {
  stage = `${label}-partial`
  const streamFinished = page.waitForEvent('requestfinished', {
    predicate: request => new URL(request.url()).pathname === '/api/chat/stream',
  })
  // If a prior assertion fails, this wait must not reject out of band.
  void streamFinished.catch(() => {})
  const started = await send(page, 'Start a slow answer. BROWSER_SLOW')
  await page.getByText('First words from the slow response.', { exact: true }).waitFor()
  await shot(page, audit, stage, { firstMs: Math.round(performance.now() - started) })
  stage = `${label}-stop`
  await page.getByTestId('chat-abort').click()
  await streamFinished
  await stopped(page)
  assert.equal(await page.getByText(/unrequested tail/).count(), 0, 'Stop leaked the slow answer’s tail')
  await shot(page, audit, stage)
  stage = `${label}-ask-again`
  await figure(page, turn, count, audit, stage)
  for (const [marker, kind] of [['BROWSER_LIMIT', 'rate_limited'], ['BROWSER_BREAK', 'upstream_error']]) {
    stage = `${label}-${kind}`
    await send(page, `Check fixture recovery. ${marker}`)
    await page.locator(`[data-testid="chat-error-banner"][data-error-kind="${kind}"]`).waitFor({ timeout: 60_000 })
    await stopped(page)
    await shot(page, audit, stage)
  }
}

async function within(operation, ms) {
  let timer
  try {
    return await Promise.race([operation, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('Cleanup timed out')), ms)
    })])
  } finally {
    clearTimeout(timer)
  }
}

function killFixtureRemainder() {
  if (!fixtureProcessGroup) {
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL')
    return
  }
  // The detached fixture owns this group, including its backend subprocess.
  try {
    process.kill(-child.pid, 'SIGKILL')
  } catch (error) {
    if (error.code !== 'ESRCH') throw error
  }
}

async function closeFixture() {
  if (!child?.pid) return
  if (child.exitCode !== null || child.signalCode !== null) {
    killFixtureRemainder()
    return
  }
  const exited = once(child, 'exit')
  let timer
  try {
    // Give the fixture its normal chance to stop the backend and close logs.
    child.kill('SIGTERM')
    await Promise.race([exited, new Promise(resolve => { timer = setTimeout(resolve, 12_000) })])
  } finally {
    clearTimeout(timer)
    // A fixture exit does not imply that every process in its group exited.
    killFixtureRemainder()
  }
  await within(exited, 3_000)
}

async function closeStub() {
  if (!stub) return
  const closed = new Promise((resolve, reject) => stub.close(error => {
    if (error && error.code !== 'ERR_SERVER_NOT_RUNNING') reject(error)
    else resolve()
  }))
  stub.closeAllConnections()
  await within(closed, 5_000)
}

async function closeBrowser() {
  // Launch can still be in progress when a signal arrives. The launch itself
  // is bounded; its failure is reported by the main journey's catch.
  const browser = await browserLaunch?.catch(() => undefined)
  if (browser) await within(browser.close(), 10_000)
}

async function cleanupStep(name, operation) {
  try {
    await operation()
  } catch {
    // Teardown errors may also contain page content. Report only the step.
    console.error(`Assistant browser cleanup failed at ${name}`)
    process.exitCode ||= 1
  }
}

let completion
function finish() {
  return completion ??= (async () => {
    await Promise.all([
      cleanupStep('browser', closeBrowser),
      cleanupStep('backend fixture', closeFixture),
      cleanupStep('model stub', closeStub),
    ])
    await cleanupStep('private fixture storage', () => fs.rm(storage, { recursive: true, force: true }))
    await cleanupStep('results', async () => {
      await fs.writeFile(path.join(artifacts, 'results.json'), JSON.stringify({ model, report }, null, 2), { mode: 0o600 })
      console.log(`Private browser evidence: ${artifacts}`)
    })
  })()
}

let interrupted = false
function terminate(code) {
  if (interrupted) return
  interrupted = true
  process.exitCode = code
  void finish().then(() => process.exit(process.exitCode))
}
process.on('SIGINT', () => terminate(130))
process.on('SIGTERM', () => terminate(143))

async function run() {
  assert.equal(process.argv.length, 2, 'This runner accepts no provider or endpoint arguments')
  const app = await fixture()
  if (interrupted) return
  const endpoint = await listen()
  if (interrupted) return
  browserLaunch = chromium.launch({ executablePath: process.env.CHROMIUM_BIN || undefined,
    timeout: 15_000, handleSIGINT: false, handleSIGTERM: false })
  const browser = await browserLaunch
  if (interrupted) return
  // One owner and a fresh project per matrix leg. No project state is reused.
  for (const theme of visit) {
    const context = await browser.newContext({ colorScheme: theme, viewport: { width: 1440, height: 1000 } })
    const audit = pageAudit(context)
    await context.route(url => ['http:', 'https:'].includes(url.protocol) && url.origin !== app.base,
      route => route.abort())
    const page = await context.newPage()
    page.setDefaultTimeout(20_000)
    const headers = await logIn(page, app)
    const api = url => context.request.get(app.base + url).then(response => ok(response, url))
    for (const scenario of scenarios) {
      const label = `${scenario.reader}-${theme}`
      const create = () => context.request.post(`${app.base}/api/projects/from_template/${scenario.template}`,
        { headers, params: { name: `Browser ${label}` } }).then(response => ok(response, 'Create template'))
      stage = `${label}-project`
      await openProject(page, app, (await create()).imported)
      await page.getByTestId(`ui-mode-${scenario.reader}`).click()
      assert.equal(await page.locator('html').getAttribute('data-theme'), theme)
      if (theme === 'light' && scenario === scenarios[0]) {
        stage = 'no-key'
        await page.getByTestId('chat-input').fill('This turn must stay unsent.')
        await page.getByTestId('chat-send').and(page.getByTitle('Add an API key first (Settings → Assistant)')).waitFor()
        assert(await page.getByTestId('chat-send').isDisabled(), 'Send must be blocked without a key')
        await shot(page, audit, stage)
        stage = 'settings'
        await setUp(page, audit, endpoint)
        await page.reload()
      }
      const previousAnswer = `There are ${scenarios[0].buses} buses in this project.`
      const count = (await api('/api/network/buses')).length
      assert.equal(count, scenario.buses, 'Readback must identify the selected template')
      const readRate = async () => (await api('/api/simulation/solver_config')).discount_rate
      stage = `${label}-figure`
      await figure(page, scenario.turns[0], count, audit, stage)
      if (scenario !== scenarios[0]) {
        assert.equal(await page.getByText(previousAnswer, { exact: true }).count(), 0,
          'The second project exposed the first project’s answer')
      }
      for (const turn of scenario.turns.slice(1)) {
        stage = `${label}-${turn.decide}`
        await decision(page, turn, readRate, audit, stage)
      }
      stage = `${label}-reload`
      await page.reload()
      await page.getByText(`There are ${count} buses in this project.`, { exact: true }).last().waitFor()
      await shot(page, audit, stage)
      if (scenario !== scenarios[0]) {
        assert.equal(await page.getByText(previousAnswer, { exact: true }).count(), 0,
          'Reload exposed the first project’s answer')
        await recovery(page, scenario.turns[0], count, audit, label)
      }
    }
    await context.close()
  }
}

try {
  await run()
} catch (error) {
  // Raw browser/HTTP errors can contain page content. Keep only fixed stage and type.
  const frame = error.stack?.match(/assistant-live\.mjs:(\d+):\d+/)?.[1]
  if (!interrupted) {
    console.error(`Assistant browser checks failed at ${stage} (${error.name}, line ${frame ?? '?'})`)
    process.exitCode = 1
  }
} finally {
  await finish()
}
