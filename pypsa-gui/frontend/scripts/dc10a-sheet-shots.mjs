// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC 10a slice 2 screenshot harness: the control-settings sheet of the picked Intent comparison row, Guided and
 * Expert, on the real app. Mocked in the browser only: the comparison job (`GET .../intent-comparison`), the pick
 * (`GET /api/campus-electrical/<project>/control-settings`; `POST .../intent-comparison/choose` refused), the PSS/E
 * and PowerFactory listings (`GET .../psse`, `.../powerfactory`: one case of the same hour, the PSS/E one with the
 * same pick) and the campus state (a backend test run's results, `dips-restart-shots.state.json`, so the
 * campus results show). One consistent pick throughout: row A of job `job-1`.
 *
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs). Makes the
 * `eh_datacenter` project "DC sheet shots" when it is missing, with Grid code in its scope.
 *
 * States per mode: `1-intent-picked` (the intents A, B and C ticked as the job compared them, and the comparison
 * table: A picked, B flagged, the Picked line; the form between is cut out), `2-sheet-fresh`, `3-sheet-stale`,
 * `5-sheet-unknown` and `6-sheet-none` (the PSS/E case section with the sheet block), `7-pick-refused` (a pick of B
 * that the backend refuses with a 409). Expert adds `4-after-link` (after "Download the sheet with the PSS/E case ›":
 * the sheet block and Back to Intent comparison; the PowerFactory listing mocked as the same run) and
 * `8-sheet-stale-dark` (the out-of-date sheet in the dark theme).
 *
 * Usage: node scripts/dc10a-sheet-shots.mjs [outDir]      env: BASE
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'dc-template-review-2026-11-24', 'shots'))
const PROJECT = 'DC sheet shots'
const TEMPLATE = 'eh_datacenter'
const CAMPUS = JSON.parse(await fs.readFile(path.join(here, 'dips-restart-shots.state.json'), 'utf8'))

