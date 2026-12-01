// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * template-e2e 09 (a) screenshot harness: Guided section 9's "Calculation steps" field on the real app,
 * dark and light, clipped to the `hub-run` block: `<theme>-<state>.png`.
 *   field-recommended: the template's value with its note.
 *   field-hint:        2 steps, after the debounced preview, with the hint.
 *   field-no-hint:     the first of 9, 10, 12, 15, 20, 25, 30 where the hint is empty.
 *   field-invalid:     0, with the blocked line.
 *   field-running:     disabled while a study runs (GET /api/results/eh_study mocked as running).
 *   new-project-card:  the New project wizard's Mining Concentrator (staged growth) card.
 * Creates "Mining Concentrator 09a" from `eh_concentrator_staged` when missing. Then makes the `.small`
 * copies with scripts/coord/shots.sh.
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs).
 * Usage: node scripts/te09a-steps-shots.mjs [--out dir]   env: BASE, THEME (dark|light, default both)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.join(here, '..', '..', '..')
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const args = process.argv.slice(2)
const outAt = args.indexOf('--out')
const OUT = path.resolve(outAt >= 0 ? args[outAt + 1] : path.join(ROOT, '.scratch', 'template-e2e', 'shots', '09a'))
const THEMES = process.env.THEME ? [process.env.THEME] : ['dark', 'light']
const TEMPLATE = 'eh_concentrator_staged'
const PROJECT = 'Mining Concentrator 09a'
const CARD = 'Mining Concentrator (staged growth)'
const NO_HINT_TRIES = [9, 10, 12, 15, 20, 25, 30]
const STUDY = /\/api\/results\/eh_study$/
const MARGIN = 12

await fs.mkdir(OUT, { recursive: true })
const browser = await chromium.launch()
const problems = []
const shots = []
const notes = []

async function context(auth, theme) {
  const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1280, height: 1000 },
    deviceScaleFactor: 1, reducedMotion: 'reduce' })
  await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
  await ctx.addInitScript(({ project, theme }) => {
    localStorage.setItem('network-diagram:current-project', project)
    localStorage.setItem('network-diagram:ui-mode', 'guided')
    localStorage.setItem('network-diagram:ui-mode-explicit', '1')
    localStorage.setItem('network-diagram:theme', theme)
  }, { project: PROJECT, theme })
  const page = await ctx.newPage()
  page.setDefaultTimeout(30000)
  page.setDefaultNavigationTimeout(60000)
  page.on('pageerror', e => problems.push(`${theme}: page error: ${e.message}`))
  return { ctx, page }
}

async function open(auth, theme, before) {
  const { ctx, page } = await context(auth, theme)
  if (before) await before(ctx)
  await page.goto(`${BASE}/`, { timeout: 60000 })
  await page.waitForLoadState('networkidle', { timeout: 60000 })
  // The backend holds one live network: switch it to this project before the app reads it.
  await page.evaluate(async ({ url, name }) => {
    const { projectsApi } = await import(url)
    await projectsApi.activate(name)
  }, { url: '/src/api/projects.ts', name: PROJECT })
  await page.reload({ timeout: 60000 }); await page.waitForLoadState('networkidle', { timeout: 60000 })
  if (new URL(page.url()).pathname.startsWith('/projects')) {
    await page.getByText('Resume project').first().click()
    await page.waitForURL(u => !u.pathname.startsWith('/projects'), { timeout: 60000 })
    await page.waitForLoadState('networkidle', { timeout: 60000 })
  }
  await page.waitForTimeout(3000)   // the app's own project switch settles first
  return { ctx, page }
}

async function show(page, section) {
  const view = page.getByTestId(`section-view-${section}`)
  for (let attempt = 0; ; attempt++) {
    await page.evaluate(async (section) => {
      const { useUIStore } = await import('/src/store/uiStore.ts')
      useUIStore.getState().setUiMode('guided', { explicit: true })
      useUIStore.getState().setFieldDrawer(null)
      useUIStore.getState().setSlidePanel('hubDesign')
      useUIStore.getState().setActiveSection(section)
    }, section)
    await page.waitForLoadState('networkidle', { timeout: 60000 })
    await page.waitForTimeout(1500)
    if (await view.isVisible()) break
    if (attempt === 4) throw new Error(`section ${section} did not open`)
  }
  await page.getByTestId('hub-run-steps').waitFor({ timeout: 30000 })
  await page.getByTestId('hub-run').evaluate(n => n.scrollIntoView({ block: 'center' }))
  await page.waitForTimeout(500)
  return view
}

async function shoot(page, locator, file) {
  const box = await locator.boundingBox()
  const vp = page.viewportSize()
  const x = Math.max(0, box.x - MARGIN), y = Math.max(0, box.y - MARGIN)
  const clip = { x, y, width: Math.min(box.width + 2 * MARGIN, vp.width - x), height: Math.min(box.height + 2 * MARGIN, vp.height - y) }
  const out = path.join(OUT, file)
  await page.screenshot({ path: out, clip })
  shots.push(out)
  console.log(`shot ${file}`)
}

const text = async (page, id) => {
  const l = page.getByTestId(id)
  return (await l.count()) ? (await l.first().innerText()).trim() : null
}

async function setSteps(page, n) {
  await page.getByTestId('hub-run-steps').fill(String(n))
  await page.waitForTimeout(1500)   // the 400 ms debounce, then the two preview reads
  await page.waitForLoadState('networkidle', { timeout: 60000 }).catch(() => {})
  await page.waitForTimeout(300)
}

