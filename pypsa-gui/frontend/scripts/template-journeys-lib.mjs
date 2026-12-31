/** Shared helpers for the template end-to-end journeys (E2E-TEMPLATES-1).
 * Boots the isolated loopback backend (composer-fixture.py, no model), signs in
 * through the real login form and offers the small set of UI moves every
 * journey uses. Every decision goes through the UI; the API is used only to
 * delete a project before a retry and to read the study status.
 * Gap handling: `gap(ctx, 'NN', 'what', fn)` runs fn. A failing fn is an
 * expected failure keyed to the gap issue (.scratch/template-e2e/issues/NN-*);
 * a passing fn FAILS the journey ("gap NN is fixed, drop the marker"), so a fix
 * flips the step from expected-fail to a normal assertion.
 */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

export const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const repository = path.resolve(frontend, '../..')
const { chromium } = createRequire(process.env.PLAYWRIGHT_MODULE_PATH || import.meta.url)('playwright')
export const python = process.env.PYPSA_COMPOSER_PYTHON || path.join(repository, '.pixi/envs/test/bin/python')

export async function tmpdir(prefix) { return fs.mkdtemp(path.join(os.tmpdir(), prefix)) }

export function startBackend(storage) {
  const child = spawn(python, [path.join(frontend, 'scripts/composer-fixture.py'), '--storage', storage, '--no-model'],
    { cwd: repository, stdio: ['ignore', 'pipe', 'inherit'] })
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Backend startup timed out')), 180000)
    let output = ''
    child.stdout.on('data', chunk => {
      output += chunk
      const line = output.split('\n').find(value => value.startsWith('{"base":'))
      if (line) { clearTimeout(timer); resolve({ child, ...JSON.parse(line) }) }
    })
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`Fixture exited ${code}`)) })
  })
}

export async function stopBackend(child) {
  if (child.exitCode !== null || child.signalCode !== null) return
  const exited = new Promise(resolve => child.once('exit', resolve))
  child.kill('SIGTERM')
  const timer = setTimeout(() => child.kill('SIGKILL'), 12000)
  await exited
  clearTimeout(timer)
}

export async function openBrowser() {
  return chromium.launch({ executablePath: process.env.CHROMIUM_BIN || undefined })
}

export async function signIn(context, page, base, credentialsFile) {
  const credentials = JSON.parse(await fs.readFile(credentialsFile, 'utf8'))
  await page.goto(base)
  await page.locator('#email').fill(credentials.email)
  await page.locator('#password').fill(credentials.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects/)
}

/** One journey context: the page, a step log and the expected-fail ledger. */
export function newContext({ page, context, base, out, template, mode }) {
  const open = new Map()  // API requests without an answer yet, for pageState
  page.on('request', request => {
    if (request.isNavigationRequest() && request.frame() === page.mainFrame()) open.clear()  // the page before is gone
    if (new URL(request.url()).pathname.startsWith('/api/')) open.set(request, Date.now())
  })
  for (const done of ['requestfinished', 'requestfailed']) page.on(done, request => open.delete(request))
  return { page, context, base, out, template, mode, open, at: 'the start', steps: [], skips: [], added: {}, xfails: [], unexpected: [], problems: [] }
}

