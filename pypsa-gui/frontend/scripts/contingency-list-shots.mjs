// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * Grid-compliance 35 screenshot harness, on the real app (pattern of background-harmonics-shots.mjs): the
 * "TSO contingency list" row at the end of Connection limits, Expert, light and dark. Guided renders no
 * Connection limits row (its Site card shows the scorecard; the drawer passes `only`), so there is no Guided
 * shot: that gap is issue 37. Mocked: the campus state GET and `.../contingency-list` (GET/PUT/DELETE).
 *
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs).
 *
 * Files: gc35-<mode>-<theme>-<state>.png (Guided also gc35-guided-<theme>-<state>-site.png for the Site card line); states `none`, `unmatched`, `out-of-date`, `refusal`, `unreadable`.
 *
 * Usage: node scripts/contingency-list-shots.mjs [outDir]      env: BASE, MODES (default expert)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'grid-compliance', 'shots'))
const PROJECT = 'Contingency list shots'
const TEMPLATE = 'eh_concentrator_staged'
const STATE = JSON.parse(await fs.readFile(path.join(here, 'dips-restart-shots.state.json'), 'utf8'))

const NOTE = 'Out of date: the TSO contingency list changed after the campus run. Run the campus study again to see the result.'
const un = (line, element, text) => ({ contingency_id: `C${line}`, line, element, reason: 'r', reason_text: text })
const STORED = { has_list: true, filename: 'tso_n1_2026.con', format: 'con', uploaded_at: '2026-12-04T10:00:00+00:00',
  report: { matched: 41, excluded: [], unmatched: [
    un(14, 'BRANCH 12 15', 'the campus has no branch between these buses'),
    un(22, 'BRANCH 3 9', 'the campus has no branch between these buses'),
    un(23, 'SWSHUNT 4', 'this element type is not screened yet'),
    un(31, 'BRANCH 7 2', 'the campus has no branch between these buses'),
    un(40, 'BRANCH 8 8', 'the campus has no branch between these buses'),
    un(52, 'BRANCH 1 6', 'the campus has no branch between these buses'),
    un(60, 'TRIP 5', 'this element type is not screened yet')] } }
const ROWS = {
  none: { list: { has_list: false } },
  unmatched: { list: STORED },
  'out-of-date': { list: { ...STORED, out_of_date_note: NOTE } },
  refusal: { list: { has_list: false }, putError: { status: 422, json: { detail: { error_kind: 'campus_contingency_list_invalid',
    message: 'Label map: it does not match this .con. Upload the .conmap.csv written with this .con.', field: 'conmap' } } } },
  unreadable: { list: null, getError: { status: 409, json: { detail: { error_kind: 'campus_contingency_list_unreadable',
    message: 'The stored TSO contingency list is damaged and cannot be read. Remove it and upload the list again.', field: 'file' } } } },
}

