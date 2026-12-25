// dc-expert 02/08, PR 1: the FMECA and the COPT after a study with no dispatch solve, then the
// "Left out" line after an edit. Real API and a real study on the data-centre template; only the
// "several units" shots swap in a longer `left_out` (SEVERAL, made by study_solve.left_out_text).
// Run: OUT=<dir> SEVERAL=<json file> node <this file> (app on :8000/:5173).
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { devCredentials } from '../../../../../../pypsa-gui/frontend/scripts/dev-credentials.mjs'
const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = 'http://127.0.0.1:5173'
const OUT = process.env.OUT
const SEVERAL = JSON.parse(fs.readFileSync(process.env.SEVERAL, 'utf8'))
const PROJECT = process.env.PROJECT || 'left-out-shots'
const problems = []

const browser = await chromium.launch()
const context = async (auth, scheme, mode) => {
  const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1440, height: 1500 }, deviceScaleFactor: 2, reducedMotion: 'reduce', colorScheme: scheme })
  await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
  await ctx.addInitScript(({ project, scheme, mode }) => {
    localStorage.setItem('network-diagram:current-project', project)
    localStorage.setItem('network-diagram:ui-mode', mode)
    localStorage.setItem('network-diagram:ui-mode-explicit', '1')
    localStorage.setItem('network-diagram:theme', scheme)
  }, { project: PROJECT, scheme, mode })
  const page = await ctx.newPage()
  page.setDefaultTimeout(20000)
  page.on('pageerror', e => problems.push(`${scheme} ${mode}: page error: ${e.message}`))
  await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
  const resume = page.getByRole('link', { name: /Resume project/ })
  await resume.first().waitFor({ timeout: 8000 }).catch(() => {}) // absent when the project opens by itself
  if (await resume.count()) { await resume.first().click(); await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle') }
  await page.waitForTimeout(2000)
  return { ctx, page }
}
const tab = async (page, name) => {
  await page.evaluate(async t => (await import('/src/layout/flowNavigation.ts')).showResultsTab(t), name)
  await page.waitForTimeout(2500)
}
const shot = async (page, testId, name, width = 800) => {
  await page.evaluate(() => { for (const n of document.querySelectorAll('div[style*="z-index: 9999"]')) n.style.visibility = 'hidden' })
  const el = page.getByTestId(testId).first()
  // Held to the picture's width, so that a long "Left out" line wraps and shows to its end.
  await el.evaluate((n, w) => { n.style.maxWidth = `${w - 20}px`; n.scrollIntoView({ block: 'start' }) }, width)
  await page.waitForTimeout(300)
  const b = await el.boundingBox()
  // The section itself, never the app's bars below the scroll area.
  const top = Math.max(0, b.y - 10)
  await page.screenshot({ path: path.join(OUT, `${name}.png`), clip: { x: b.x - 10, y: top, width: Math.min(width, b.width + 20), height: Math.min(520, b.height + 20, 1440 - top) } })
}
// The Monte Carlo panel, from its notice slot to the cross-engine table, in one view.
const mcShots = async (auth, stage, payload = null) => {
  for (const scheme of ['light', 'dark']) {
    const { ctx, page } = await context(auth, scheme, 'expert')
    if (payload) await page.route(u => u.pathname === '/api/results/mc', async r => {
      const res = await r.fetch(); await r.fulfill({ response: res, json: { ...(await res.json()), ...payload } })
    })
    await page.setViewportSize({ width: 1440, height: 2600 }) // the panel and its table, clear of the app's bars
    await tab(page, 'adequacy')
    await page.getByTestId('mc-toggle').click()
    await page.getByTestId('engine-comparison').waitFor()
    // The sentence waits for the COPT, so wait for its row before taking the picture.
    await page.waitForFunction(() => document.querySelector('[data-testid="cmp-value-copt"]')?.textContent !== '—')
    await page.evaluate(() => { for (const n of document.querySelectorAll('div[style*="z-index: 9999"]')) n.style.visibility = 'hidden' })
    await page.getByTestId('mc-panel').evaluate(n => n.scrollIntoView({ block: 'start' }))
    await page.waitForTimeout(1500) // the assets and the figures load after the table's frame
    const top = await page.getByTestId('mc-panel').boundingBox()
    const table = await page.getByTestId('engine-comparison').boundingBox()
    const bottom = table.y + table.height + 10
    if (bottom > 2500) throw new Error(`${stage}: the notice and the table do not fit one view (${bottom})`)
    await page.screenshot({ path: path.join(OUT, `${stage}-${scheme}.png`), clip: { x: top.x - 10, y: Math.max(0, top.y - 10), width: Math.min(1200, top.width + 20), height: bottom - Math.max(0, top.y - 10) } })
    await ctx.close()
  }
}
const views = async (auth, stage, { several = false } = {}) => {
  for (const scheme of ['light', 'dark']) for (const mode of ['expert', 'guided']) {
    const { ctx, page } = await context(auth, scheme, mode)
    try {
      if (several) for (const url of ['fmeca', 'copt']) {
        await page.route(u => u.pathname === `/api/results/${url}`, async r => {
          const res = await r.fetch(); await r.fulfill({ response: res, json: { ...(await res.json()), left_out: SEVERAL } })
        })
      }
      await tab(page, 'fmea')
      await page.getByTestId('fmeca-guided').waitFor()
      await shot(page, 'fmeca-section', `${stage}-fmeca-${mode}-${scheme}`)
      if (mode === 'expert') {
        await tab(page, 'adequacy')
        await page.getByTestId('copt-chips').waitFor()
        await shot(page, 'copt-chips', `${stage}-copt-${scheme}`)
        if (several) {
          await page.getByRole('button', { name: 'Show all' }).first().click()
          await shot(page, 'copt-chips', `${stage}-copt-all-${scheme}`)
        }
      }
    } catch (e) { problems.push(`${stage} ${scheme} ${mode}: ${e.message.split('\n')[0]}`); await page.screenshot({ path: path.join(OUT, `failed-${stage}-${scheme}-${mode}.png`) }) }
    await ctx.close()
  }
}

