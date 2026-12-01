/** SC-07 S7 evidence: the native geometry-first journey in the built app against the authenticated
 * native backend, the same task in Expert and in Guided. The loopback wire (composer-fixture.py
 * --journey sc07s7) plays each turn's posted plan; no paid inference, no network.
 *  1 site:      a Site from coordinates, adopted, its buildings generated (real routes); Site 3D in the browser.
 *  2 card:      the chat maps an unmapped building (Expert: the IT load, Guided: L1): site_scene_prepare,
 *               then the site_scene_apply scene card (real).
 *  3 receipt:   Approve; the receipt, and the binding read back from the scene route (real).
 *  4 denied:    the chat maps a second one (Expert: the hydrogen offtake, Guided: the haber process);
 *               Deny. Nothing is bound (real).
 *  5 no provider: MOCKED in the browser: /api/chat/health and /api/chat/profiles answer chat_ready false
 *               (the real answers with that flag turned off). The companion's Explain with no provider.
 *  6 manual:    with no provider, the user maps the denied item to an unmapped building by hand in Site 3D's Model part
 *               (building picked on the canvas, item picked, Preview, Apply), real routes.
 *  7 results:   the ordinary run route solves (real), the Results part, and "Explain these results"
 *               answered by a real site_scene_results call.
 * Each in Expert and Guided, deviceScaleFactor 2, full page and a close crop. Each crop's visible
 * text is checked for preview ids, kind keys, em dashes and semicolons.
 * npm run build
 * PYPSA_COMPOSER_PYTHON=/root/.venv-pypsa-gui/bin/python node scripts/sc07-s7-journey-shots.mjs
 */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(process.env.PLAYWRIGHT_MODULE_PATH || import.meta.url)('playwright')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const repository = path.resolve(frontend, '../..')
const python = process.env.PYPSA_COMPOSER_PYTHON || path.join(repository, '.pixi/envs/test/bin/python')
const out = process.env.SC07S7_ARTIFACTS || path.join(repository, '.scratch/site-scene-generation/sc-07/evidence/s7')
await fs.mkdir(out, { recursive: true })
const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'sc07-s7-'))

const NAME = 'sc07-journey'
const SITE = { id: 'campus', name: 'Campus', buses: ['B1'], origin: { lng: 11.58, lat: 48.14 },
  boundary: [[11.579, 48.139], [11.581, 48.139], [11.581, 48.141]], placements: {} }
const box = (id, center, width, depth, height) => ({ id, center, width, depth, height, heading: 0, unit: 'm' })
// Per mode, two generated buildings: the first is mapped by chat, the second denied, then mapped by hand.
const BUILDINGS = { expert: [box('hall', [30, -60], 20, 12, 8), box('shed', [55, -90], 10, 10, 5)],
  guided: [box('lab', [10, -100], 16, 12, 6), box('depot', [75, -55], 12, 10, 5)] }
const feature = b => `greenfield:${b.id}`
// Per mode: what the chat maps (approved), and what it then maps (denied) and the user maps by hand.
const TARGETS = {
  expert: { chat: { class: 'Load', name: 'it' }, denied: { class: 'Load', name: 'h2_offtake' }, pick: /h2_offtake/ },
  guided: { chat: { class: 'Load', name: 'L1' }, denied: { class: 'Link', name: 'haber' }, pick: /haber/ },
}

function fixture(storage) {
  const child = spawn(python, [path.join(frontend, 'scripts/composer-fixture.py'), '--storage', storage, '--journey', 'sc07s7'],
    { cwd: repository, stdio: ['ignore', 'pipe', 'pipe'] })
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Backend startup timed out')), 120000)
    let output = ''
    child.stdout.on('data', chunk => {
      output += chunk
      const line = output.split('\n').find(value => value.startsWith('{"base":'))
      if (line) { clearTimeout(timer); resolve({ child, ...JSON.parse(line) }) }
    })
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`Fixture exited ${code}`)) })
  })
}