await fs.mkdir(OUT, { recursive: true })
const browser = await chromium.launch()
const problems = [], written = []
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
  const made = await login.evaluate(async ({ tid, name }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const list = await projectsApi.list().catch(() => [])
    if (list.some(p => p.name === name)) return 'exists'
    try { await projectsApi.createFromTemplate(tid, name); return 'made' } catch (e) { return `failed: ${e.message}` }
  }, { tid: TEMPLATE, name: PROJECT })
  if (made.startsWith('failed')) problems.push(`create: ${made}`)
  const scoped = await login.evaluate(async ({ name }) => {
    const { getFlowScope, putFlowScope } = await import('/src/api/flow.ts')
    const { scope } = await getFlowScope(name)
    const grid = scope.options.grid ?? []
    if (scope.groups.includes('grid') && grid.includes('grid_code')) return 'in scope'
    try {
      await putFlowScope(name, { ...scope, groups: [...scope.groups.filter(g => g !== 'grid'), 'grid'],
        options: { ...scope.options, grid: [...grid, 'grid_code'] } })
      return 'added'
    } catch (e) { return `failed: ${e.message}` }
  }, { name: PROJECT })
  if (scoped.startsWith('failed')) problems.push(`scope: ${scoped}`)
  const auth = await owner.storageState()
  await owner.close()

  for (const mode of (process.env.MODES || 'expert').split(',')) for (const theme of ['light', 'dark']) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, project, theme }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
    }, { mode, project: PROJECT, theme })
    const page = await ctx.newPage()
    page.setDefaultTimeout(15000)
    page.on('pageerror', e => problems.push(`${mode}/${theme}: page error: ${e.message}`))
    let rowNow = ROWS.none
    const statePath = `/api/campus-electrical/${encodeURIComponent(PROJECT)}`
    await page.route(u => u.pathname === statePath, r => (r.request().method() === 'GET'
      ? r.fulfill({ json: { ...STATE, stale: false } }) : r.continue()))
    await page.route(u => u.pathname === `${statePath}/contingency-list`, r => {
      const m = r.request().method()
      if (m === 'PUT' && rowNow.putError) return r.fulfill(rowNow.putError)
      if (m === 'GET') return r.fulfill(rowNow.getError ?? { json: rowNow.list })
      return r.fulfill({ json: { has_list: false } })
    })
    await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
    const resume = page.getByRole('link', { name: /Resume project/ })
    if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
    await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(3000)
    const rowLoc = () => page.getByTestId('connection-limit-contingency_list')
    for (const [key, def] of Object.entries(ROWS)) {
      if (mode === 'guided' && key === 'unreadable') continue // the Site line hides itself when the read fails, as the harmonics line does
      try {
        rowNow = def
        await page.reload(); await page.waitForLoadState('networkidle'); await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(2500)
        if (mode === 'guided') {
          const line = page.getByTestId('hub-site-contingency-list')
          await page.evaluate(async () => { const { useHubDesignStore } = await import('/src/pages/hubDesign/hubDesignStore.ts'); useHubDesignStore.getState().setStep('site') })
          await line.waitFor({ timeout: 60000 }); await line.scrollIntoViewIfNeeded()
          const siteFile = path.join(OUT, `gc35-${mode}-${theme}-${key}-site.png`)
          await line.screenshot({ path: siteFile }); written.push(path.basename(siteFile))
          await page.getByTestId('hub-site-contingency-list-edit').click()
        } else {
          await page.evaluate(async () => { const nav = await import('/src/layout/flowNavigation.ts'); nav.openFlowTarget(nav.FAULT_LEVEL_TARGET) })
        }
        await rowLoc().waitFor(); await page.waitForTimeout(800)
        if (def.putError) {
          await page.getByTestId('contingency-file').setInputFiles({ name: 'tso_n1_2026.con', mimeType: 'text/plain', buffer: Buffer.from('x') })
          await page.getByRole('button', { name: 'Upload the list' }).click()
          await page.getByTestId('contingency-upload-error').waitFor()
        }
        const box = rowLoc()
        await box.scrollIntoViewIfNeeded()
        await box.evaluate(el => { window.__hid = []
          for (const n of document.body.querySelectorAll('*')) {
            if (el.contains(n) || n.contains(el)) continue
            if ((getComputedStyle(n).position === 'fixed' || n.matches('[data-testid="companion-launcher"]')) && n.style.visibility !== 'hidden') { n.style.visibility = 'hidden'; window.__hid.push(n) } } })
        const file = path.join(OUT, `gc35-${mode}-${theme}-${key}.png`)
        await box.screenshot({ path: file })
        await page.evaluate(() => { for (const n of window.__hid ?? []) n.style.visibility = '' })
        written.push(path.basename(file))
      } catch (e) {
        problems.push(`${mode}/${theme}/${key}: ${e.message.split('\n')[0]}`)
        await page.screenshot({ path: path.join(OUT, `failed-${mode}-${theme}-${key}.png`) }).catch(() => {})
      }
    }
    await ctx.close()
  }
} finally { await browser.close() }
console.log(written.join('\n')); if (problems.length) { console.log('PROBLEMS:\n' + problems.join('\n')); process.exitCode = 1 }