const JOB_ID = 'job-1'
const check = (name, state = 'ok') => ({ name, state, value: null, limit: null, note: '' })
const row = (intent, over) => ({
  intent, status: 'converged', outcome: 'pass', verdict: '', cost_eur: 1200000,
  assets: { 'store:bess': { value: 40, unit: 'MWh' }, q_ss: { value: 8, unit: 'Mvar' } },
  transformer_mva: 63, statcom_mvar: 8,
  checks: [check('escr'), check('smoothing'), check('gfm_tuning')],
  basis_note: 'one sizing loop per intent on the campus model', warnings: [],
  backup_autonomy_h: null, backup_energy_mwh: null, sheet_ok: true, sheet_flags: [], ...over,
})
const JOB = {
  job_id: JOB_ID, status: 'done', error: null, inputs: null,
  progress: { A: 'done', B: 'done', C: 'done' },
  rows: [
    row('A'),
    row('B', {
      outcome: 'fail', cost_eur: 1050000, checks: [check('escr'), check('smoothing'), check('gfm_tuning', 'fail')],
      sheet_ok: false,
      sheet_flags: ['Grid-forming damping could not be reached in the search', 'Smoothing filter cut-off below the oscillation band'],
    }),
    row('C', {
      status: 'not_converged', outcome: 'not_converged', verdict: 'the loop stopped before its sizes settled',
      cost_eur: 980000, sheet_ok: null, sheet_flags: null,
    }),
  ],
}
const NO_SHEET = {
  chosen: false, error: null, state: 'unknown', intent: null, outcome: null, sheet_ok: null, sheet_flag_count: null,
  chosen_at: null, job_id: null, status_counts: { set: 0, ok: 0, flagged: 0, 'not checked': 0, 'needs EMT': 0 }, files: [],
}
const sheet = state => (state === 'none' ? NO_SHEET : {
  chosen: true, error: null, state, intent: 'A', outcome: 'pass', sheet_ok: true, sheet_flag_count: 0,
  chosen_at: 1765000000, job_id: JOB_ID,
  status_counts: { set: 6, ok: 4, flagged: 0, 'not checked': 1, 'needs EMT': 5 },
  files: [{ name: 'control_settings.csv', size: 2100 }, { name: 'control_settings.json', size: 4300 }],
})
const RUN = { has_run: true, stale: false, run_at: '2026-12-01T09:30:00Z', skipped: null, error: null }
const psse = state => ({
  ...RUN,
  bundles: [{ name: 'psse_p0_h17', period: 0, hour: 17, size: 48000,
    files: ['case.raw', 'case.dyr', 'gfm_parameters.json', 'README.md', 'manifest.json'].map(n => ({ name: n, size: 9600 })) }],
  control_settings: sheet(state),
})
const POWERFACTORY = {
  ...RUN, has_powerfactory: true,
  bundles: [{ name: 'powerfactory_p0_h17', period: 0, hour: 17, size: 36000,
    files: ['case.dgs', 'README.md', 'manifest.json'].map(n => ({ name: n, size: 12000 })),
    not_written: 0, not_written_items: [], pending_verification: 1,
    pending_items: ['attribute names pending verification on first PowerFactory import'] }],
}
const REFUSAL = 'That comparison is no longer held: run the comparison again, then pick a row.'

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
    try { await projectsApi.createFromTemplate(tid, name, { dc_load: {} }); return 'made' } catch (e) { return `failed: ${e.message}` }
  }, { tid: TEMPLATE, name: PROJECT })
  if (made.startsWith('failed')) problems.push(`create: ${made}`)
  // The campus results show the PSS/E case only with Grid code & electrical design in scope (as dips-restart-shots).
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

  for (const [mode, theme] of [['expert', 'light'], ['guided', 'light'], ['expert', 'dark']]) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, theme, project }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
    }, { mode, theme, project: PROJECT })
    const page = await ctx.newPage()
    page.setDefaultTimeout(20000)
    page.on('pageerror', e => problems.push(`${mode}: page error: ${e.message}`))
    page.on('console', m => { if (m.type() === 'error') problems.push(`${mode}: console: ${m.text().slice(0, 200)}`) })

    let state = 'fresh'
    const enc = encodeURIComponent(PROJECT)
    const get = body => r => (r.request().method() === 'GET' ? r.fulfill({ json: body() }) : r.continue())
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}`, get(() => CAMPUS))
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}/psse`, get(() => psse(state)))
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}/control-settings`, get(() => sheet(state)))
    await page.route(u => u.pathname === `/api/projects/${enc}/intent-comparison`, get(() => JOB))
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}/powerfactory`, get(() => POWERFACTORY))
    await page.route(u => u.pathname === `/api/projects/${enc}/intent-comparison/choose`, r => (r.request().method() === 'POST'
      ? r.fulfill({ status: 409, json: { detail: REFUSAL } }) : r.continue()))

    const open = async () => {
      await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
      const resume = page.getByRole('link', { name: /Resume project/ })
      if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
      await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(2500)
    }
    const step = async (key, fn) => {
      try { await fn() } catch (e) {
        problems.push(`${mode}/${key}: ${e.message.split('\n')[0]}`)
        await page.screenshot({ path: path.join(OUT, `failed-dc10a-${key}-${mode}.png`) }).catch(() => {})
      }
    }
    const intent = () => page.locator('section[data-panel-section="intent-comparison"]').last()
    const psseBox = () => page.locator('section').filter({ has: page.getByRole('heading', { name: 'PSS/E case', exact: true }) }).last()
    const pfBox = () => page.locator('section').filter({ has: page.getByRole('heading', { name: 'PowerFactory case', exact: true }) }).last()
    const backPill = () => page.getByRole('button', { name: /^Back to/ }).first()
    // Clip to the union of `boxes` (scrolled into view, the window grown when needed); fixed overlays outside them
    // (chat dock, assistant button, a pill not asked for) are hidden for the shot only.
    const shot = async (key, boxes) => {
      await boxes[0].scrollIntoViewIfNeeded()
      const view = page.viewportSize()
      const tall = (await boxes[0].boundingBox())?.height ?? 0
      if (tall + 300 > view.height) { await page.setViewportSize({ ...view, height: Math.ceil(tall) + 300 }); await page.waitForTimeout(500); await boxes[0].scrollIntoViewIfNeeded() }
      await page.mouse.move(0, 0); await page.waitForTimeout(300)
      const handles = await Promise.all(boxes.map(b => b.elementHandle()))
      await page.evaluate(els => {
        const out = []
        for (const n of document.body.querySelectorAll('*')) {
          if (els.some(el => el.contains(n) || n.contains(el))) continue
          if ((getComputedStyle(n).position === 'fixed' || n.matches('[data-testid="companion-launcher"]')) && n.style.visibility !== 'hidden') { n.style.visibility = 'hidden'; out.push(n) }
        }
        window.__shotHidden = out
      }, handles)
      const rects = (await Promise.all(boxes.map(b => b.boundingBox()))).filter(Boolean)
      const pad = 8
      const x = Math.max(0, Math.min(...rects.map(r => r.x)) - pad), y = Math.max(0, Math.min(...rects.map(r => r.y)) - pad)
      const clip = { x, y, width: Math.max(...rects.map(r => r.x + r.width)) + pad - x, height: Math.max(...rects.map(r => r.y + r.height)) + pad - y }
      const file = path.join(OUT, `dc10a-${key}-${mode}.png`)
      await page.screenshot({ path: file, clip })
      await page.evaluate(() => { for (const n of window.__shotHidden ?? []) n.style.visibility = '' })
      if (page.viewportSize().height !== view.height) await page.setViewportSize(view)
      written.push(path.basename(file))
    }
    // Two clips of one section stacked, a dashed rule where the part between is cut out (the inputs form).
    const shotCut = async (key, top, bottom) => {
      const part = async boxes => {
        await boxes[0].scrollIntoViewIfNeeded(); await page.mouse.move(0, 0); await page.waitForTimeout(300)
        const rects = (await Promise.all(boxes.map(b => b.boundingBox()))).filter(Boolean)
        const x = Math.min(...rects.map(r => r.x)), y = Math.min(...rects.map(r => r.y))
        const clip = { x, y, width: Math.max(...rects.map(r => r.x + r.width)) - x, height: Math.max(...rects.map(r => r.y + r.height)) - y }
        return (await page.screenshot({ clip })).toString('base64')
      }
      const [a, b] = [await part(top), await part(bottom)]
      const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
      const sheetPage = await ctx.newPage()
      await sheetPage.setContent(`<body style="margin:0;background:${bg}"><div id="c" style="display:inline-block;padding:8px">
        <img src="data:image/png;base64,${a}" style="display:block">
        <div style="border-top:1px dashed #9aa3ad;margin:6px 0"></div>
        <img src="data:image/png;base64,${b}" style="display:block"></div></body>`)
      const file = path.join(OUT, `dc10a-${key}-${mode}.png`)
      await sheetPage.locator('#c').screenshot({ path: file })
      await sheetPage.close()
      written.push(path.basename(file))
    }
    // The ticks are the form's own state, not the job's: tick the intents the mocked job compared.
    const tickCompared = async () => {
      const group = page.getByRole('group', { name: 'Design intents' })
      for (const r of JOB.rows) {
        const box = group.getByRole('checkbox', { name: new RegExp(`^${r.intent}\\. `) })
        if (!(await box.isChecked())) await box.check()
      }
    }
    const showStudy = async () => {
      await page.evaluate(async () => {
        const { useUIStore } = await import('/src/store/uiStore.ts')
        useUIStore.getState().setSlidePanel('campusStudy')
      })
      await page.getByTestId('intent-pick-line').waitFor()
      await page.waitForTimeout(800)
    }
    const showResults = async () => {
      await page.evaluate(async () => { const { showResultsTab } = await import('/src/layout/flowNavigation.ts'); showResultsTab('grid_code') })
      await page.getByTestId('sheet-block').waitFor(); await page.waitForTimeout(800)
    }

    const sheetStates = [['2-sheet-fresh', 'fresh'], ['3-sheet-stale', 'stale'], ['5-sheet-unknown', 'unknown'], ['6-sheet-none', 'none']]
    const sheetShots = theme === 'dark' ? [['8-sheet-stale-dark', 'stale']] : sheetStates
    for (const [key, st] of sheetShots) {
      await step(key, async () => {
        state = st
        await open()
        await showResults()
        const marker = { stale: 'sheet-stale', unknown: 'sheet-unknown', none: 'sheet-none' }[st]
        if (marker) await page.getByTestId(marker).waitFor()
        await shot(key, [psseBox()])
      })
    }
    if (theme === 'dark') { await ctx.close(); continue }
    await step('1-intent-picked', async () => {
      state = 'fresh'
      await open()
      await showStudy()
      await tickCompared()
      if (await intent().getByText('Pick at least two intents.').count()) problems.push(`${mode}/1-intent-picked: still asks for two intents`)
      await page.waitForTimeout(500)
      await shotCut('1-intent-picked',
        [intent().locator('header'), page.getByRole('group', { name: 'Design intents' })],
        [page.getByTestId('intent-progress'), page.getByTestId('intent-table')])
    })
    await step('7-pick-refused', async () => {
      await page.getByTestId('intent-pick-btn-B').click()
      await page.getByTestId('intent-table').getByTestId('intent-error').waitFor()
      await shotCut('7-pick-refused',
        [intent().locator('header'), page.getByRole('group', { name: 'Design intents' })],
        [page.getByTestId('intent-progress'), page.getByTestId('intent-table')])
    })
    if (mode === 'expert') {
      await step('4-after-link', async () => {
        state = 'fresh'
        await open()
        await showStudy()
        await page.getByTestId('intent-pick-sheet-link').click()
        await page.getByTestId('sheet-block').waitFor()
        await backPill().waitFor()
        const label = await backPill().innerText()
        if (!/Intent comparison/.test(label)) problems.push(`${mode}/4-after-link: Back pill reads "${label}"`)
        await page.waitForTimeout(1200)
        await page.getByRole('button', { name: /Download PowerFactory case/ }).first().waitFor()
        await shot('4-after-link', [psseBox(), pfBox(), backPill()])
      })
    }
    await ctx.close()
  }
} finally {
  await browser.close()
}
console.log(`wrote ${written.length}: ${written.join(', ')}`)
if (problems.length) { console.log(problems.join('\n')); process.exitCode = 1 }
