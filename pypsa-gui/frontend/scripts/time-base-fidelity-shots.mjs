// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC chain 12 shots on the real app: the time-base fidelity card in Guided (section 6) and the Expert "Time base"
 * block in the Time Series panel, light or dark, plus the loading and unavailable states (light). The route's
 * payload is mocked (a project's own network is not a whole year): FIXTURE is a JSON file made by
 * `services.time_base_fidelity.build` on the data-centre template's tiled year.
 * Needs the API on :8000 and Vite on :5173 (dev admin, scripts/dev-credentials.mjs).
 * Usage: FIXTURE=<file> node scripts/time-base-fidelity-shots.mjs [outDir]      env: BASE, THEME (dark|light)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const THEME = process.env.THEME || 'light'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'dc-template-study-chain', 'shots', '12'))
const FIXTURE = JSON.parse(await fs.readFile(process.env.FIXTURE, 'utf8'))
await fs.mkdir(OUT, { recursive: true })
const NAME = 'DC12 time base'
const browser = await chromium.launch()
const problems = []
try {
  const owner = await browser.newContext()
  const login = await owner.newPage()
  await login.goto(BASE)
  const c = devCredentials()
  await login.locator('#email').fill(c.email)
  await login.locator('#password').fill(c.password)
  await login.getByRole('button', { name: 'Sign in', exact: true }).click()
  await login.waitForURL(/\/projects/)
  await login.waitForLoadState('networkidle')
  const made = await login.evaluate(async ({ name }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const list = await projectsApi.list().catch(() => [])
    if (list.some(x => x.name === name)) await projectsApi.delete(name, true)
    try { await projectsApi.createFromTemplate('eh_datacenter', name, { dc_load: {} }); return 'made' } catch (e) { return `failed: ${e.message}` }
  }, { name: NAME })
  if (made !== 'made') problems.push(made)
  const auth = await owner.storageState()
  await owner.close()

  async function open(mode, theme, route) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1280, height: 1000 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, project, theme }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
    }, { mode, project: NAME, theme })
    const page = await ctx.newPage()
    page.setDefaultTimeout(30000)
    page.on('pageerror', e => problems.push(`page error: ${e.message}`))
    await page.route('**/time-base-fidelity', route)
    await page.goto(BASE)
    await page.getByText('Open project').first().waitFor()
    await page.getByRole('link', { name: new RegExp(NAME) }).or(page.getByRole('button', { name: new RegExp(NAME) })).last().click()
    return { ctx, page }
  }
  const ok = r => r.fulfill({ json: FIXTURE })

  async function guided(theme, route, file, wait) {
    const { ctx, page } = await open('guided', theme, route)
    await page.waitForSelector('[data-testid="hub-rail"]')
    const skip = page.getByText('Skip tour', { exact: true })
    await skip.first().waitFor({ timeout: 5000 }).catch(() => {})
    if (await skip.count()) { await skip.first().click(); await page.waitForTimeout(500) }
    await page.locator('[data-testid="hub-rail-section-profiles"]').click()
    await page.waitForSelector('[data-testid="section-view-profiles"]').catch(async e => { await page.screenshot({ path: path.join(OUT, 'debug.png') }); throw e })
    await page.waitForSelector(wait)
    await page.waitForTimeout(600)
    // A shot never carries a toast: an error toast times out first (react-hot-toast, about 4 s).
    if (wait.includes('unavailable')) await page.waitForTimeout(7000)
    console.log(file, 'section view', await page.locator('[data-testid="section-view-profiles"]').count(), 'start card', await page.locator('[data-testid="hub-card-start"]').count())
    await page.screenshot({ path: path.join(OUT, file) })
    await ctx.close()
  }
  async function expert(theme, route, file) {
    const { ctx, page } = await open('expert', theme, route)
    await page.getByText('Time Series', { exact: true }).first().click()
    await page.getByText(NAME).first().waitFor()
    await page.waitForFunction(n => !document.body.innerText.includes('Unnamed Network'), NAME)
    await page.getByTestId('time-base-toggle').click().catch(async e => { await page.screenshot({ path: path.join(OUT, 'debug.png') }); throw e })
    await page.waitForSelector('[data-testid="time-base-traces"]')
    await page.waitForTimeout(800)
    await page.screenshot({ path: path.join(OUT, file) })
    await page.evaluate(() => { const b = document.querySelector('[data-testid="time-base-block"] .overflow-y-auto'); if (b) b.scrollTop = b.scrollHeight })
    await page.waitForTimeout(400)
    await page.screenshot({ path: path.join(OUT, file.replace('expert-', 'expert-traces-')) })
    await ctx.close()
  }
  await guided(THEME, ok, `guided-${THEME}.png`, '[data-testid="time-base-score"]')
  await expert(THEME, ok, `expert-${THEME}.png`)
  if (THEME === 'light') {
    await guided('light', r => new Promise(() => {}), 'guided-loading-light.png', '[data-testid="time-base-loading"]')
    await guided('light', r => r.fulfill({ status: 409, json: { detail: { error_kind: 'time_base_unreadable', message: 'The year is not a whole calendar year: a month is missing days.' } } }), 'guided-unavailable-light.png', '[data-state="unavailable"]')
  }
} finally { await browser.close() }
if (problems.length) { console.error(problems.join('\n')); process.exitCode = 1 }
