// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * Package G, G2 screenshot harness: the load kind in the PSS/E case and in the Campus file form, on the real app.
 * Mocked in the browser only: the campus state (`GET /api/campus-electrical/<project>`, a backend test run's results
 * with a small campus file) and the PSS/E listing (`GET .../psse`). The assignment notes are gridspine's own text.
 *
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs). Makes the
 * `eh_datacenter` project "Load kind shots" when it is missing, with Grid code in its scope.
 *
 * Usage: node scripts/g2-load-kinds-shots.mjs <outDir>      env: BASE
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
if (!process.argv[2]) throw new Error('usage: node scripts/g2-load-kinds-shots.mjs <outDir>')
const OUT = path.resolve(process.argv[2])
const PROJECT = 'Load kind shots'
const CAMPUS = JSON.parse(await fs.readFile(path.join(here, 'dips-restart-shots.state.json'), 'utf8'))

const NONE = 'static in the .raw, no dynamic model; how it rides through a voltage dip is not represented'
const FEL = "Fel 0.90 (assumed) is the source's share of a whole data centre, its cooling fans being the other 0.10; a campus that states cooling as a load of its own counts part of it twice"
const row = (unit_id, load_kind, kind_source, note, more = {}) => ({ unit_id, kind: 'load', records: '', status: 'missing', note: `load kind ${note}: ${NONE}`, load_kind, kind_source, ...more })
const IT = { ...row('IT_HALL', 'it', 'template', ''), status: 'pending', assumed_fel: 0.9,
  note: `DC load model (constant-power electronic share): parameters by name in dc_load_models.csv, record pending (no public layout); the load is static in the .raw; ${FEL}` }
const GRID = { unit_id: 'GRID', kind: 'grid', records: 'GENCLS', status: 'modelled', note: 'infinite bus' }
const ASKED = row('WORKSHOP', null, null, 'not stated')
const MIXED = [GRID, IT, row('ELECTROLYSER', 'electrolysis', 'site_facts', 'electrolysis'), ASKED]
const THREE = [GRID, IT, ASKED, row('OFFICE_BLOCK', null, 'user', 'left open by the user'),
  row('CHILLERS', null, 'template', "not used, the campus file's template says it and the site's facts say cooling", { contradicts: { campus_file: 'it', site_facts: 'cooling' } })]
const OLD = [GRID, IT, { ...IT, unit_id: 'CHILLERS' }].map(({ load_kind: _k, assumed_fel: _f, ...r }) => (r.kind === 'load'
  ? { ...r, kind_source: 'not_recorded', note: r.note.replace(`; ${FEL}`, '') } : r))
