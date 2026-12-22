// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * Staged FMECA screenshot harness (gridspine-coherence 04 slice 2), adapted from fmea-unpriced-shots.mjs:
 * Needs the API on :8000 and Vite on :5173 (dev admin, scripts/dev-credentials.mjs).
 *
 * Usage: node scripts/staged-fmeca-shots.mjs [outDir]      env: BASE
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'gridspine-coherence-2026-12-22', 'shots', 'staged-fmeca'))
const PROJECT = 'Staged FMECA shots'
const TEMPLATE = 'eh_datacenter_staged'

// The panels' other states, made from the project's own payload: [name, mode, theme, change to the payload or a refusal].
const row = (d, year) => d.periods.find(r => r.period === year)
const noLoad = d => {
  const [first, second] = d.periods.map(r => r.period)
  Object.assign(row(d, first), { availability: null, lole_hours_per_year: null, spofs: null, truncated: null, capped: null })
  Object.assign(row(d, second), { spofs: [], capped: true })
  return d
}
const groups = d => ({ ...d, common_cause_not_applied: ['Group 1', 'Group 2'],
  common_cause_partial: [{ group: 'Gensets', out_of_service: ['genset_1'] }] })
const refused = { error_kind: 'fmeca_period_no_diagram', message: 'refused', periods: [
  { period: 2030, cause: 'supply', names: ['dc_mv'] }, { period: 2035, cause: null, names: [] }] }
const CASES = [
  ['periods', 'guided', 'light', d => d],
  ['periods', 'expert', 'light', d => d],
  ['periods', 'expert', 'dark', d => d],
  ...['guided', 'expert'].flatMap(mode => [
    ['no-load-not-established', mode, 'light', noLoad],
    ['groups', mode, 'light', groups],
    ['refused', mode, 'light', refused],
  ]),
]

const problems = []
const busy = []
const written = []
await fs.mkdir(OUT, { recursive: true })
const browser = await chromium.launch()
try {
  const owner = await browser.newContext()
  const login = await owner.newPage()
  const c = await devCredentials()
  await login.goto(`${BASE}/login`)
  await login.locator('#email').fill(c.email)
  await login.locator('#password').fill(c.password)
  await login.getByRole('button', { name: 'Sign in', exact: true }).click()
  await login.waitForURL(/\/projects/)
  const made = await login.evaluate(async ({ tid, name }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const list = await projectsApi.list().catch(() => [])
    if (list.some(p => p.name === name)) return 'exists'
    try { await projectsApi.createFromTemplate(tid, name); return 'made' } catch (e) { return `failed: ${e.message}` }
  }, { tid: TEMPLATE, name: PROJECT })
  if (made.startsWith('failed')) problems.push(`create: ${made}`)
  // Load it on the server before any shot tab opens, so no tab's save meets an empty network (409 toast).
  const loaded = await login.evaluate(async ({ name }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    try { await projectsApi.load(name); return 'ok' } catch (e) { return `failed: ${e.message}` }
  }, { name: PROJECT })
  if (loaded !== 'ok') problems.push(`load: ${loaded}`)
  const auth = await owner.storageState()
  await owner.close()

  for (const [name, mode, theme, change] of CASES) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: mode === 'expert' ? 2600 : 1400 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, theme, project }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
      // The shots only read: no autosave, so no save can race the project's load (409 toast, #1470).
      localStorage.setItem('network-diagram:autosave', 'false')
    }, { mode, theme, project: PROJECT })
    await ctx.route('**/api/results/fmeca', async r => {
      if (typeof change === 'object') return r.fulfill({ status: 422, json: { detail: change } })
      const res = await r.fetch()
      return r.fulfill({ response: res, json: change(await res.json()) })
    })
    const page = await ctx.newPage()
    page.setDefaultTimeout(15000)
    page.on('pageerror', e => problems.push(`${name}/${mode}/${theme}: page error: ${e.message}`))
    // A refused write is a failure. A refused read is printed only: study-chain/assumptions answers 409 network_busy
    // whenever another read holds the network's lock (gridspine-coherence 26), and none of these pictures shows it.
    page.on('response', r => {
      if (r.status() !== 409) return
      const line = `${name}/${mode}/${theme}: 409 on ${r.request().method()} ${r.url()}`
      if (r.request().method() === 'GET') busy.push(line); else problems.push(line)
    })
    try {
      await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
      const resume = page.getByRole('link', { name: /Resume project/ })
      if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
      await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(3000)
      await page.evaluate(async () => { const { showResultsTab } = await import('/src/layout/flowNavigation.ts'); showResultsTab('fmea') })
      const sec = page.getByTestId('fmeca-section')
      await (typeof change === 'object' ? sec.getByText(/In 2030, nothing/).first() : page.getByTestId('fmeca-periods')).waitFor(); await page.waitForTimeout(800)
      const shot = async (target, part) => {
        await target.scrollIntoViewIfNeeded()
        const file = path.join(OUT, `${part}-${name}-${mode}-${theme}.png`)
        await target.screenshot({ path: file }); written.push(file)
      }
      await shot(sec, 'fmeca')
      if (mode === 'expert') {
        // Its own picture: with the diagram open the section is too tall to read once scaled down.
        const rbd = page.getByRole('button', { name: /reliability block diagram/i })
        await rbd.click(); await page.waitForTimeout(400)
        await shot(rbd.locator('..'), 'rbd')
      }
    } catch (e) {
      problems.push(`${name}/${mode}/${theme}: ${e.message.split('\n')[0]}`)
      await page.screenshot({ path: path.join(OUT, `failed-${name}-${mode}-${theme}.png`) }).catch(() => {})
    }
    await ctx.close()
  }
} finally {
  await browser.close()
}
for (const w of written) console.log(w)
for (const b of busy) console.log(`refused read: ${b}`)
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