/** The error's first line plus Playwright's own account of the wait: the locator and what kept it from acting. */
export function errorText(error) {
  const [first, ...log] = String(error?.message || error).replace(/\u001b\[\d+m/g, '').split('\n').map(line => line.trim())
  const why = log.filter(line => /waiting for (getBy|locator)|intercepts pointer events|not (visible|enabled|stable)|resolved to/.test(line))
  return [first, ...new Set(why.map(line => line.replace(/^(\d+ × |- )+/, '').slice(0, 300)))].slice(0, 5).join(' | ')
}

/** What the page showed when a move between two steps failed: its address, its first words, the requests still open. */
export async function pageState(ctx) {
  const words = await ctx.page.locator('body').innerText({ timeout: 2000 }).catch(() => '(no text)')
  const open = [...(ctx.open ?? [])].map(([request, since]) => `${new URL(request.url()).pathname} ${Date.now() - since} ms`)
  return `page ${new URL(ctx.page.url()).pathname}, open requests: ${open.slice(0, 8).join(', ') || 'none'}, text: ${words.replace(/\s+/g, ' ').slice(0, 200)}`
}

export async function step(ctx, name, fn) {
  const started = Date.now()
  ctx.at = name
  try {
    await fn()
    ctx.steps.push({ name, ok: true, ms: Date.now() - started })
  } catch (error) {
    ctx.steps.push({ name, ok: false, ms: Date.now() - started, error: errorText(error) })
    await shot(ctx, `FAIL-${name}`)
    throw error
  }
}

/** A step the template does not take, with the reason: written to the report, never a silent pass. */
export function skip(ctx, what, why) { ctx.skips.push({ what, why }) }

export async function gap(ctx, id, what, fn) {
  ctx.at = `gap ${id}`
  let passed = false
  let why = ''  // expected: the gap is still open. The report says why, so that a check that can't pass is seen.
  try { await fn(); passed = true } catch (error) {
    if (error instanceof ModeClickLost) throw error  // a fault of the app, not the gap this step expects
    why = errorText(error)
  }
  if (passed) {
    ctx.unexpected.push({ id, what })
    ctx.steps.push({ name: `gap ${id}: ${what}`, ok: false, ms: 0, error: `gap ${id} is fixed; remove its expected-fail marker` })
  } else {
    ctx.xfails.push({ id, what, why })
    ctx.steps.push({ name: `gap ${id}: ${what}`, ok: true, xfail: true, ms: 0 })
  }
}

export async function shot(ctx, name) {
  try { await ctx.page.screenshot({ path: path.join(ctx.out, `${ctx.template}-${name.replace(/[^\w.-]+/g, '_')}.png`) }) } catch { /* best effort */ }
}

export async function api(ctx, method, url, data) {
  const csrf = (await ctx.context.cookies()).find(cookie => cookie.name === 'pypsa_gui_csrf')?.value
  return ctx.context.request.fetch(ctx.base + url, { method, headers: csrf ? { 'X-CSRF-Token': csrf } : {}, ...(data === undefined ? {} : { data }) })
}

/** The Guided hub panel; reopens it when a drawer or a jump to Expert closed it. Never press Escape. */
export async function ensurePanel(ctx) {
  const { page } = ctx
  const panel = page.getByTestId('hub-design-panel')
  if (await panel.isVisible().catch(() => false)) return panel
  await chooseMode(ctx, 'Guided')
  // Guided draws the panel a moment after the switch: wait for it before the sidebar click, which would close it again.
  const shown = await panel.waitFor({ timeout: 5000 }).then(() => true, () => false)
  if (!shown) await page.getByTestId('sidebar-hub-design').click()
  await panel.waitFor()
  return panel
}

/** A drawer or an Expert jump can leave overlays over the rail; a reload keeps the project and clears them. */
export async function resetOverlays(ctx) {
  await ctx.page.reload()
  await ensurePanel(ctx)
}

export async function goSection(ctx, label) {
  await ensurePanel(ctx)
  const rail = ctx.page.getByRole('navigation', { name: 'Project flow sections' })
  await rail.getByRole('button', { name: new RegExp(`^\\s*(\\d+\\s*)?${label}`) }).first().click()
}

export function esc(text) { return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') }

// The allowed shortfall is stored once and changed in the goal of the integrated design (#3495). Guided's section 8 and
// Expert's Solver settings show it as text, with a link there.
const GOAL_CHECK_MS = 90000
export const GOAL_LINE = { Guided: 'hub-goal-lole-shared', Expert: 'solver-goal-lole-shared' }

/** Expert's Solver settings with the reliability goal in view. */
export async function openExpertGoal(ctx) {
  // The sidebar settles after the mode switch: open the panel again if the first click is lost.
  const network = ctx.page.getByRole('button', { name: 'Network', exact: true })
  for (let attempt = 0; attempt < 3 && !(await network.isVisible()); attempt++) {
    await ctx.page.getByText(/^Solver settings$/i).locator('visible=true').first().click()
    await network.waitFor({ timeout: 4000 }).catch(() => {})
  }
  await network.click()
}

/** The allowed shortfall that `mode` shows, in hours a year; '' where no limit is set. */
export async function shownGoal(ctx, mode = 'Guided') {
  const text = await ctx.page.getByTestId(GOAL_LINE[mode]).innerText()
  const hours = text.match(/([\d.]+) h a year/)?.[1]
  assert(hours || text.includes('No limit set'), `the goal line shows neither a limit nor its absence: ${text}`)
  return hours ?? ''
}

/** Waits until `mode` shows `hours`: after a save the line follows a moment later. */
export async function waitForGoal(ctx, hours, mode = 'Guided') {
  await ctx.page.getByTestId(GOAL_LINE[mode]).filter({ hasText: new RegExp(`(^|[^\\d.])${esc(hours)} h a year`) }).waitFor()
}

/** Follows the link of `mode`, ticks the limit where it is off, types `hours` and saves the goal. */
export async function saveGoal(ctx, mode, hours) {
  const { page } = ctx
  await page.getByTestId(GOAL_LINE[mode]).getByRole('button', { name: /Change it in/ }).click()
  const row = page.locator('[id="integrated-goal-row-lole/all_load//any"]')
  await row.getByRole('checkbox').check()
  await row.getByRole('spinbutton').fill(hours)
  const card = page.locator('#integrated-goal-card')
  // The button stays disabled while the card checks the typed value against the project; on a large site (the staged
  // concentrator) that takes longer than a click waits. Both waits start together, so neither is left unanswered.
  const [stored] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'PUT' && new URL(r.url()).pathname === '/api/simulation/solver_config', { timeout: GOAL_CHECK_MS + 30000 }),
    card.getByRole('button', { name: 'Save goal', exact: true }).click({ timeout: GOAL_CHECK_MS }),
  ])
  assert(stored.ok(), 'Save goal did not store the goal')
  await card.getByText('Saved.', { exact: true }).waitFor()
}

