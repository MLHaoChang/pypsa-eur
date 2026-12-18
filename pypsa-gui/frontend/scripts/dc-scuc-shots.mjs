// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC study chain 22 PR B screenshot harness: Results › Summary's "Cover the loss of a unit" card, Guided and
 * Expert, and Expert's Solver settings › Network › Reliability sub-block, on the real app. `/results/scuc`, the
 * Summary's own result routes, the network lists the picker reads and the solver config answer from route
 * mocks, so the project never changes and no solve runs (the settings shots never press Save).
 *
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs). Makes the
 * `eh_datacenter` project "DC SCUC shots" when it is missing.
 *
 * Shots: card-expert-folded, card-expert-empty, card-expert-rolling, card-guided,
 * (No out-of-date shot: after an input edit Summary shows only its shared out-of-date block, so the card is
 * not rendered.) settings-on, settings-off, settings-picked, link-back (after "Reliability settings ›" from the Expert card).
 *
 * Usage: node scripts/dc-scuc-shots.mjs [outDir]      env: BASE, ONLY (one shot name)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'dc-template-study-chain', 'shots', '22b'))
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
const STATUS = { running: false, status: 'ok', condition: 'optimal', objective: 1_402_000, solve_time: 14.2, dispatch: 'fresh' }
const COST = { total: 2_900_000, capex: 1_600_000, opex: 1_300_000, fom: 0, capex_expansion: 0, capex_lifetime: 0, capex_expansion_lifetime: 0, by_period: [] }
const EMISSIONS = { total_tCO2: 812, caps: [], by_period: [] }
const GENS = Array.from({ length: 7 }, (_, i) => ({ name: `GT ${i + 1}`, bus: 'DC bus', carrier: 'gas', p_nom: 50, p_nom_extendable: false }))
const STORES = [{ name: 'BESS A', bus: 'DC bus', carrier: 'battery', p_nom: 40, max_hours: 2 }]
const LINKS = [{ name: 'Grid import', bus0: 'Grid bus', bus1: 'DC bus', carrier: 'AC', p_nom: 100, eh_role: 'grid_import' }]

// mode, /results/scuc payload, what to shoot ('card' | 'settings' | 'back'), solver-config overrides, outOfDate
const SHOTS = {
  'card-expert-folded': { mode: 'expert', payload: scuc() },
  'card-expert-empty': { mode: 'expert', payload: scuc({ losses: [] }) },
  'card-expert-rolling': { mode: 'expert', payload: scuc({ windows: ROLLING, rows: 630, build_s: 0.33, solve_s: null }), openWindows: true },
  'card-guided': { mode: 'guided', payload: scuc() },
  'settings-on': { mode: 'expert', payload: scuc(), what: 'settings', config: { scuc: true, scuc_contingencies: [], scuc_response_min: 10 } },
  'settings-off': { mode: 'expert', payload: scuc(), what: 'settings', config: { scuc: false, scuc_contingencies: [], scuc_response_min: 10 } },
  'settings-picked': { mode: 'expert', payload: scuc(), what: 'settings', config: { scuc: true, scuc_contingencies: [], scuc_response_min: 10 }, pick: ['GT 1', 'BESS A'] },
  'link-back': { mode: 'expert', payload: scuc(), what: 'back', config: { scuc: true, scuc_contingencies: [], scuc_response_min: 10 } },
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
    const what = s.what || 'card'
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, project }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', 'light')
    }, { mode: s.mode, project: PROJECT })
    const page = await ctx.newPage()
    page.setDefaultTimeout(30000)
    page.on('pageerror', e => problems.push(`${name}: page error: ${e.message}`))
    const OOD = { status: 204, headers: { 'X-Results-State': 'out_of_date' }, body: '' }
    // Every other results reader answers out of date in that state, so no plain 204 clears the flag.
    if (s.outOfDate) await page.route(u => u.pathname.startsWith('/api/results/') && u.pathname !== '/api/results/scuc', r => r.fulfill(OOD))
    await page.route(u => u.pathname === '/api/results/scuc', r => r.fulfill({ json: s.payload }))
    await page.route(u => u.pathname === '/api/simulation/status', r => r.fulfill({ json: STATUS }))
    // Cost and emissions answer even out of date: with every reader withheld, Summary shows only the shared
    // out-of-date block and never reaches the card, so this state is a mock the real app does not produce.
    await page.route(u => u.pathname === '/api/results/cost_breakdown', r => r.fulfill({ json: COST }))
    await page.route(u => u.pathname === '/api/results/emissions', r => r.fulfill({ json: EMISSIONS }))
    if (s.outOfDate) {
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
      if (s.outOfDate) await page.getByTestId('scuc-out-of-date').waitFor()
      if (s.openWindows) await page.getByTestId('scuc-windows-fold').click()
      await page.waitForTimeout(300)
      const file = path.join(OUT, `${name}.png`)
      if (what === 'card') {
        await card.screenshot({ path: file })
      } else {
        await page.getByTestId('scuc-open-settings').click()
        const block = page.locator('#solver-scuc')
        await block.waitFor()
        await page.waitForTimeout(800)
        if (what === 'back') {
          await page.screenshot({ path: file })
        } else {
          for (const n of s.pick || []) await block.getByText(n, { exact: true }).click()
          await page.waitForTimeout(200)
          await block.screenshot({ path: file })
        }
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