try {
  const owner = await browser.newContext()
  await owner.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
  const login = await owner.newPage()
  await login.goto(`${BASE}/login`)
  const c = devCredentials()
  await login.locator('#email').fill(c.email)
  await login.locator('#password').fill(c.password)
  await login.getByRole('button', { name: 'Sign in', exact: true }).click()
  await login.waitForURL(/\/projects/)
  await login.waitForLoadState('networkidle')
  console.log('project', await login.evaluate(async name => {
    const { projectsApi } = await import('/src/api/projects.ts')
    if ((await projectsApi.list()).some(p => p.name === name)) { await projectsApi.activate(name); return 'exists' }
    await projectsApi.createFromTemplate('eh_datacenter', name); return 'made'
  }, PROJECT))
  const auth = await owner.storageState()
  const { ctx, page } = await context(auth, 'light', 'expert')
  if (!process.env.AFTER_EDIT_ONLY) console.log('study', await page.evaluate(async name => {
    const client = (await import('/src/api/client.ts')).default
    const { resultsApi } = await import('/src/api/simulation.ts')
    const meta = (await client.get(`/projects/${name}/eh_template`)).data
    // A study start needs the site's location (STUDY-GATE-1): the centre of Frankfurt.
    const { siteSceneApi } = await import('/src/api/siteScene.ts')
    const { revision } = await siteSceneApi.getAnchor(name)
    await siteSceneApi.putAnchor(name, { lat: 50.11, lng: 8.68, source: 'manual', confirmed: true }, revision)
    await resultsApi.startEhStudy({ archetype: meta.recommended_archetype, budget_solves: 60,
      stages: ['apply_pack', 'ens_solve', 'frontier', 'fmea_top', 'assemble'],
      ...(meta.pack_overrides ? { pack_overrides: meta.pack_overrides } : {}) })
      .catch(e => { throw new Error(JSON.stringify(e.response?.data)) })
    for (;;) {
      await new Promise(r => setTimeout(r, 2000))
      const s = await resultsApi.getEhStudy()
      if (s?.status !== 'running') return `${s?.status} ${s?.error ?? ''}`
    }
  }, PROJECT))
  // SWEEP=1: a contingency sweep of the study's solve, whose rows the edit below sets aside.
  if (process.env.SWEEP) console.log('sweep', await page.evaluate(async () => {
    const client = (await import('/src/api/client.ts')).default
    await client.post('/results/fmea_sweep')
    for (;;) {
      await new Promise(r => setTimeout(r, 2000))
      const s = (await client.get('/results/fmea_sweep')).data
      if (s?.status !== 'running') return `${s?.status} ${s?.error ?? ''} ${s?.solve_source}`
    }
  }))
  // MC=1: a Monte Carlo run of the study's solve, which the edit below makes an earlier state's.
  else if (process.env.MC) {
    console.log('mc', await page.evaluate(async () => {
      const client = (await import('/src/api/client.ts')).default
      await client.post('/results/mc', { draws: 64 })
      for (;;) {
        await new Promise(r => setTimeout(r, 2000))
        const s = (await client.get('/results/mc')).data
        if (s?.status !== 'running') return `${s?.status} ${s?.error ?? ''} ${s?.solve_source} ${s?.solve_match}`
      }
    }))
    await mcShots(auth, 'mc-same-solve')
  }
  else if (!process.env.AFTER_EDIT_ONLY) await views(auth, 'after-study')
  console.log('edit', await page.evaluate(async () => {
    const client = (await import('/src/api/client.ts')).default
    const { networkApi } = await import('/src/api/network.ts')
    const rows = (await client.get('/network/generators')).data
    const g = rows.find(x => x.name === 'genset_1')
    if (!g) throw new Error(`generators: ${JSON.stringify(rows).slice(0, 300)}`)
    await networkApi.updateGenerator('genset_1', { ...g, marginal_cost: g.marginal_cost + 1 })
      .catch(e => { throw new Error(JSON.stringify(e.response?.data)) })
    return (await client.get('/results/fmeca')).data.left_out
  }))
  if (process.env.MC) {
    await mcShots(auth, 'mc-earlier-state')
    // A run from before the stamp: the backend's own sentence (UNKNOWN), swapped into the real answer.
    await mcShots(auth, 'mc-not-recorded', { edited_since_study: false, solve_match: 'unknown', solve_note: process.env.UNKNOWN })
  } else if (process.env.SWEEP) {
    for (const scheme of ['light', 'dark']) for (const mode of ['expert', 'guided']) {
      const c = await context(auth, scheme, mode)
      await tab(c.page, 'fmea')
      await c.page.getByTestId('fmea-sweep-set-aside').waitFor()
      await c.page.evaluate(() => { document.querySelector('[data-testid="fmea-sweep-set-aside"]').closest('header').dataset.testid = 'fmea-head' })
      await shot(c.page, 'fmea-head', `sweep-set-aside-${mode}-${scheme}`)
      await c.ctx.close()
    }
  } else {
    await views(auth, 'after-edit')
    await views(auth, 'after-edit-several', { several: true })
  }
  await ctx.close()
} finally { await browser.close() }
console.log('problems', problems)
