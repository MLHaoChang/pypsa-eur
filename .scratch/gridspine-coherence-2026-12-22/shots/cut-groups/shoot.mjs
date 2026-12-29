// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Pictures of the common-cause groups that a period cuts, from the real API on the staged data centre.
// Needs the API on :8000 and Vite on :5173 (dev admin, pypsa-gui/frontend/scripts/dev-credentials.mjs).
//   node .scratch/gridspine-coherence-2026-12-22/shots/cut-groups/shoot.mjs <outDir>
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const front = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../pypsa-gui/frontend')
const { devCredentials } = await import(path.join(front, 'scripts/dev-credentials.mjs'))
const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || '.')
const PROJECT = 'Cut groups shots'
const GROUPS = [
  { name: 'Gas supply', kind: 'gas_supply', members: ['genset_1', 'genset_2', 'genset_new_2035'], beta: 0.05 },
  { name: 'New engine hall', kind: 'shared_switchgear', members: ['genset_3', 'genset_4'], beta: 0.05 },
]

const browser = await chromium.launch()
const problems = []
try {
  const owner = await browser.newContext()
  const login = await owner.newPage()
  const c = devCredentials()
  await login.goto(`${BASE}/login`)
  await login.locator('#email').fill(c.email)
  await login.locator('#password').fill(c.password)
  await login.getByRole('button', { name: 'Sign in', exact: true }).click()
  await login.waitForURL(/\/projects/)
  const made = await login.evaluate(async ({ name, groups }) => {
    const { projectsApi } = await import('/src/api/projects.ts')
    const { resultsApi } = await import('/src/api/simulation.ts')
    const list = await projectsApi.list().catch(() => [])
    if (!list.some(p => p.name === name)) await projectsApi.createFromTemplate('eh_datacenter_staged', name)
    await projectsApi.load(name)
    // The 2035 engine has no size before a study, and a group takes only sized members. Genset 4 comes in 2035 too.
    const { networkApi } = await import('/src/api/network.ts')
    for (const [unit, change] of [['genset_new_2035', { p_nom: 10, p_nom_extendable: false }], ['genset_4', { build_year: 2035 }]]) {
      const engine = (await networkApi.getGenerators()).find(g => g.name === unit)
      await networkApi.updateGenerator(unit, { ...engine, ...change }).catch(e => { throw new Error(JSON.stringify(e.response?.data)) })
    }
    const now = await resultsApi.getCommonCause()
    await resultsApi.putCommonCause(now.version, groups).catch(e => { throw new Error(JSON.stringify(e.response?.data)) })
    const d = await resultsApi.getFmeca().catch(e => { throw new Error(JSON.stringify(e.response?.data)) })
    return { text: d.common_cause_text, stages: d.stages.map(s => [s.stage, s.common_cause_not_applied, s.common_cause_partial]) }
  }, { name: PROJECT, groups: GROUPS })
  console.log(JSON.stringify(made))
  const auth = await owner.storageState()
  await owner.close()

  for (const [mode, theme, year] of [['guided', 'light', '2027'], ['guided', 'dark', '2027'], ['guided', 'light', null], ['expert', 'light', '2027']]) {
    const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 1400 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
    await ctx.addInitScript(({ mode, theme, project }) => {
      for (const [k, v] of Object.entries({ 'current-project': project, 'ui-mode': mode, 'ui-mode-explicit': '1', theme, autosave: 'false' })) {
        localStorage.setItem(`network-diagram:${k}`, v)
      }
    }, { mode, theme, project: PROJECT })
    const page = await ctx.newPage()
    page.setDefaultTimeout(15000)
    page.on('pageerror', e => problems.push(`${mode}/${theme}: ${e.message}`))
    try {
      await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
      const resume = page.getByRole('link', { name: /Resume project/ })
      if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
      await page.getByText(PROJECT).first().waitFor(); await page.waitForTimeout(2000)
      await page.evaluate(async () => { const { showResultsTab } = await import('/src/layout/flowNavigation.ts'); showResultsTab('fmea') })
      const list = page.getByTestId('ram-stages')
      if (year) await list.getByRole('button', { name: year }).click()
      await page.getByTestId('ram-groups-cut').waitFor()
      const file = path.join(OUT, `${mode}-${theme}-${year ?? 'worst'}.png`)
      await page.getByTestId('fmeca-section').screenshot({ path: file })
      console.log(file, '|', await page.getByTestId('ram-groups-cut').innerText())
    } catch (e) {
      problems.push(`${mode}/${theme}: ${e.message.split('\n')[0]}`)
      await page.screenshot({ path: path.join(OUT, `failed-${mode}-${theme}.png`) })
    }
    await ctx.close()
  }
} finally {
  await browser.close()
}
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