async function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return
  const exited = new Promise(resolve => child.once('exit', resolve))
  child.kill('SIGTERM')
  const timer = setTimeout(() => child.kill('SIGKILL'), 12000)
  await exited
  clearTimeout(timer)
}

let child, browser, result
const started = Date.now()
try {
  const fx = await fixture(path.join(temp, 'storage'))
  child = fx.child
  const { base, control } = fx
  const credentials = JSON.parse(await fs.readFile(fx.credentials_file, 'utf8'))
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN || undefined })
  const context = await browser.newContext({ viewport: { width: 1920, height: 1200 }, deviceScaleFactor: 2 })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(String(error)))
  await page.goto(base)
  await page.locator('#email').fill(credentials.email)
  await page.locator('#password').fill(credentials.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects\?signed_in=/)
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'pypsa_gui_csrf')?.value
  assert(csrf, 'Real login must issue CSRF')
  const headers = { 'X-CSRF-Token': csrf }
  const api = async (method, url, data) => {
    const r = await context.request.fetch(base + url, { method, headers, ...(data === undefined ? {} : { data }) })
    assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`)
    return r.status() === 204 ? null : r.json()
  }

  // 1. Geometry first: the network, a Site from coordinates, adopted, its buildings generated (real routes).
  const imported = await context.request.post(base + '/api/io/import/netcdf', { headers,
    multipart: { file: { name: 'sc07-journey.nc', mimeType: 'application/x-netcdf', buffer: await fs.readFile(fx.network_file) } } })
  assert(imported.ok(), `NetCDF import failed: ${imported.status()}`)
  await api('PUT', '/api/network/buses/B1', { name: 'B1', x: SITE.origin.lng, y: SITE.origin.lat })
  await api('POST', `/api/projects/${NAME}`)
  const scene = `/api/projects/${NAME}/sites/campus/scene`
  await api('PUT', `/api/projects/${NAME}/sites`, { version: 1, sites: [SITE] })
  const { digest } = await api('GET', scene)
  await api('POST', scene + '/adopt', { expected_digest: digest })
  const generated = await api('POST', scene + '/proposals', { action: 'generate_native',
    base_revision: (await api('GET', scene)).revision, inputs: { greenfield: [...BUILDINGS.expert, ...BUILDINGS.guided] } })
  await api('POST', `${scene}/proposals/${generated.id}/apply`, { expected_revision: generated.base_revision, input_hash: generated.input_hash })
  const plan = async body => {
    const r = await context.request.post(control + '/sc07s7-plan', { data: body })
    assert.equal(r.status(), 204)
  }
  const boundTo = async b => (await api('GET', scene)).associations
    .filter(a => a.feature === feature(b)).map(a => `${a.class}:${a.name}`)

  await context.route(url => ['http:', 'https:'].includes(url.protocol) && url.hostname !== '127.0.0.1', route => route.abort())
  // 5. No provider (MOCKED): the real health and profile answers, chat_ready turned off.
  const provider = { off: false }
  await page.route(url => ['/api/chat/health', '/api/chat/profiles'].includes(url.pathname), async route => {
    if (!provider.off) return route.continue()
    const resp = await route.fetch()
    const json = await resp.json()
    if (url(route).pathname === '/api/chat/health') Object.assign(json, { chat_ready: false, anthropic_api_key_present: false })
    else json.profiles = (json.profiles || []).map(p => ({ ...p, chat_ready: false }))
    return route.fulfill({ response: resp, json })
  })
  function url(route) { return new URL(route.request().url()) }
  await page.addInitScript(name => {
    localStorage.setItem('network-diagram:current-project', name)
    localStorage.setItem('network-diagram:assistant-dock', 'open')
  }, NAME)
  await page.goto(base + '/app')
  await page.getByTestId('chat-input').waitFor()
  const idle = () => page.waitForFunction(
    () => document.querySelector('[data-testid="chat-input"]')?.placeholder !== 'streaming…', null, { timeout: 60000 })
  const send = async text => {
    await page.getByTestId('chat-input').fill(text)
    await page.getByTestId('chat-send').click()
  }
  const transcript = async () => (await page.getByTestId('chat-messages').innerText()).slice(-1500)
  const ids = new Set([generated.id])
  const shots = []
  const report = {}
  const clean = (label, text) => {
    for (const id of ids) assert(!text.includes(id), `${label}: shows a preview id`)
    for (const bad of ['outcome_unknown', 'bind_targets', '—', ';']) assert(!text.includes(bad), `${label}: shows ${JSON.stringify(bad)}: ${text}`)
  }
  // `checked`: the regions whose words are checked (default the target). A whole-page shot checks
  // the Site 3D panel and the chat only, since the app's other chrome is not this journey's.
  const shoot = async (name, target, checked = [target]) => {
    await target.scrollIntoViewIfNeeded()
    let text = ''
    for (const region of checked) text += (await region.innerText()) + '\n'
    clean(name, text)
    shots.push(path.join(out, `${name}.png`))
    await page.screenshot({ path: shots.at(-1) })
    shots.push(path.join(out, `${name}-close.png`))
    const area = await target.boundingBox()
    assert(area, `${name}: no box to crop`)
    await page.screenshot({ path: shots.at(-1), clip: area })
    report[name] = text.slice(0, 600)
    return text
  }
  const panel = page.getByTestId('site-scene-panel')
  const part = async name => {
    await page.getByRole('tab', { name, exact: true }).click()
    await page.waitForTimeout(600)
  }
  const openSite3d = async () => {
    if (await panel.count()) return
    await page.getByRole('button', { name: 'Site 3D', exact: true }).click()
    await page.locator('[data-assurance-canvas="site"]').first().waitFor({ state: 'attached', timeout: 90000 })
    await panel.waitFor({ timeout: 30000 })
    // The empty Properties pane narrows the canvas: hide it (the user's own control).
    const hide = page.getByTitle('Hide panel', { exact: true })
    if (await hide.count()) await hide.first().click()
    await page.waitForTimeout(1500)
  }
  /** One chat bind: prepare, the scene card, then Approve or Deny. */
  async function chatBind(sentence, b, target, decision) {
    const now = await api('GET', scene)
    await plan({ [sentence]: { action: 'bind_targets', base_revision: now.revision,
      // bind_targets takes the whole set: keep every mapping already there, add this one.
      inputs: { associations: [...now.associations.map(a => ({ feature: a.feature, target: { class: a.class, name: a.name } })),
        { feature: feature(b), target }], groups: now.groups || [] }, say: 'That is the 3D site change.' } })
    const cards = await page.getByTestId('chat-edit-card').count()
    await send(sentence)
    const card = page.getByTestId('chat-edit-card').nth(cards)
    await card.waitFor({ timeout: 60000 }).catch(async e => { throw new Error(`${e.message}\n${await transcript()}`) })
    for (const p of (await api('GET', scene)).my_previews || []) ids.add(p.id)
    const receipts = await page.getByTestId('chat-edit-receipt').count()
    await page.getByTestId(`chat-confirm-${decision}`).last().waitFor()
    return { card, receipts }
  }

  for (const mode of ['expert', 'guided']) {
    // The buildings no mapping holds yet: the chat maps the first, the second is denied.
    const held = new Set((await api('GET', scene)).associations.map(a => a.feature))
    const free = Object.values(BUILDINGS).flat().filter(b => !held.has(feature(b)))
    assert(free.length >= 2, `two unmapped buildings for ${mode}`)
    const [first, second] = free
    const T = TARGETS[mode]
    await page.getByTestId(`ui-mode-${mode}`).click()
    await openSite3d()
    await part('Generate')
    await shoot(`journey-1-site-${mode}`, panel)

    // 2-3. The chat maps the first building, the user approves its card.
    const { card, receipts } = await chatBind(`Map the ${mode} first building.`, first, T.chat, 'approve')
    const cardText = await shoot(`journey-2-card-${mode}`, card)
    assert(!/ off /.test(cardText), `the card takes nothing off: ${cardText}`)
    await page.getByTestId('chat-confirm-approve').last().click()
    const receipt = page.getByTestId('chat-edit-receipt').nth(receipts)
    await receipt.waitFor({ timeout: 60000 }).catch(async e => { throw new Error(`${e.message}\n${await transcript()}`) })
    await idle()
    assert.deepEqual(await boundTo(first), [`${T.chat.class}:${T.chat.name}`], 'the approved card bound the first building')
    await shoot(`journey-3-receipt-${mode}`, receipt)

    // 4. The chat maps the second building, the user denies its card: nothing is bound.
    const denied = await chatBind(`Map the ${mode} second building.`, second, T.denied, 'deny')
    await page.getByTestId('chat-confirm-deny').last().click()
    await idle()
    assert.deepEqual(await boundTo(second), [], 'a denied card binds nothing')
    // The card is gone after Deny; the transcript's denied line is the evidence.
    assert.equal(await page.getByTestId('chat-confirm-approve').count(), 0, 'no card left to approve after Deny')
    const deniedText = await shoot(`journey-4-denied-${mode}`, page.getByTestId('chat-messages'))
    assert(/denied|did not approve|declined/i.test(deniedText), `the transcript names the denial: ${deniedText.slice(-400)}`)

    // 5. No provider (mocked flag): the companion still offers its words, the dock says chat is off.
    provider.off = true
    await page.reload()
    await openSite3d()
    await part('Model')
    await page.getByTestId('site-companion-explain').click()
    await page.waitForTimeout(800)
    await shoot(`journey-5-no-provider-${mode}`, page.locator('body'), [panel, page.getByTestId('chat-messages')])

    // 6. The manual fallback: the second building mapped by hand in the Model part (real routes).
    const canvas = page.locator('[data-assurance-canvas="site"] canvas').first()
    const area = await canvas.boundingBox()
    assert(area, 'the Site canvas has a box')
    const picked = page.getByTestId('assoc-building')
    const cover = await panel.boundingBox()
    const under = (x, y) => cover && x >= cover.x && x <= cover.x + cover.width && y >= cover.y && y <= cover.y + cover.height
    let found = null
    // The buildings are the light-grey blocks: find them in a screenshot of the canvas (decoded in
    // the page), then click each block's centre until the unmapped one is selected.
    const png = (await page.screenshot({ clip: area })).toString('base64')
    const spots = await page.evaluate(async ({ png, scale }) => {
      const img = new Image()
      img.src = `data:image/png;base64,${png}`
      await img.decode()
      const c = document.createElement('canvas')
      c.width = img.width; c.height = img.height
      const g = c.getContext('2d')
      g.drawImage(img, 0, 0)
      const { data } = g.getImageData(0, 0, c.width, c.height)
      const cell = 6 * scale, cells = new Map()
      for (let y = 0; y < c.height; y += 2) for (let x = 0; x < c.width; x += 2) {
        const i = (y * c.width + x) * 4, [r, gg, b] = [data[i], data[i + 1], data[i + 2]]
        if (r > 150 && r < 225 && Math.abs(r - gg) < 8 && Math.abs(r - b) < 8) {
          const k = `${Math.floor(x / cell)},${Math.floor(y / cell)}`
          cells.set(k, (cells.get(k) || 0) + 1)
        }
      }
      return [...cells].filter(([, n]) => n > 6 * scale * 6 * scale / 4 * 0.6)
        .map(([k]) => k.split(',').map(v => (Number(v) + 0.5) * cell / scale))
    }, { png, scale: 2 })
    report[`manual-spots-${mode}`] = spots.length
    for (const [sx, sy] of spots) {
      const [x, y] = [area.x + sx, area.y + sy]
      if (under(x, y)) continue
      await page.mouse.click(x, y)
      await page.waitForTimeout(80)
      if (await picked.count() && await page.getByTestId('assoc-none').count()) { found = [sx, sy]; break }
    }
    assert(found, 'a click on the canvas selected the unmapped building')
    report[`manual-click-${mode}`] = found.map(v => Math.round(v)).join(',')
    const picker = page.getByTestId('assoc-attach-picker')
    const option = await picker.locator('option').filter({ hasText: T.pick }).first().getAttribute('value')
    assert(option, `${T.denied.name} is on the attach list`)
    const before = new Set((await api('GET', scene)).associations.map(a => a.feature))
    await picker.selectOption(option)
    await page.getByTestId('assoc-preview').click()
    await page.getByTestId('assoc-apply').waitFor({ timeout: 20000 })
    await shoot(`journey-6-manual-preview-${mode}`, panel)
    for (const p of (await api('GET', scene)).my_previews || []) ids.add(p.id)
    await page.getByTestId('assoc-apply').click()
    await page.waitForFunction(() => !document.querySelector('[data-testid="assoc-apply"]'), null, { timeout: 20000 })
    await page.waitForTimeout(800)
    // The building picked on the canvas is any unmapped one: the new mapping must be on one of them.
    const now = (await api('GET', scene)).associations.filter(a => !before.has(a.feature))
    assert.deepEqual(now.map(a => `${a.class}:${a.name}`), [`${T.denied.class}:${T.denied.name}`], 'the manual attach bound one unmapped building')
    report[`manual-building-${mode}`] = now[0].feature
    await shoot(`journey-6-manual-applied-${mode}`, panel)
    provider.off = false
    await page.reload()
    await openSite3d()
  }

  // 7. Results: the ordinary run route solves; the chat explains through site_scene_results.
  await api('POST', '/api/simulation/run')
  for (let i = 0; i < 300; i += 1) {
    const st = await api('GET', '/api/simulation/status')
    if (st.status !== 'running') { report.solve = st.status; report.solve_detail = JSON.stringify(st).slice(0, 400); break }
    await new Promise(r => setTimeout(r, 500))
  }
  assert.equal(report.solve, 'completed', `the ordinary run completed: ${report.solve_detail}`)
  for (const mode of ['expert', 'guided']) {
    await page.getByTestId(`ui-mode-${mode}`).click()
    await page.reload()
    await openSite3d()
    await part('Results')
    await page.getByTestId('site-companion-explain').click()
    const prefill = await page.getByTestId('chat-input').inputValue()
    assert(prefill.startsWith('Explain these results'), `prefill: ${prefill}`)
    // The snapshot the prefill names (`at 2025-01-01 00:00:00`), as the tool's ISO label.
    const at = prefill.match(/at (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})/)
    assert(at, `the prefill names a snapshot: ${prefill}`)
    const snapshot = `${at[1]}T${at[2]}`
    // The wire matches the JSON-escaped message, so the plan's key is the prefill's ASCII start.
    await plan({ [prefill.split('\u201c')[0]]: { calls: [{ name: 'site_scene_results', arguments: { site_id: 'campus', snapshot } }],
      say: 'These are the 3D site results of the current solve.' } })
    const before = await page.locator('[data-testid="chat-message"][data-role="tool"]').count()
    await page.getByTestId('chat-send').click()
    await page.locator('[data-testid="chat-message"][data-role="tool"]').nth(before).waitFor({ timeout: 60000 })
      .catch(async e => { throw new Error(`${e.message}\n${await transcript()}`) })
    await idle()
    await shoot(`journey-7-results-${mode}`, page.locator('body'), [panel, page.getByTestId('chat-messages')])
  }
  assert.deepEqual(errors, [])
  result = { passed: true, seconds: Math.round((Date.now() - started) / 1000), report, screenshots: shots.map(s => path.relative(repository, s)) }
  await context.close()
} finally {
  if (browser) await browser.close()
  await stop(child)
  if (process.env.SC07S7_KEEP) console.error(`kept ${temp}`)
  else await fs.rm(temp, { recursive: true, force: true })
}
await fs.writeFile(path.join(out, 'report.json'), JSON.stringify(result, null, 2) + '\n')
console.log(JSON.stringify({ passed: result.passed, seconds: result.seconds, shots: result.screenshots.length }))