const psse = (assignment, known) => ({
  has_run: true, stale: false, run_at: '2026-12-22T09:30:00Z', skipped: null, error: null,
  bundles: [{ name: 'site_p0_h17', period: 0, hour: 17, size: 48000, assignment, load_kinds_known: known,
    files: ['site.raw', 'site.dyr', 'model_assignment.csv', 'README.md', 'manifest.json'].map(name => ({ name, size: 9600 })) }],
  control_settings: { chosen: false, error: null, state: 'unknown', intent: null, outcome: null, sheet_ok: null, sheet_flag_count: null,
    chosen_at: null, job_id: null, status_counts: { set: 0, ok: 0, flagged: 0, 'not checked': 0, 'needs EMT': 0 }, files: [] },
})
const unit = (id, name, mw, kind) => `    ${id}:\n      kind: load\n      bus: MV\n      pypsa_name: ${name}\n      p_mw: {value: ${mw}, source: assumed}\n      pf: {value: 0.98, source: assumed}\n${kind ? `      load_kind: ${kind}\n` : ''}`
const FORM = `campus:\n  units:\n${unit('IT_HALL', 'it_load', 37.5, '{value: it, source: template}')}${unit('WORKSHOP', 'workshop', 1.6)}`
const MOVED = `campus:\n  units:\n${unit('CHILLERS', 'cooling', 14, '{value: it, source: template}')}`
const KINDS = { it_load: 'it', cooling: 'cooling' }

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
  await login.evaluate(async name => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const { getFlowScope, putFlowScope } = await import('/src/api/flow.ts')
    if (!(await projectsApi.list()).some(p => p.name === name)) await projectsApi.createFromTemplate('eh_datacenter', name, { dc_load: {} })
    const { scope } = await getFlowScope(name)
    const grid = scope.options.grid ?? []
    if (scope.groups.includes('grid') && grid.includes('grid_code')) return
    await putFlowScope(name, { ...scope, groups: [...scope.groups.filter(g => g !== 'grid'), 'grid'], options: { ...scope.options, grid: [...grid, 'grid_code'] } })
  }, PROJECT)
  const auth = await owner.storageState()
  await owner.close()

  const session = async (mode, theme) => {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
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
    const now = { campus: FORM, psse: psse(MIXED, true) }
    const enc = encodeURIComponent(PROJECT)
    const get = body => r => (r.request().method() === 'GET' ? r.fulfill({ json: body() }) : r.continue())
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}`, get(() => ({ ...CAMPUS, campus_yaml: now.campus, site_load_kinds: KINDS, skipped: [] })))
    await page.route(u => u.pathname === `/api/campus-electrical/${enc}/psse`, get(() => now.psse))
    const open = async () => {
      await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
      const resume = page.getByRole('link', { name: /Resume project/ })
      await resume.first().waitFor({ timeout: 8000 }).catch(() => {})  // absent when the project is already open
      if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
      await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(1500)
    }
    const shot = async (key, box) => {
      await box.scrollIntoViewIfNeeded(); await page.mouse.move(0, 0); await page.waitForTimeout(400)
      const file = `${key}-${mode}${theme === 'dark' ? '-dark' : ''}.png`
      await page.getByRole('button', { name: /^Back to/ }).evaluateAll(els => els.forEach(e => { (e.closest('.fixed') ?? e).style.visibility = 'hidden' }))
      await box.screenshot({ path: path.join(OUT, file) }); written.push(file)
    }
    const step = async (key, fn) => {
      try { await open(); await fn() } catch (e) {
        problems.push(`${mode}/${theme}/${key}: ${e.message.split('\n')[0]}`)
        await page.screenshot({ path: path.join(OUT, `failed-${key}-${mode}-${theme}.png`) }).catch(() => {})
      }
    }
    const results = (key, listing) => step(key, async () => {
      now.psse = listing
      await page.evaluate(async () => { const { showResultsTab } = await import('/src/layout/flowNavigation.ts'); showResultsTab('grid_code') })
      const box = page.locator('section').filter({ has: page.getByRole('heading', { name: 'PSS/E case', exact: true }) }).last()
      await box.getByTestId('model-assignment-key').first().waitFor({ state: 'attached' })
      for (const d of await box.locator('details:not([open]) > summary').all()) await d.click()
      await shot(key, box)
    })
    const form = (key, text) => step(key, async () => {
      now.campus = text
      await page.evaluate(async () => { const { openCampusFile } = await import('/src/pages/CampusIslandSection.tsx'); openCampusFile() })
      await page.getByLabel('Load kind').first().waitFor()
      await shot(key, page.locator('section[data-panel-section="campus_file"]').last())
    })
    if (theme === 'light') {
      await results('1-mixed', psse(MIXED, true))
      await results('2-older-run', psse(OLD, false))
      await results('3-three-cases', psse(THREE, true))
      await form('4-form', FORM)
      await form('5-form-moved', MOVED)
    } else {
      await results('1-mixed', psse(MIXED, true))
      await form('5-form-moved', MOVED)
    }
    await ctx.close()
  }
  await Promise.all([session('expert', 'light'), session('guided', 'light'), session('expert', 'dark')])
} finally {
  await browser.close()
}
console.log(`wrote ${written.length}: ${written.join(', ')}`)
if (problems.length) { console.log(problems.join('\n')); process.exitCode = 1 }
