/** LC-03 LC-T09/T10: a past run's view in the built app against the
 * authenticated native backend.
 * oj-grid is solved through the chat at Gas 50 EUR/MWh, re-priced to 60 and
 * solved again (real HiGHS, real execution cards). "Show me the capacity
 * results of the first run." opens the first run from its kept section: the
 * rendered source is historical, bound to that run, and shows gas LCOE 50, not
 * the current 60; the answer says the same number (LC-T09).
 * LC-T10: the user's own Clear, a newer turn about the latest run, and a
 * project switch each drop the past-run view; nothing of it is left showing.
 * Past-run parity: while the past run is on screen the Results header names
 * that run ("From the run of …", never "From the latest run"), and the one
 * Export chooser says the workbook holds the latest run and downloads the past
 * run's kept section, whose gas row is the one the view shows; a download after
 * access is lost is refused inline in the LC03-ACCESS-1 words.
 * LC-T08: while the past run is on screen the user loses access to the
 * project (the fixture makes it a colleague's and demotes the user from org
 * admin to member: a real database ACL change). Access loss clears the
 * session's open project, so its next read, in Guided and Expert, and the
 * assistant's own run tools say in plain words that no project is open for the
 * user now (LC03-ACCESS-1), and the way out (Clear) stays. The user's role is
 * then restored and they open the project again from Projects.
 * npm run build
 * PYPSA_COMPOSER_PYTHON=<test-env-python> CHROMIUM_BIN=<chromium> node scripts/smoke-copilot-lc03-historical.mjs
 * No paid inference. Artifacts omit credentials/cookies.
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
const artifacts = process.env.LC03H_ARTIFACTS || await fs.mkdtemp(path.join(os.tmpdir(), 'copilot-lc03h-'))
const PAST = 'Show me the capacity results of the first run.'
const LATEST = 'Show me the capacity results of the latest run.'
const REASON = "No project is open for you now, so this run's kept results are not shown."

function fixture(storage) {
  const child = spawn(python, [path.join(frontend, 'scripts/composer-fixture.py'), '--storage', storage, '--journey', 'lc03h'],
    { cwd: repository, stdio: ['ignore', 'pipe', 'inherit'] })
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
  if (child.exitCode !== null || child.signalCode !== null) return
  const exited = new Promise(resolve => child.once('exit', resolve))
  child.kill('SIGTERM')
  const timer = setTimeout(() => child.kill('SIGKILL'), 12000)
  await exited
  clearTimeout(timer)
}

async function send(page, text) {
  // Full-screen Results hides the dock transcript; the companion has its own input.
  if (await page.getByTestId('chat-input').isVisible()) {
    await page.getByTestId('chat-input').fill(text)
    await page.getByTestId('chat-send').click()
    return
  }
  const input = page.getByTestId('companion-live-input')
  const live = page.getByTestId('companion-live')
  for (let i = 0; await live.getAttribute('aria-pressed') !== 'true'; i += 1) {
    assert(i < 3, 'the in-page chat did not open')
    await live.click()
    await page.waitForTimeout(500)
  }
  await input.fill(text).catch(async error => {
    await page.screenshot({ path: path.join(artifacts, 'lc03h-failed-send.png') })
    throw error
  })
  await page.getByTestId('companion-live-send').click()
}

/** The answer of the nth turn carrying `tag`, from the floating companion. */
async function answer(page, tag, nth = 0) {
  const words = page.getByTestId('chat-messages').getByText(new RegExp(tag))
  await words.nth(nth).waitFor({ state: 'attached', timeout: 60000 }).catch(async error => {
    await page.screenshot({ path: path.join(artifacts, `lc03h-failed-${tag}.png`) })
    throw error
  })
  return (await words.nth(nth).textContent()).trim()
}

/** The past-run view as rendered: its source binding and the kept gas row. */
async function pastView(page, runId) {
  const shown = page.locator(`[data-result-binding][data-result-tab="capex"]`)
  await shown.first().waitFor({ timeout: 30000 })
  const binding = JSON.parse(await shown.first().getAttribute('data-result-binding'))
  const kept = JSON.parse(await shown.first().locator('pre').first().textContent())
  assert.equal(await page.getByTestId('discussed-run-chrome').getAttribute('data-run-id'), runId)
  return { binding, gas: kept.economics_by_carrier.by_carrier.gas }
}

