// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * expert-catalogue 03a screenshot harness: the Expert Properties panel on the catalogue,
 * on the real app with a template project (no mocked routes), light and dark. States:
 * each depth, a folded group with its summary, the lens on Load flow with its "needs"
 * line, a field refusal, the Assumed chip with its key (when the asset has one), and the
 * Guided field drawer for the same field. Lands with the ⌘K palette, as a user does.
 * Needs the API on :8000 and Vite on :5173 (dev admin, scripts/dev-credentials.mjs).
 *
 * Usage: node scripts/expert-panel-shots.mjs [outDir]   env: BASE, TEMPLATE, QUERY, PROJECT
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'expert-catalogue', 'shots', '03a'))
const TEMPLATE = process.env.TEMPLATE || 'Island Microgrid'
const QUERY = process.env.QUERY || 'capacity'
await fs.mkdir(OUT, { recursive: true })

const browser = await chromium.launch()
const failures = []
const report = []
try {
  const setup = await browser.newContext({ viewport: { width: 1600, height: 1000 } })
  const page = await setup.newPage()
  const { email, password } = devCredentials()
  await page.goto(BASE)
  await page.locator('#email').fill(email)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(/\/projects/)
  let project = process.env.PROJECT || null
  if (!project) {
    await page.getByRole('button', { name: 'New project' }).first().click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: 'From template', exact: true }).click()
    await dialog.getByRole('button', { name: new RegExp(`^${TEMPLATE}(?! \\(staged)`) }).first().click()
    await page.getByText(/Created [“'].+[”'] from template/).first().waitFor({ timeout: 180000 })
    await page.waitForURL(/\/app/, { timeout: 60000 })
    project = await page.evaluate(() => localStorage.getItem('network-diagram:current-project'))
  }
  const state = await setup.storageState()
  await setup.close()

  for (const mode of ['expert', 'guided']) for (const theme of ['light', 'dark']) {
    const key = `${mode}-${theme}`
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2,
      reducedMotion: 'reduce', storageState: state })
    await ctx.addInitScript(({ mode, project, theme }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:assistant-dock', 'closed')
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
      localStorage.setItem('network-diagram:theme-schema', '2')
    }, { mode, project, theme })
    const p = await ctx.newPage()
    p.setDefaultTimeout(20000)
    p.on('pageerror', e => failures.push(`${key}: page error: ${e.message}`))
    // The panel's head (depth, lens chip, needs line, Assumed key) in frame.
    const toTop = () => p.evaluate(() => document.querySelector('[data-testid="panel-view"]')?.scrollIntoView({ block: 'start' }))
    const shot = async (name, el) => {
      const file = path.join(OUT, `${key}-${name}.png`)
      if (el) await el.screenshot({ path: file })
      else await p.screenshot({ path: file })
      report.push(file)
    }
    try {
      await p.goto(`${BASE}/app`)
      await p.getByRole('group', { name: 'Interface mode' }).waitFor()
      await p.waitForTimeout(1500)
      const skipTour = p.getByRole('button', { name: 'Skip tour' })
      if (await skipTour.isVisible().catch(() => false)) await skipTour.click()
      const palette = p.getByRole('dialog', { name: 'Command palette' })
      await p.keyboard.press('Control+k')
      await palette.waitFor()
      await palette.getByRole('textbox').fill(QUERY)
      await p.waitForTimeout(400)
      await palette.getByRole('textbox').press('Enter')
      await palette.waitFor({ state: 'detached' })
      await p.waitForFunction(() => document.activeElement?.closest('[data-field]'), null, { timeout: 8000 }).catch(() => {})
      await p.waitForTimeout(600)
      if (mode === 'guided') {
        await shot('0-field-drawer')
        await ctx.close()
        continue
      }
      const panel = p.locator('aside').filter({ has: p.getByTestId('panel-view') }).first()
      await panel.waitFor()
      // The jump lands on a seeded form: the field holds the asset's value, not blank.
      report.push(`${key} landed value: ${await p.locator('[data-field="p_nom"] input').first().inputValue().catch(() => '(none)')}`)
      for (const depth of ['basic', 'essentials', 'advanced', 'detail']) {
        await p.getByTestId(`panel-depth-${depth}`).click()
        await p.waitForTimeout(200)
        await shot(`1-depth-${depth}`, panel)
      }
      await p.getByTestId('panel-depth-basic').click()
      // A folded group with its one-line summary (Size and limits: "Capacity: 100 MW").
      const size = p.getByTestId('panel-group-size_limits')
      await size.click()
      await p.waitForTimeout(200)
      await shot('2-folded-summary', panel)
      report.push(`${key} folded summary: ${await p.getByTestId('panel-group-size_limits-summary').innerText().catch(() => '(none)')}`)
      await size.click()
      // A value set inside a folded Advanced group: the fold counts it ("Advanced (8 · 1 set)").
      const adv = p.getByTestId('panel-group-operation-advanced')
      if (await adv.isVisible().catch(() => false)) {
        await adv.click()
        const input = p.locator('[data-testid="asset-group-operation"] [data-field] input[type="number"]').last()
        await input.fill('0.5')
        await adv.click()
        await p.waitForTimeout(200)
        await shot('2b-set-in-fold', panel)
        report.push(`${key} fold with a set value: ${await adv.innerText()}`)
        await adv.click()
        await input.fill('')
        await adv.click()
      } else failures.push(`${key}: no Advanced fold in Operation`)
      // The lens on Load flow: "Showing for · Clear" and the "needs" line.
      await p.getByTestId('panel-lens').selectOption({ label: 'Load flow' })
      await p.waitForTimeout(200)
      await toTop()
        await p.waitForTimeout(150)
        await shot('3-lens-load-flow', panel)
      report.push(`${key} needs line: ${await p.getByTestId('panel-needs').innerText().catch(() => '(none)')}`)
      // A "needs" line with items: the first function this asset leaves an input missing for.
      for (const fn of ['Short circuit', 'Grid compliance', 'Adequacy', 'Dispatch', 'Capacity expansion', 'Finance']) {
        const ok = await p.getByTestId('panel-lens').selectOption({ label: fn }).then(() => true).catch(() => false)
        if (!ok) continue
        await p.waitForTimeout(200)
        const line = await p.getByTestId('panel-needs').innerText().catch(() => '')
        if (/needs \d+ more/.test(line)) {
          await toTop()
        await p.waitForTimeout(150)
        await shot('3b-lens-needs', panel)
          report.push(`${key} needs line (${fn}): ${line}`)
          break
        }
      }
      await p.getByTestId('panel-lens-clear').click()
      // The Assumed chip with its key: a default-pack value (env ASSUMED_ASSET, its overnight cost).
      if (process.env.ASSUMED_ASSET) {
        await p.evaluate(async asset => {
          const { openParameter } = await import('/src/catalogue/openParameter.ts')
          openParameter({ entry: { scope: 'Generator', model_name: 'overnight_cost' }, asset })
        }, process.env.ASSUMED_ASSET)
        await p.waitForTimeout(1200)
        const assumed = await p.getByTestId('panel-assumed-key').isVisible().catch(() => false)
        report.push(`${key} Assumed key shown: ${assumed}`)
        if (assumed) {
          await toTop()
          await p.waitForTimeout(150)
          await shot('5-assumed-key', panel)
        } else failures.push(`${key}: no Assumed key on ${process.env.ASSUMED_ASSET}`)
      }
      // A field refusal: a bus's nominal voltage of 0 (the catalogue's hard range: more than 0).
      await p.evaluate(() => document.activeElement?.blur?.())
      await p.keyboard.press('Control+k')
      await palette.waitFor()
      await palette.getByRole('textbox').fill(process.env.REFUSE_QUERY || 'nominal voltage')
      await p.waitForTimeout(400)
      await palette.getByRole('textbox').press('Enter')
      await palette.waitFor({ state: 'detached' })
      const vnom = p.locator('[data-field="v_nom"] input').first()
      await vnom.waitFor({ timeout: 8000 }).catch(() => {})
      if (await vnom.isVisible().catch(() => false)) {
        await vnom.fill('0')
        await p.waitForTimeout(200)
        await shot('4-refusal', panel)
        report.push(`${key} refusal: ${await p.locator('[data-field="v_nom"] [data-testid$="-range"]').innerText().catch(() => '(none)')}`)
      } else failures.push(`${key}: no nominal voltage input to refuse`)
    } catch (e) {
      failures.push(`${key}: ${e.message}`)
      await p.screenshot({ path: path.join(OUT, `${key}-error.png`) }).catch(() => {})
    }
    await ctx.close()
  }
} finally {
  await browser.close()
}
for (const r of report) console.log(r)
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