/** New project → From template → card; waits for the toast and /app. Returns the project name. */
export async function createFromTemplate(ctx, cardName, { form } = {}) {
  const { page } = ctx
  await page.getByRole('button', { name: 'New project' }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'From template', exact: true }).click()
  await dialog.getByRole('button', { name: new RegExp(`^${esc(cardName)}${cardName.includes('(staged') ? '' : '(?! \\(staged)'}`) }).first().click()
  if (form) await form(page)
  await page.getByText(/Created [“'].+[”'] from template/).first().waitFor({ timeout: 180000 })
  await page.waitForURL(/\/app/, { timeout: 60000 })
  const toast = await page.getByText(/Created [“'].+[”'] from template/).first().innerText()
  return toast.match(/Created [“'](.+?)[”']/)[1]
}

/** The click on Guided or Expert did not switch the mode. gap() passes it on: no expected failure may hide it. */
export class ModeClickLost extends Error {
  constructor(message) { super(message); this.name = 'ModeClickLost' }
}

/** Switches Guided/Expert and stops at once when the app did not follow. No second click: a user's click that is lost is a fault too. */
export async function chooseMode(ctx, mode) {
  const button = ctx.page.getByRole('group', { name: 'Interface mode' }).getByRole('button', { name: mode, exact: true })
  await button.click()
  const pressed = await button.and(ctx.page.locator('[aria-pressed="true"]')).waitFor({ timeout: 5000 }).then(() => true, () => false)
  if (!pressed) throw new ModeClickLost(`the click on "${mode}" did not switch the mode | ${await pageState(ctx)}`)
}

export async function report(ctx) {
  const file = path.join(ctx.out, `${ctx.template}-${ctx.mode}.json`)
  await fs.writeFile(file, JSON.stringify({ template: ctx.template, mode: ctx.mode, runSeconds: ctx.runSeconds, steps: ctx.steps, skips: ctx.skips, added: ctx.added, xfails: ctx.xfails, unexpected: ctx.unexpected }, null, 1))
  return file
}

export { assert }