async function fieldShots(auth, theme) {
  const { ctx, page } = await open(auth, theme)
  try {
    await show(page, 'readiness')
    const run = page.getByTestId('hub-run')
    await page.waitForTimeout(1500)
    const value = await page.getByTestId('hub-run-steps').inputValue()
    const hint6 = await text(page, 'hub-run-steps-hint')
    notes.push(`${theme}: recommended value ${value}, note "${await text(page, 'hub-run-steps-note')}", hint "${hint6 || ''}"`)
    await shoot(page, run, `${theme}-field-recommended.png`)

    await setSteps(page, 2)
    const hint2 = await text(page, 'hub-run-steps-hint')
    notes.push(`${theme}: hint at 2 "${hint2 || ''}"`)
    if (!hint2) problems.push(`${theme}: no hint at 2`)
    await shoot(page, run, `${theme}-field-hint.png`)

    let gone = null
    for (const n of NO_HINT_TRIES) {
      await setSteps(page, n)
      const h = await text(page, 'hub-run-steps-hint')
      if (!h) { gone = n; break }
      notes.push(`${theme}: hint at ${n} "${h}"`)
    }
    notes.push(`${theme}: hint gone at ${gone}`)
    if (gone === null) problems.push(`${theme}: hint still shows at ${NO_HINT_TRIES.at(-1)}`)
    await shoot(page, run, `${theme}-field-no-hint.png`)

    await setSteps(page, 0)
    const blocked = await text(page, 'hub-run-blocked')
    notes.push(`${theme}: blocked at 0 "${blocked || ''}"`)
    if (blocked !== 'Calculation steps: a whole number from 1 to 120.') problems.push(`${theme}: blocked line "${blocked}"`)
    await shoot(page, run, `${theme}-field-invalid.png`)
  } finally { await ctx.close() }
}

async function runningShot(auth, theme) {
  const mock = ctx => ctx.route(u => STUDY.test(u.pathname), async r => {
    if (r.request().method() !== 'GET') return r.continue()
    const res = await r.fetch()
    const body = await res.json().catch(() => null)
    const json = body && typeof body === 'object' && res.ok() ? { ...body, status: 'running' } : { status: 'running' }
    return r.fulfill({ status: 200, contentType: 'application/json', json })
  })
  const { ctx, page } = await open(auth, theme, mock)
  try {
    await show(page, 'readiness')
    await page.getByTestId('hub-run-running').waitFor({ timeout: 30000 })
      .catch(() => problems.push(`${theme}: no running line under the mock`))
    const disabled = await page.getByTestId('hub-run-steps').isDisabled()
    notes.push(`${theme}: field disabled while running: ${disabled}`)
    if (!disabled) problems.push(`${theme}: field not disabled while running`)
    await shoot(page, page.getByTestId('hub-run'), `${theme}-field-running.png`)
  } finally { await ctx.close() }
}

async function cardShot(auth, theme) {
  const { ctx, page } = await context(auth, theme)
  try {
    await page.goto(`${BASE}/projects`, { timeout: 60000 })
    await page.waitForLoadState('networkidle', { timeout: 60000 })
    await page.getByRole('button', { name: /Bundled starter networks/ }).first().click()
    await page.getByTestId('new-project-wizard').waitFor({ timeout: 30000 })
    const card = page.getByRole('dialog').locator('button').filter({ hasText: CARD }).first()
    await card.scrollIntoViewIfNeeded()
    await page.waitForTimeout(600)
    const t = await card.innerText()
    if (!t.includes('Planned on an hourly window of 1,030 h per period, weighted to the full year, so the shed\'s stock carries across shipments.'))
      problems.push(`${theme}: card text lacks the new sentence`)
    await shoot(page, card, `${theme}-new-project-card.png`)
  } finally { await ctx.close() }
}

try {
  const owner = await browser.newContext()
  const login = await owner.newPage()
  await login.goto(BASE, { timeout: 60000 })
  const c = devCredentials()
  await login.locator('#email').fill(c.email)
  await login.locator('#password').fill(c.password)
  await login.getByRole('button', { name: 'Sign in', exact: true }).click()
  await login.waitForURL(/\/projects/, { timeout: 60000 })
  const auth = await owner.storageState()
  const made = await login.evaluate(async ({ t, name }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const have = (await projectsApi.list()).map(p => p.name ?? p)
    if (have.includes(name)) return false
    await projectsApi.createFromTemplate(t, name)
    return true
  }, { t: TEMPLATE, name: PROJECT })
  console.log(made ? `created ${PROJECT}` : `${PROJECT} exists`)
  await owner.close()
  for (const theme of THEMES) {
    for (const [name, fn] of [['field', fieldShots], ['running', runningShot], ['card', cardShot]]) {
      try { await fn(auth, theme) } catch (e) { problems.push(`${theme}-${name}: ${String(e).split('\n')[0]}`) }
    }
  }
} finally {
  await browser.close()
}
let small = []
if (shots.length) {
  try { small = execFileSync('bash', [path.join(ROOT, 'scripts', 'coord', 'shots.sh'), ...shots], { encoding: 'utf8' }).trim().split('\n') }
  catch (e) { problems.push(`shots.sh: ${String(e.message).split('\n')[0]}`) }
}
for (const n of notes) console.log(n)
for (const f of small) console.log(`small: ${f}`)
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
console.log(`shots in ${OUT}`)