/** The Results group header names the past run, never "From the latest run". */
async function pastHeader(page, runId) {
  const header = page.locator(`[data-testid="results-ghead-freshness"][data-freshness="past_run"][data-run-id="${runId}"]`)
  await header.waitFor({ timeout: 30000 })
  assert.equal(await page.locator('[data-testid="results-ghead-freshness"]:not([data-freshness="past_run"])').count(), 0)
  return (await header.textContent()).trim()
}

/** The one Export chooser (Hand-off › Exports, opened by the Expert sidebar's Project menu › Export…) on its Results workbook choice. */
async function openWorkbookChoice(page) {
  const item = page.getByRole('button', { name: 'Export…', exact: true }).first()
  if (!(await item.isVisible())) await page.getByTestId('sidebar-project-menu').click()
  await item.click()
  await page.getByText('Results workbook (Excel)', { exact: true }).click()
  // The listing probes every result view first.
  await page.getByTestId('workbook-run').waitFor({ timeout: 90000 }).catch(async error => {
    await page.screenshot({ path: path.join(artifacts, 'lc03h-failed-chooser.png') })
    throw error
  })
}

/** The discussed-run row's Export…: the same chooser, opened on its Results workbook choice. */
async function openRowExport(page) {
  await page.getByTestId('discussed-run-export').click()
  assert.equal(await page.locator('input[name="fmt"][value="workbook"]').isChecked(), true)
  await page.getByTestId('workbook-run').waitFor({ timeout: 90000 }).catch(async error => {
    await page.screenshot({ path: path.join(artifacts, 'lc03h-failed-row-export.png') })
    throw error
  })
}

/** Back from the chooser, Results still shows the same past run. */
async function stillOnPastRun(page, runId) {
  await page.locator(`[data-testid="discussed-run-chrome"][data-run-id="${runId}"]`).waitFor({ timeout: 10000 })
}

async function closeChooser(page, shot) {
  // The chooser is Results › Hand-off › Exports now (R6), not a dialog: leaving it is leaving Hand-off.
  await page.getByTestId('results-group-summary').click()
  await page.getByTestId('workbook-run').waitFor({ state: 'detached', timeout: 30000 })
  if (shot) await page.screenshot({ path: path.join(artifacts, shot) })
}

/** The six result families; capacity (`capex`) is the journey's main case. The others are opened the same way. */
const FAMILIES = [
  // The summary view is the run-level summary: its binding has no section, the discussed run's section is results_summary.
  { tab: 'summary', section: 'results_summary', bound: null },
  { tab: 'dispatch', section: 'results_dispatch' },
  { tab: 'loadflow', section: 'loadflow' },
  { tab: 'prices', section: 'results_prices' },
  { tab: 'emissions', section: 'results_emissions' },
]

/** A family's past-run view as rendered: bound to the first run's kept section, header and chrome naming that run. */
async function familyPast(page, family, runId, project) {
  const shown = page.locator(`[data-result-binding][data-result-tab="${family.tab}"]`)
  await shown.first().waitFor({ timeout: 30000 })
  const binding = JSON.parse(await shown.first().getAttribute('data-result-binding'))
  assert.equal(binding.scope, 'historical', family.tab)
  assert.equal(binding.run_id, runId, `${family.tab}: shows another run than the first`)
  assert.equal(binding.project_name, project)
  assert.equal(binding.section ?? null, 'bound' in family ? family.bound : family.section, family.tab)
  assert.equal(await page.getByTestId('discussed-run-chrome').getAttribute('data-run-id'), runId, family.tab)
  await pastHeader(page, runId)
  // The view says which run it holds; the latest run's id appears nowhere in it.
  return { binding, text: await shown.first().textContent() }
}

async function noPastView(page) {
  await page.getByTestId('discussed-run-chrome').waitFor({ state: 'detached', timeout: 30000 })
  assert.equal(await page.locator('[data-result-binding*="\\"scope\\":\\"historical\\""]').count(), 0)
  assert.equal(await page.getByText(/^Retained run /).count(), 0)
}

