// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC study chain 26 PR3 screenshot harness: Expert's Solver settings › Network › Reliability sub-block
 * "Normal and emergency events", on the real app. It opens the block through the "Cover the loss of a unit"
 * card's settings link (as scripts/dc-scuc-shots.mjs), with the solver config and the project's common-cause
 * groups from route mocks, so the project never changes (the shots never press Save).
 *
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs). Makes the
 * `eh_datacenter` project "DC SCUC shots" when it is missing.
 *
 * Shots: events-empty, events-two-rows, events-refusal, events-two-rows-dark.
 *
 * DC 26 PR4 adds the Results › Summary card "Normal and emergency events", from a mocked
 * GET /api/results/contingency_dispatch built on the reader's real output (src/test/fixtures/contingencyDispatch.json):
 * card-readable (a covered row and a shortfall row), card-readable-dark, card-null-figures, card-unreadable,
 * card-read-error and card-out-of-date.
 *
 * Usage: node scripts/dc-contingency-shots.mjs [outDir]      env: BASE, ONLY (one shot name)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'dc-template-study-chain', 'shots', '26-pr3'))
const PROJECT = 'DC SCUC shots'
const TEMPLATE = 'eh_datacenter'

const LOSSES = [
  ...Array.from({ length: 5 }, (_, i) => ({ kind: 'Unit', name: `GT ${i + 1}` })),
  { kind: 'Battery', name: 'BESS A' },
  { kind: 'Grid link', name: 'Grid import' },
]
const SINGLE = [{ window: null, snapshots: 168, rows: 1176, build_s: 0.42, solve_s: 12.3 }]
const ROLLING = [
  { window: 0, snapshots: 30, rows: 210, build_s: 0.11, solve_s: 3.4 },
  { window: 1, snapshots: 30, rows: 210, build_s: 0.12, solve_s: null },
  { window: 2, snapshots: 30, rows: 210, build_s: 0.1, solve_s: 2.9 },
]
const scuc = (o = {}) => ({
  title: 'Cover the loss of a unit', on: true, response_min: 10, losses: LOSSES, windows: SINGLE,
  rows: 1176, build_s: 0.42, solve_s: 12.3, ...o,
})
const FIXTURE = JSON.parse(await fs.readFile(path.join(here, '..', 'src', 'test', 'fixtures', 'contingencyDispatch.json'), 'utf8'))
const EVENT = FIXTURE.events[0]
const READABLE = {
  ...FIXTURE,
  normal_cost: 32_740_500, emergency_cost: 1_191_000, total: 33_931_500, objective: 33_931_500,
  expected_shortfall_mwh_per_yr: 4.6, availability: 0.99995,
  critical_loads: ['it_load_a', 'it_load_b'], critical_loads_total: 2,
  events: [
    { ...EVENT, cost: 39_400, outaged: [{ kind: 'Grid link', name: 'grid_import' }] },
    { ...EVENT, name: 'gas_supply_loss', kind: 'fuel_interruption', kind_label: 'Fuel interruption',
      frequency_per_year: 0.2, duration_h: 24, weight: 0.2 * 24 / 8760, cost: 1_151_600, covered: false,
      served_share: 0.98, expected_shortfall_mwh_per_yr: 4.6,
      outaged: Array.from({ length: 5 }, (_, i) => ({ kind: 'Unit', name: `GT ${i + 1}` })), outaged_total: 5 },
  ],
  not_modelled: [
    { ...FIXTURE.not_modelled[0], names: ['hot_water_tank'], total: 1 },
    { ...FIXTURE.not_modelled[1], names: ['hv_transformer', 'chiller_feed'], total: 2 },
  ],
}
const NULLS = {
  ...READABLE, normal_cost: null, emergency_cost: null, total: null, availability: null, voll: null,
  expected_shortfall_mwh_per_yr: null,
  events: [{ ...READABLE.events[0], cost: null, covered: null, weight: null, expected_shortfall_mwh_per_yr: null }],
  disclosures: { ...READABLE.disclosures, coverage: null },
  scope: { ...READABLE.scope, coverage: null },
}
const UNREADABLE = { title: FIXTURE.title, on: true, readable: false, message: "This run's event record cannot be read. Run again to rebuild it." }
const STATUS = { running: false, status: 'ok', condition: 'optimal', objective: 1_402_000, solve_time: 14.2, dispatch: 'fresh' }
const COST = { total: 2_900_000, capex: 1_600_000, opex: 1_300_000, fom: 0, capex_expansion: 0, capex_lifetime: 0, capex_expansion_lifetime: 0, by_period: [] }
const EMISSIONS = { total_tCO2: 812, caps: [], by_period: [] }
const GENS = Array.from({ length: 7 }, (_, i) => ({ name: `GT ${i + 1}`, bus: 'DC bus', carrier: 'gas', p_nom: 50, p_nom_extendable: false }))
const STORES = [{ name: 'BESS A', bus: 'DC bus', carrier: 'battery', p_nom: 40, max_hours: 2 }]
const LINKS = [{ name: 'Grid import', bus0: 'Grid bus', bus1: 'DC bus', carrier: 'AC', p_nom: 100, eh_role: 'grid_import' }]

