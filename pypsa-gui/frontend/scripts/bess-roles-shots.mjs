// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * dc-chain 04 shots on the real app: the Guided Site card's "Battery roles" readiness row (clean and with a
 * gap), and the Expert bottom panel Storage table / StorageUnit card with the Battery role field.
 * Needs the API on :8000 and Vite on :5173, signed in as the dev admin (scripts/dev-credentials.mjs).
 * Files: dc04-guided-<theme>-roles|gap.png, dc04-expert-<theme>-storage-table|storage-card|storage-card-options.png
 * Usage: node scripts/bess-roles-shots.mjs [outDir]      env: BASE
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || path.join(here, '..', '..', '..', '.scratch', 'dc-chain', 'shots'))
const PROJECT = 'BESS roles shots'
const TEMPLATE = 'eh_datacenter'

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
  const auth = await owner.storageState()
  await owner.close()

  for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, project, theme }) => {
      localStorage.setItem('network-diagram:current-project', project)
      localStorage.setItem('network-diagram:assistant-dock', 'closed')
      localStorage.setItem('network-diagram:ui-mode', mode)
      localStorage.setItem('network-diagram:ui-mode-explicit', '1')
      localStorage.setItem('network-diagram:theme', theme)
      localStorage.setItem('network-diagram:theme-schema', '2')
    }, { mode, project: PROJECT, theme })
    const page = await ctx.newPage()
    page.setDefaultTimeout(20000)
    page.on('pageerror', e => problems.push(`${mode}/${theme}: page error: ${e.message}`))
    page.on('console', m => { if (m.type() === 'error') problems.push(`${mode}/${theme}: console: ${m.text().slice(0, 160)}`) })
    let gap = false
    await page.route('**/results/eh_readiness**', async route => {
      const res = await route.fetch()
      if (!gap) return route.fulfill({ response: res })
      const json = await res.json()
      json.bess_roles = { ...(json.bess_roles ?? {}), units: { ...(json.bess_roles?.units ?? {}), bess_new: '' }, missing: ['bess_new'] }
      return route.fulfill({ response: res, json })
    })
    const step = async (key, fn) => {
      try { await fn() } catch (e) {
        problems.push(`${mode}/${theme}/${key}: ${e.message.split('\n')[0]}`)
        await page.screenshot({ path: path.join(OUT, `failed-${mode}-${theme}-${key}.png`) }).catch(() => {})
      }
    }
    const save = async (loc, name) => {
      const file = path.join(OUT, `dc04-${mode}-${theme}-${name}.png`)
      await loc.screenshot({ path: file }); written.push(file)
    }
    const open = async () => {
      await page.goto(`${BASE}/`)
      await page.waitForLoadState('networkidle')
      const resume = page.getByRole('link', { name: /Resume project/ })
      if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
      await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(2500)
      // The first context opens the project the owner context just created; its first save can race the load
      // and leave a 409 toast that has nothing to do with these rows. Reload once so the shot shows the card only.
      if (await page.getByText(/Refusing to overwrite/).first().isVisible().catch(() => false)) {
        await page.reload(); await page.waitForLoadState('networkidle')
        await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(2500)
      }
      const skip = page.getByRole('button', { name: 'Skip tour' })
      if (await skip.isVisible().catch(() => false)) await skip.click()
    }
    if (mode === 'guided') {
      for (const g of [false, true]) await step(g ? 'gap' : 'roles', async () => {
        gap = g
        await open()
        await page.getByTestId('hub-rail-step-site').click()
        const card = page.getByTestId('hub-card-site')
        await card.waitFor()
        const row = page.getByTestId('hub-site-bess_role')
        await row.waitFor()
        if (g) { await page.getByTestId('hub-site-fix-bess_role').waitFor(); await page.getByTestId('hub-site-open-bess_role').waitFor() }
        await page.waitForTimeout(800)
        problems.push(`${mode}/${theme}/${g ? 'gap' : 'roles'} row text: ${(await row.innerText()).replace(/\s+/g, ' ')}`)
        await save(card, g ? 'gap' : 'roles')
      })
    } else {
      await step('table', async () => {
        await open()
        const panel = page.locator('[data-no-panel-close]').filter({ has: page.getByRole('button', { name: /^Storage/ }) }).last()
        await panel.waitFor()
        await panel.getByRole('button', { name: /^Storage/ }).click()
        await page.waitForTimeout(800)
        const th = await panel.locator('th').allInnerTexts()
        problems.push(`${mode}/${theme} headers: ${th.join('|')}`)
        const cells = await panel.locator('tbody tr').first().locator('td').allInnerTexts()
        problems.push(`${mode}/${theme} first row: ${cells.join('|')}`)
        await save(panel, 'storage-table')
        await panel.locator('tbody tr').first().click()
        await page.waitForTimeout(1000)
        // The card opens read-only; the role select is in its edit form.
        const edit = page.getByRole('button', { name: /Edit Storage/ })
        if (await edit.count()) { await edit.first().click(); await page.waitForTimeout(800) }
        const field = page.getByTestId('eh-storage-role').first()
        if (await field.count()) {
          await field.scrollIntoViewIfNeeded()
          const aside = page.locator('aside').filter({ has: page.getByTestId('panel-view') }).first()
          const target = (await aside.count()) ? aside : field
          await save(target, 'storage-card')
          // A native select's open list is not in a screenshot: show its options inline as a listbox instead.
          const sel = field.locator('select')
          problems.push(`${mode}/${theme} role options: ${(await sel.locator('option').allInnerTexts()).join('|')}`)
          await sel.evaluate(el => { el.size = el.options.length })
          await page.waitForTimeout(300)
          await save(target, 'storage-card-options')
        } else problems.push(`${mode}/${theme}: no eh_bess_role field in the StorageUnit card`)
      })
    }
    await ctx.close()
  }
} finally { await browser.close() }
console.log(written.join('\n'))
if (problems.length) console.log('NOTES:\n' + problems.join('\n'))