const storage = path.join(artifacts, 'storage')
const { child, base, credentials_file: file, network_file: network, control: fixtureControl } = await fixture(storage)
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN || undefined })
let report
try {
  const credentials = JSON.parse(await fs.readFile(file, 'utf8'))
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(String(error)))
  // Refused API reads, so an unexpected error toast names the read behind it.
  const refusedReads = []
  page.on('response', response => {
    if (response.status() >= 400 && response.url().includes('/api/')) {
      refusedReads.push(`${response.status()} ${response.request().method()} ${new URL(response.url()).pathname}`)
    }
  })
  await page.goto(base)
  await page.locator('#email').fill(credentials.email)
  await page.locator('#password').fill(credentials.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects\?signed_in=/)
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'pypsa_gui_csrf')?.value
  assert(csrf, 'Real login must issue CSRF')
  const headers = { 'X-CSRF-Token': csrf }
  const importGrid = async () => {
    const imported = await context.request.post(base + '/api/io/import/netcdf', { headers,
      multipart: { file: { name: 'oj-grid.nc', mimeType: 'application/x-netcdf', buffer: await fs.readFile(network) } } })
    assert(imported.ok(), `NetCDF import failed: ${imported.status()}`)
  }
  // A second project first, so the switch in LC-T10 has somewhere to go.
  await importGrid()
  assert((await context.request.post(base + '/api/projects/oj-grid-other', { headers })).ok())
  await importGrid()
  assert((await context.request.post(base + '/api/projects/oj-grid', { headers })).ok())
  // A missing site location blocks Run (template-e2e 01): confirm the fixture's site coordinates.
  const anchored = await context.request.put(base + '/api/projects/oj-grid/site-anchor', { headers,
    data: { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: 0 } })
  assert(anchored.ok(), `Site anchor failed: ${anchored.status()}`)
  await context.route(url => ['http:', 'https:'].includes(url.protocol) && url.hostname !== '127.0.0.1', route => route.abort())
  await page.addInitScript(theme => {
    localStorage.setItem('network-diagram:current-project', 'oj-grid')
    localStorage.setItem('network-diagram:assistant-dock', 'open')
    // LC03H_THEME=light: the same journey in the light theme, for its screenshots.
    if (theme) localStorage.setItem('network-diagram:theme', theme)
  }, process.env.LC03H_THEME || '')
  await page.goto(base + '/app')
  await page.getByTestId('chat-input').waitFor()

  // Two real solves through the ordinary execution card, Gas re-priced between them.
  const runs = []
  for (const n of [1, 2]) {
    if (n === 2) {
      const priced = await context.request.put(base + '/api/network/generators/Gas', { headers,
        data: { name: 'Gas', bus: 'B1', marginal_cost: 60 } })
      assert(priced.ok(), `Re-pricing Gas failed: ${priced.status()}`)
    }
    await send(page, 'Run the simulation.')
    await page.getByTestId('chat-confirm-approve').last().click()
    const started = page.getByTestId('chat-messages').getByText(/The solve was started \(job fg:[0-9a-f]+\)/).nth(n - 1)
    await started.waitFor({ state: 'attached', timeout: 60000 })
    runs.push('fg-' + (await started.textContent()).match(/fg:([0-9a-f]+)/)[1])
    for (let i = 0; ; i += 1) {
      const status = await (await context.request.get(base + '/api/simulation/status')).json()
      if (status.status === 'completed') break
      assert(i < 240, `solve ${n} did not complete: ${JSON.stringify(status)}`)
      await page.waitForTimeout(500)
    }
    await page.waitForTimeout(2000) // the detached monitor publishes the run manifest
  }
  assert.notEqual(runs[0], runs[1])

  const openProject = async (name, { reload = false } = {}) => {
    await page.getByRole('button', { name: /^Projects$/ }).first().click()
    await page.waitForURL(/\/projects/)
    // The list may still be the one cached while access was gone (10 s stale time).
    if (reload) await page.reload()
    // The whole card is its link, named "Open <project>" for assistive tech.
    // The server binds the session to it on activate; a turn sent before that
    // would still find no project open.
    const activated = page.waitForResponse(r => r.url().endsWith('/activate') && r.ok(), { timeout: 60000 })
    await page.getByRole('link', { name: `Open ${name}`, exact: true }).click({ timeout: 30000 })
      .catch(async error => {
        await page.screenshot({ path: path.join(artifacts, `lc03h-failed-card-${name}.png`) })
        throw error
      })
    await page.waitForURL(/\/app/).catch(async error => {
      await page.screenshot({ path: path.join(artifacts, `lc03h-failed-open-${name}.png`) })
      throw error
    })
    await page.getByTestId('chat-input').waitFor({ state: 'attached' }).catch(async error => {
      await page.screenshot({ path: path.join(artifacts, `lc03h-failed-open-${name}.png`) })
      throw error
    })
    await activated
  }

  const openPast = async nth => {
    // Counted before sending: reopening a project starts its transcript afresh.
    const answered = await page.getByTestId('chat-messages').getByText(/LC03H_PAST/).count()
    await send(page, PAST)
    // Binding the conversation to a run is a write: the user approves its card.
    const approvals = await page.getByTestId('chat-confirm-approve').count()
    await page.getByTestId('chat-confirm-approve').nth(approvals).click({ timeout: 60000 }).catch(async error => {
      await page.screenshot({ path: path.join(artifacts, `lc03h-failed-approve-${nth}.png`) })
      throw error
    })
    const words = await answer(page, 'LC03H_PAST', answered)
    const view = await pastView(page, runs[0])
    return { words, ...view }
  }

  // LC-T09: the first run, from its kept section, never the current results.
  const past = await openPast(0)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-past-run.png') })
  assert.match(past.words, new RegExp(`^LC03H_PAST Run ${runs[0]} \\(historical\\): gas LCOE 50(\\.0+)? EUR/MWh\\.$`))
  assert.equal(past.binding.scope, 'historical')
  assert.equal(past.binding.run_id, runs[0])
  assert.equal(past.binding.section, 'results_capacity')
  assert.equal(past.binding.project_name, 'oj-grid')
  assert.equal(past.gas.lcoe_eur_per_mwh.total, 50)   // the hand oracle; the current run's is 60

  // Past-run parity: the Results chrome names the run it shows, in Guided and
  // Expert, and the one Export chooser says the workbook holds the latest run
  // and downloads the past run's kept results, the section on screen.
  // The run's start time is its own request: until it arrives, the heading names the run by its id.
  await page.getByTestId('results-ghead-freshness').filter({ hasText: /^From the run of / }).waitFor({ timeout: 30000 })
  const pastWords = await pastHeader(page, runs[0])
  assert.match(pastWords, /^From the run of \d{1,2} \w{3}, \d{2}:\d{2}(:\d{2})?$/)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-past-header-guided.png') })
  // The row's Export… in Guided: the chooser names the past run, and Cancel
  // returns to Results with that run still on screen.
  await openRowExport(page)
  await page.locator(`[data-testid="workbook-past-run"][data-run-id="${runs[0]}"]`).waitFor({ timeout: 30000 })
  await page.screenshot({ path: path.join(artifacts, 'lc03h-export-past-run-guided.png') })
  await closeChooser(page)
  await stillOnPastRun(page, runs[0])
  await page.getByRole('button', { name: 'Expert', exact: true }).click()
  assert.equal(await pastHeader(page, runs[0]), pastWords)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-past-header-expert.png') })
  // Past-run parity, export: the row's Export… opens the one chooser on the
  // workbook, which says it holds the latest run and downloads the past run's
  // kept section on screen. Cancelled, Results still shows the same past run.
  await openRowExport(page)
  const note = page.locator(`[data-testid="workbook-past-run"][data-run-id="${runs[0]}"]`)
  await note.waitFor({ timeout: 30000 })
  assert.equal(await page.getByTestId('workbook-run').getAttribute('data-run-id'), runs[1])
  const exportNote = (await note.textContent()).trim()
  assert.match(exportNote, /^Results shows the run of .+: this workbook holds the latest run, from .+\.$/)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-export-past-run.png') })
  const link = page.locator(`[data-testid="workbook-past-run-download"][data-run-id="${runs[0]}"][data-section="results_capacity"]`)
  const [download] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), link.click()])
  assert.equal(download.suggestedFilename(), `run_${runs[0]}_results_capacity.json`)
  const keptFile = JSON.parse(await fs.readFile(await download.path(), 'utf8'))
  assert.equal(keptFile.run_id, runs[0])
  assert.equal(keptFile.section, 'results_capacity')
  // The file holds what the view shows: the past run's gas row, LCOE 50.
  assert.deepEqual(keptFile.data.economics_by_carrier.by_carrier.gas, past.gas)
  await closeChooser(page)
  await stillOnPastRun(page, runs[0])
  await page.screenshot({ path: path.join(artifacts, 'lc03h-after-chooser-expert.png') })
  // The Project menu's Export… returns to Results too.
  await openWorkbookChoice(page)
  await closeChooser(page)
  await stillOnPastRun(page, runs[0])

  // LC-T09 for the other five families: each past-run view is opened on the first run
  // (the assistant opens it from the family's kept section), bound to that run, never the latest.
  const families = []
  for (const family of FAMILIES) {
    const answered = await page.getByTestId('chat-messages').getByText(/LC03H_FAMILY/).count()
    await send(page, `Show me the ${family.tab} results of the first run.`)
    // Re-binding the conversation to a run it already holds needs no new approval; otherwise the user approves its card.
    const approvals = await page.getByTestId('chat-confirm-approve').count()
    const card = page.getByTestId('chat-confirm-approve').nth(approvals)
    const done = page.getByTestId('chat-messages').getByText(/LC03H_FAMILY/).nth(answered)
    for (let i = 0; !(await done.count()) && i < 240; i += 1) {
      if (await card.isVisible()) { await card.click(); break }
      await page.waitForTimeout(250)
    }
    const words = await answer(page, 'LC03H_FAMILY', answered)
    assert.equal(words, `LC03H_FAMILY ${family.tab} Run ${runs[0]} (historical) from ${family.section}.`)
    const view = await familyPast(page, family, runs[0], 'oj-grid')
    assert(!view.text.includes(runs[1]), `${family.tab}: the latest run's id is in the first run's view`)
    await page.screenshot({ path: path.join(artifacts, `lc03h-past-${family.tab}.png`) })
    // Guided vs Expert (LC-T09): the same run, kept section and header in both modes, for every family.
    for (const mode of ['Guided', 'Expert']) {
      await page.getByRole('button', { name: mode, exact: true }).click()
      const modeView = await familyPast(page, family, runs[0], 'oj-grid')
      assert.equal(modeView.binding.data_sha256, view.binding.data_sha256, `${family.tab} ${mode}: another rendering of the run`)
      const fresh = page.getByTestId('results-ghead-freshness')
      assert.equal(await fresh.getAttribute('data-freshness'), 'past_run', `${family.tab} ${mode}: the past run was lost`)
      assert.equal(await fresh.getAttribute('data-run-id'), runs[0], `${family.tab} ${mode}: another run is shown`)
    }
    families.push({ tab: family.tab, section: view.binding.section })
  }
  // Guided and Expert agree on the last family's header and run.
  // LC-03 (c): the past run stays on screen across Expert→Guided, with its
  // "From the run of …" header, until Clear or a newer run is chosen.
  const last = FAMILIES.at(-1)
  for (const mode of ['Guided', 'Expert', 'Guided', 'Expert']) {
    await page.getByRole('button', { name: mode, exact: true }).click()
    await familyPast(page, last, runs[0], 'oj-grid')
    const fresh = page.getByTestId('results-ghead-freshness')
    assert.equal(await fresh.getAttribute('data-freshness'), 'past_run', `${mode}: the past run was lost`)
    assert.equal(await fresh.getAttribute('data-run-id'), runs[0], `${mode}: another run is shown`)
  }

  // LC-T10 (1): the user's own Clear supersedes the past-run view.
  await page.getByTestId('discussed-run-chrome').getByRole('button', { name: 'Clear' }).click()
  await noPastView(page)
  // With no past run on screen the chooser names only the latest run, no link.
  await openWorkbookChoice(page)
  await page.locator(`[data-testid="workbook-run"][data-run-id="${runs[1]}"]`).waitFor({ timeout: 30000 })
  assert.equal(await page.getByTestId('workbook-past-run-download').count(), 0)
  assert.match((await page.getByTestId('workbook-run').textContent()).trim(), /^Holds the latest run, from .+\.$/)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-export-latest.png') })
  await closeChooser(page)
  await page.getByRole('button', { name: 'Guided', exact: true }).click()

  // LC-T10 (2): a newer turn about the latest run supersedes it too.
  await openPast(1)
  await send(page, LATEST)
  const latest = await answer(page, 'LC03H_LATEST')
  assert(Math.abs(Number(latest.match(/gas LCOE (\S+) EUR\/MWh/)[1]) - 60) < 1e-6, latest)
  await noPastView(page)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-latest.png') })

  // LC-T08: access to the project is lost while its past run is on screen.
  await openPast(2)
  const control = async action => {
    const response = await fetch(`${fixtureControl}/${action}`, { method: 'POST' })
    assert.equal(response.status, 204, `${action} failed`)
  }
  refusedReads.length = 0
  await control('revoke-access')
  // The next read of the past run (another tab of it) is refused, in the server's words.
  await page.locator('[data-assurance-tab="summary"], button:has-text("Summary")').first().click()
  const refusal = page.getByRole('status').filter({ hasText: REASON })
  await refusal.first().waitFor({ timeout: 60000 }).catch(async error => {
    await page.screenshot({ path: path.join(artifacts, 'lc03h-failed-refusal.png') })
    throw error
  })
  assert.equal(await page.getByText(/not been substituted/).count(), 0)
  assert.equal(await page.getByText('Project not found').count(), 0,
    `error toast; refused reads since access was revoked: ${[...new Set(refusedReads)].join(', ')}`)
  // The way out stays: the run chrome's Clear and the panel's own close.
  assert(await page.getByTestId('discussed-run-chrome').getByRole('button', { name: 'Clear' }).isVisible())
  await page.screenshot({ path: path.join(artifacts, 'lc03h-refused-guided.png') })
  await page.getByRole('button', { name: 'Expert', exact: true }).click()
  await refusal.first().waitFor({ timeout: 60000 })
  assert(await page.getByTestId('discussed-run-chrome').getByRole('button', { name: 'Clear' }).isVisible())
  await page.screenshot({ path: path.join(artifacts, 'lc03h-refused-expert.png') })
  // The chooser's download of the past run is refused inline, in the same words
  // (its listing fails too, but the past run's link stays), with no toast.
  await page.getByTestId('discussed-run-export').click()
  const pastLink = page.locator(`[data-testid="workbook-past-run-download"][data-run-id="${runs[0]}"]`)
  await pastLink.waitFor({ timeout: 90000 })
  await pastLink.click()
  const refusedDownload = page.locator('[data-testid="workbook-past-run-refused"]')
  await refusedDownload.waitFor({ timeout: 60000 })
  assert.equal((await refusedDownload.textContent()).trim().startsWith(REASON), true)
  assert.equal(await page.getByText('Project not found').count(), 0,
    `error toast; refused reads since access was revoked: ${[...new Set(refusedReads)].join(', ')}`)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-export-refused.png') })
  await closeChooser(page, 'lc03h-after-refused-chooser.png')
  await stillOnPastRun(page, runs[0])
  // The assistant gets the same reason from its own tools.
  await send(page, PAST)
  const refusedAnswer = await answer(page, 'LC03H_REFUSED')
  assert(refusedAnswer.includes(REASON), refusedAnswer)
  // The companion folds the answer; open it so the refusal card is on screen.
  const showAnswer = page.getByRole('button', { name: 'Show answer' }).last()
  if (await showAnswer.isVisible()) await showAnswer.click()
  await page.screenshot({ path: path.join(artifacts, 'lc03h-refused-chat.png') })
  await control('restore-access')
  await page.getByRole('button', { name: 'Guided', exact: true }).click()
  // Access back, the project is opened again from Projects, as the words say.
  await openProject('oj-grid', { reload: true })

  // LC-T10 (3): a project switch leaves nothing of the past run behind.
  await openPast(3)
  // The user's own switch: the Projects page, then the other project.
  await openProject('oj-grid-other')
  await page.waitForFunction(() => localStorage.getItem('network-diagram:current-project') === 'oj-grid-other',
    null, { timeout: 30000 })
  await page.getByTestId('chat-input').waitFor({ state: 'attached' })
  await noPastView(page)
  await page.screenshot({ path: path.join(artifacts, 'lc03h-switched.png') })

  assert.deepEqual(errors, [])
  report = { journey: 'LC-T09/T10 historical', passed: true, solves: runs.length,
    past: { answer: past.words.replace(runs[0], '<first run>'), scope: past.binding.scope,
      section: past.binding.section, gasLcoe: past.gas.lcoe_eur_per_mwh.total },
    parity: { header: pastWords, exportNote, file: `run_<first run>_${keptFile.section}.json`,
      fileGasLcoe: keptFile.data.economics_by_carrier.by_carrier.gas.lcoe_eur_per_mwh.total },
    families,
    superseded: ['clear', 'newer turn', 'project switch'], latest, refused: refusedAnswer,
    screenshots: ['lc03h-past-run.png', 'lc03h-past-header-guided.png', 'lc03h-past-header-expert.png',
      'lc03h-export-past-run.png', 'lc03h-export-past-run-guided.png', 'lc03h-after-chooser-expert.png',
      'lc03h-export-latest.png', 'lc03h-export-refused.png',
      'lc03h-latest.png', 'lc03h-refused-guided.png',
      'lc03h-refused-expert.png', 'lc03h-refused-chat.png', 'lc03h-switched.png'] }
  await context.close()
} finally {
  await browser.close()
  await stop(child)
  await fs.rm(storage, { recursive: true, force: true })
}
console.log(JSON.stringify(report, null, 2))
