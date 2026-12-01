// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * expert-catalogue 03b screenshot harness: the Guided field drawer at Essentials
 * ("Also in Expert ›", the Assumed chip and key), a fold with a set value, the same
 * asset in Expert, the unit-commitment label, the intake form's renamed field, and
 * the renamed words in flow items, grid readiness and hold lines. Light and dark,
 * real app (no mocked routes). Needs the API on :8000 and Vite on :5173.
 *
 * Usage: node scripts/guided-drawer-shots.mjs [outDir]
 *   env: BASE, PROJECT (required), ASSUMED_ASSET (required), SITE_TEMPLATE
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'expert-catalogue', 'shots', '03b'))
const PROJECT = process.env.PROJECT
const ASSET = process.env.ASSUMED_ASSET
const ONLY = process.env.ONLY ? process.env.ONLY.split(',') : null
if (!PROJECT || !ASSET) throw new Error('set PROJECT and ASSUMED_ASSET')
await fs.mkdir(OUT, { recursive: true })

const browser = await chromium.launch()
const failures = []
const report = []
const want = s => !ONLY || ONLY.includes(s)

async function signIn() {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  const { email, password } = devCredentials()
  await page.goto(BASE)
  await page.locator('#email').fill(email)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects/)
  // The store keeps the open project by its name.
  const projects = await page.evaluate(async () => (await import('/src/api/projects.ts')).projectsApi.list())
  const hit = projects.filter(x => x.name === PROJECT)
  const state = await ctx.storageState()
  await ctx.close()
  return { state, id: hit[0]?.name ?? null, count: hit.length }
}

async function openApp(state, theme, mode, project = PROJECT_ID) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2,
    reducedMotion: 'reduce', storageState: state })
  await ctx.addInitScript(({ mode, project, theme }) => {
    if (project) localStorage.setItem('network-diagram:current-project', project)
    localStorage.setItem('network-diagram:assistant-dock', 'closed')
    localStorage.setItem('network-diagram:ui-mode', mode)
    localStorage.setItem('network-diagram:ui-mode-explicit', '1')
    localStorage.setItem('network-diagram:theme', theme)
    localStorage.setItem('network-diagram:theme-schema', '2')
  }, { mode, project, theme })
  const p = await ctx.newPage()
  p.setDefaultTimeout(20000)
  p.on('pageerror', e => failures.push(`${theme}: page error: ${e.message}`))
  return { ctx, p }
}

async function ready(p) {
  await p.goto(`${BASE}/app`)
  await p.getByRole('group', { name: 'Interface mode' }).waitFor()
  await p.waitForTimeout(1500)
  const skipTour = p.getByRole('button', { name: 'Skip tour' })
  if (await skipTour.isVisible().catch(() => false)) await skipTour.click()
}

const openParam = (p, scope, field, asset) => p.evaluate(async ({ scope, field, asset }) => {
  const { openParameter } = await import('/src/catalogue/openParameter.ts')
  return openParameter({ entry: { scope, model_name: field }, asset })
}, { scope, field, asset })

const text = loc => loc.innerText().catch(() => '(none)')