const TWO = [
  { kind: 'grid_loss', frequency_per_year: 1, duration_h: 8 },
  { kind: 'common_cause', group: 'Cooling plant', name: 'Cooling loss' },
]
const GROUPS = { version: 1, groups: [{ name: 'Cooling plant', kind: 'cooling', members: ['Chiller A', 'Chiller B'], beta: 0.1 }], kinds: [], max_groups: 20, candidates: [], unknown_members: {}, saved: true }
const BASE_CFG = { scuc: true, scuc_contingencies: [], scuc_response_min: 10 }
const SHOTS = {
  'events-empty': { config: { ...BASE_CFG, contingency_scenarios: [] } },
  'events-two-rows': { config: { ...BASE_CFG, contingency_scenarios: TWO } },
  'events-refusal': { config: { ...BASE_CFG, contingency_scenarios: TWO }, refuse: true },
  'events-two-rows-dark': { config: { ...BASE_CFG, contingency_scenarios: TWO }, theme: 'dark' },
  'card-readable': { card: READABLE },
  'card-readable-dark': { card: READABLE, theme: 'dark' },
  'card-null-figures': { card: NULLS },
  'card-unreadable': { card: UNREADABLE },
  'card-read-error': { card: 'error' },
  'card-out-of-date': { card: READABLE, outOfDate: true },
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
    try { await projectsApi.createFromTemplate(tid, name, { dc_load: {} }); return 'made' } catch (e) { return `failed: ${e.message}` }
  }, { tid: TEMPLATE, name: PROJECT })
  if (made.startsWith('failed')) problems.push(`create: ${made}`)
  const auth = await owner.storageState()
  await owner.close()

  for (const [name, s] of Object.entries(SHOTS).filter(([k]) => !process.env.ONLY || k === process.env.ONLY)) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, project, theme }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
    }, { mode: 'expert', project: PROJECT, theme: s.theme || 'light' })
    const page = await ctx.newPage()
    page.setDefaultTimeout(30000)
    page.on('pageerror', e => problems.push(`${name}: page error: ${e.message}`))
    // Every other results reader answers out of date in that state, so no plain 204 clears the flag.
    if (s.outOfDate) {
      // Every other results reader answers out of date in that state, so no plain 204 clears the flag.
      const OOD = { status: 204, headers: { 'X-Results-State': 'out_of_date' }, body: '' }
      const own = ['/api/results/scuc', '/api/results/contingency_dispatch', '/api/results/cost_breakdown', '/api/results/emissions']
      await page.route(u => u.pathname.startsWith('/api/results/') && !own.includes(u.pathname), r => r.fulfill(OOD))
      // The flow says the optimisation is older than the inputs (`results.freshness_by_kind`).
      await page.route(u => /^\/api\/projects\/[^/]+\/flow$/.test(u.pathname), async r => {
        const res = await r.fetch(); const flow = await res.json()
        flow.deferred = false
        flow.run_request = { ...(flow.run_request || {}), optimisation: true }
        const sec = (flow.sections || []).find(x => x.section === 'results')
        if (sec) sec.freshness_by_kind = { ...(sec.freshness_by_kind || {}), optimisation: 'stale' }
        await r.fulfill({ response: res, json: flow })
      })
    }
    if (s.card) {
      await page.route(u => u.pathname === '/api/results/contingency_dispatch', r => s.card === 'error'
        ? r.fulfill({ status: 500, json: { detail: 'mock' } })
        : r.fulfill({ json: s.card, headers: s.outOfDate ? { 'X-Results-State': 'out_of_date' } : {} }))
    }
    await page.route(u => u.pathname === '/api/results/scuc', r => r.fulfill({ json: scuc() }))
    // Summary reads its cards from one bound view (A5.2 S6a); with no solve on the project it would say "No results yet".
    if (s.card) {
      await page.route(u => u.pathname === '/api/results/displayed/summary', r => r.fulfill({
        json: { data: { statistics: [], cost_breakdown: COST, emissions: EMISSIONS }, binding: {} },
        headers: s.outOfDate ? { 'X-Results-State': 'out_of_date' } : {},
      }))
    }
    await page.route(u => u.pathname === '/api/simulation/status', r => r.fulfill({ json: STATUS }))
    // Cost and emissions answer even out of date: with every reader withheld, Summary shows only the shared
    // out-of-date block and never reaches the card, so this state is a mock the real app does not produce.
    await page.route(u => u.pathname === '/api/results/cost_breakdown', r => r.fulfill({ json: COST }))
    await page.route(u => u.pathname === '/api/results/emissions', r => r.fulfill({ json: EMISSIONS }))
    await page.route(u => u.pathname === '/api/results/fmeca/common_cause', r => r.fulfill({ json: GROUPS }))
    if (s.config) {
      await page.route(u => u.pathname === '/api/network/generators', r => r.request().method() === 'GET' ? r.fulfill({ json: GENS }) : r.fallback())
      await page.route(u => u.pathname === '/api/network/storage_units', r => r.request().method() === 'GET' ? r.fulfill({ json: STORES }) : r.fallback())
      await page.route(u => u.pathname === '/api/network/links', r => r.request().method() === 'GET' ? r.fulfill({ json: LINKS }) : r.fallback())
      await page.route(u => u.pathname === '/api/simulation/solver_config', async r => {
        if (r.request().method() !== 'GET') return r.abort()  // never save
        const res = await r.fetch(); const cfg = await res.json()
        await r.fulfill({ response: res, json: { ...cfg, ...s.config } })
      })
    }
    await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
    const resume = page.getByText('Resume project')
    await resume.first().waitFor()
    await resume.first().click()
    await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle')
    await page.waitForTimeout(3000)
    await page.evaluate(async () => {
      const { useUIStore } = await import('/src/store/uiStore.ts')
      useUIStore.getState().setSlidePanel('results')
    })
    const card = page.getByTestId('summary-scuc')
    try {
      await card.waitFor()
      await card.evaluate(el => el.scrollIntoView({ block: 'center' }))
      await page.getByText('Refusing to overwrite').waitFor({ state: 'detached', timeout: 20000 }).catch(() => {})
      await page.waitForTimeout(300)
      const file = path.join(OUT, `${name}.png`)
      if (s.card) {
        const own = page.getByTestId('summary-contingency')
        await own.waitFor()
        if (s.outOfDate) await page.getByTestId('contingency-out-of-date').waitFor()
        await own.evaluate(el => el.scrollIntoView({ block: 'center' }))
        await page.waitForTimeout(500)
        await own.screenshot({ path: file })
      } else {
        await page.getByTestId('scuc-open-settings').click()
        const block = page.locator('#solver-contingency')
        await block.waitFor()
        await block.evaluate(el => el.scrollIntoView({ block: 'center' }))
        await page.waitForTimeout(800)
        if (s.refuse) {
          await block.getByTestId('solver-contingency-frequency_per_year').first().fill('0')
          await block.getByRole('alert').waitFor()
        }
        await page.waitForTimeout(200)
        await block.screenshot({ path: file })
      }
      written.push(file)
    } catch (e) {
      problems.push(`${name}: ${e.message.split('\n')[0]}`)
      if (process.env.DEBUG_SHOT) await page.screenshot({ path: path.join(OUT, `debug-${name}.png`) })
    }
    await page.unrouteAll({ behavior: 'ignoreErrors' })
    await ctx.close()
  }
} finally {
  await browser.close()
}
console.log(written.join('\n'))
if (problems.length) { console.error(problems.join('\n')); process.exitCode = 1 }