let { state, id: PROJECT_ID, count } = await signIn()
report.push(`project id: ${PROJECT_ID} (${count} with that name)`)
try {
  for (const theme of ['light', 'dark']) {
    const shot = async (name, el) => {
      const file = path.join(OUT, `${theme}-${name}.png`)
      await el.screenshot({ path: file })
      report.push(file)
    }
    // 5: the intake site form ("Set up your own site"), its Grid connection "More" open.
    // With no project of that name yet, the light pass creates it from the form's defaults.
    if (want('site') || !PROJECT_ID) {
      const { ctx, p } = await openApp(state, theme, 'guided', null)
      try {
        await p.goto(`${BASE}/projects`)
        await p.getByRole('button', { name: 'New project' }).first().click()
        const dialog = p.getByRole('dialog')
        await dialog.getByRole('button', { name: 'From template', exact: true }).click()
        await dialog.getByTestId('wizard-template-own-site').click()
        const form = p.getByTestId('site-form')
        await form.waitFor()
        await p.waitForTimeout(800)
        const more = form.locator('summary', { hasText: 'More' }).first()
        await more.click()
        const group = form.locator('xpath=.//*[normalize-space(text())="Grid connection"]/..')
        await group.scrollIntoViewIfNeeded()
        await p.waitForTimeout(300)
        await shot('5-site-form-grid', group)
        report.push(`${theme} site form fault field: ${await text(form.locator('label', { has: p.getByTestId('site-field-fault_level_mva') }).first())}`)
        if (!PROJECT_ID) {
          await p.getByTestId('site-create').click()
          await p.waitForURL(/\/app/, { timeout: 240000 })
          await p.waitForTimeout(3000)
          PROJECT_ID = await p.evaluate(() => localStorage.getItem('network-diagram:current-project'))
          state = await ctx.storageState()
          report.push(`created project ${PROJECT_ID}`)
        }
      } catch (e) {
        failures.push(`${theme} site: ${e.message}`)
        await p.screenshot({ path: path.join(OUT, `${theme}-site-error.png`) }).catch(() => {})
      }
      await ctx.close()
    }
    // 1–4: the drawer on the asset, its fold, the same asset in Expert, unit commitment.
    if (want('drawer')) {
      const { ctx, p } = await openApp(state, theme, 'guided')
      try {
        await ready(p)
        await openParam(p, 'Generator', 'overnight_cost', ASSET)
        const drawer = p.getByTestId('field-drawer')
        await drawer.waitFor()
        await p.waitForTimeout(1500)
        await p.evaluate(() => document.activeElement?.blur?.())
        await p.evaluate(() => document.querySelector('[data-testid="field-drawer"] [data-testid="panel-view"]')?.scrollIntoView({ block: 'start' }))
        await p.waitForTimeout(200)
        await shot('1-drawer-essentials', drawer)
        if (theme === 'light') {
          report.push(`drawer title: ${await text(drawer.locator('span').first())}`)
          report.push(`drawer link: ${await text(p.getByTestId('field-drawer-expert'))}`)
          report.push(`assumed key: ${await text(drawer.getByTestId('panel-assumed-key'))}`)
          report.push(`assumed chips: ${await drawer.locator('text=Assumed').count()}`)
          report.push(`folds: ${(await drawer.locator('[data-testid^="panel-group-"]').evaluateAll(es => es.map(e => e.dataset.testid + '=' + e.innerText.replace(/\s+/g, ' ')))).join(' | ')}`)
        }
        // 2: a fold holding a set value.
        const folds = await drawer.locator('[data-testid^="panel-group-"][data-testid$="-basic"], [data-testid^="panel-group-"][data-testid$="-essentials"], [data-testid^="panel-group-"][data-testid$="-advanced"], [data-testid^="panel-group-"][data-testid$="-detail"]')
          .evaluateAll(es => es.map(e => ({ id: e.dataset.testid, t: e.innerText })))
        // A Basic fold holding a set value, past General (Investment's, by the Assumed values).
        const withSet = folds.find(f => f.id === 'panel-group-investment-basic' && /set\b/.test(f.t))
          ?? folds.find(f => /-basic$/.test(f.id) && /set\b/.test(f.t)) ?? folds[0]
        if (theme === 'light') report.push(`fold buttons: ${folds.map(f => `${f.id}="${f.t.replace(/\s+/g, ' ')}"`).join(' | ')}`)
        if (withSet) {
          const btn = drawer.getByTestId(withSet.id)
          await btn.click()
          await p.waitForTimeout(300)
          await btn.scrollIntoViewIfNeeded()
          await p.waitForTimeout(150)
          await shot('2-drawer-fold-open', drawer)
          report.push(`${theme} opened fold ${withSet.id}: ${withSet.t.replace(/\s+/g, ' ')}`)
        } else failures.push(`${theme}: no fold in drawer`)
        // 3: "Also in Expert ›" → the Expert Properties panel for the same asset.
        await p.getByTestId('field-drawer-expert').click()
        await p.waitForTimeout(1500)
        // The right-hand Properties panel: Expert lands on the asset, its read-only card or its form.
        const panel = p.locator('aside').filter({ hasText: ASSET }).last()
        await panel.waitFor()
        report.push(`${theme} Expert mode: ${await p.evaluate(() => localStorage.getItem('network-diagram:ui-mode'))}; edit form shown: ${await panel.getByTestId('panel-view').isVisible().catch(() => false)}; focused field: ${await p.evaluate(() => document.activeElement?.closest('[data-field]')?.getAttribute('data-field') ?? '(none)')}`)
        await shot('3-expert-panel', panel)
        const back = p.getByTestId('flow-return')
        const backShown = await back.isVisible().catch(() => false)
        report.push(`${theme} Back pill: ${backShown ? await text(back) : '(not shown)'}`)
        if (backShown) await shot('3b-back-pill', back)
        report.push(`${theme} expert panel asset: ${(await text(panel)).split('\n').slice(0, 3).join(' / ')}`)
        // 4: the unit-commitment label in the Expert panel and in the drawer.
        await openParam(p, 'Generator', 'committable', ASSET)
        await p.waitForTimeout(1500)
        const row = p.locator('[data-field="committable"]').first()
        if (await row.isVisible().catch(() => false)) {
          await p.evaluate(() => document.activeElement?.blur?.())
          await row.scrollIntoViewIfNeeded()
          await shot('4a-expert-committable', panel)
          report.push(`${theme} expert committable: ${await text(row)}`)
        } else failures.push(`${theme}: no committable row in Expert`)
        await p.getByRole('group', { name: 'Interface mode' }).getByRole('button', { name: /Guided/ }).click()
        await p.waitForTimeout(1500)
        await openParam(p, 'Generator', 'committable', ASSET)
        await drawer.waitFor()
        await p.waitForTimeout(1500)
        const drow = drawer.locator('[data-field="committable"]').first()
        if (await drow.isVisible().catch(() => false)) {
          await p.evaluate(() => document.activeElement?.blur?.())
          await drow.scrollIntoViewIfNeeded()
          await shot('4b-drawer-committable', drawer)
          const box = await drow.evaluate(e => { const l = e.querySelector('label, span'); return l ? { sw: l.scrollWidth, cw: l.clientWidth, h: l.getBoundingClientRect().height } : null })
          report.push(`${theme} drawer committable: ${await text(drow)} label box ${JSON.stringify(box)}`)
        } else failures.push(`${theme}: no committable row in drawer`)
      } catch (e) {
        failures.push(`${theme} drawer: ${e.message}`)
        await p.screenshot({ path: path.join(OUT, `${theme}-drawer-error.png`) }).catch(() => {})
      }
      await ctx.close()
    }
  }
} finally {
  await browser.close()
}
for (const r of report) console.log(r)
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
