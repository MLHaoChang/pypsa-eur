/** Pictures for the pull request, from the real app on the ammonia template:
 *  PYPSA_COMPOSER_PYTHON=<python> node .scratch/real-starts/shots.mjs <outDir>   (after `npm run build`)
 * Its options are far apart, so the "undecided" list alone is added to the server's answers (marked ADDED). */
import path from 'node:path'
import fs from 'node:fs/promises'
import * as L from '../../pypsa-gui/frontend/scripts/template-journeys-lib.mjs'

const out = path.resolve(process.argv[2]); await fs.mkdir(out, { recursive: true })
const backend = await L.startBackend(await L.tmpdir('real-starts-'))
const browser = await L.openBrowser()
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a)
try {
  const context = await browser.newContext({ viewport: { width: 1400, height: 1000 }, deviceScaleFactor: 1 })
  const page = await context.newPage()
  page.setDefaultTimeout(20000)
  await page.addInitScript(() => {
    const get = Storage.prototype.getItem
    Storage.prototype.getItem = function (k) { return String(k).startsWith('pypsa-guide-offered:') ? '1' : get.call(this, k) }
  })
  await L.signIn(context, page, backend.base, backend.credentials_file ?? backend.credentialsFile ?? backend.credentials)
  const ctx = L.newContext({ page, context, base: backend.base, out, template: 'nh3', mode: 'short' })
  const get = async u => (await L.api(ctx, 'GET', u)).json()
  const theme = t => page.evaluate(v => { document.documentElement.dataset.theme = v }, t)
  const pic = async (name, locator, both = false) => {
    for (const t of both ? ['light', 'dark'] : ['light']) {
      await theme(t); await page.waitForTimeout(250)
      const file = path.join(out, `${name}${t === 'dark' ? '-dark' : ''}.png`)
      await (locator ? locator.first().screenshot({ path: file }) : page.screenshot({ path: file })); log('shot', name, t)
    }
    await theme('light')
  }
  const attempt = async (name, fn) => { try { await fn() } catch (e) { log('FAILED', name, String(e).slice(0, 300)); await page.screenshot({ path: path.join(out, `fail-${name}.png`) }) } }
  await page.goto(backend.base + '/projects')
  const name = await L.createFromTemplate(ctx, 'Green Ammonia Hub (staged growth)')
  const put = await L.api(ctx, 'PUT', `/api/projects/${encodeURIComponent(name)}/site-anchor`, { anchor: { lat: 52.0, lng: 4.3, source: 'manual', confirmed: true }, expected_revision: 0 })
  log('anchor', put.status(), put.ok() ? '' : await put.text())
  await page.reload()
  await attempt('guided-run', async () => {
    await L.chooseMode(ctx, 'Guided'); await L.goSection(ctx, 'Readiness and run')
    await page.getByTestId('hub-run-time').waitFor({ timeout: 90000 })
    await pic('guided-run', page.getByTestId('hub-run'), true)
  })
  const settings = async () => {
    await L.chooseMode(ctx, 'Expert')
    await page.getByText('Solver settings', { exact: true }).locator('visible=true').first().click()
    await page.getByRole('button', { name: /^Dispatch/ }).first().click()
    await page.getByTestId('process-units-precision').scrollIntoViewIfNeeded()
  }
  await attempt('settings', async () => {
    await settings()
    const box = page.getByTestId('process-units-precision').locator('xpath=..')
    await pic('settings-on', box, true)
    await page.getByLabel(/Plan process units with real starts/).click()
    await pic('settings-off', box)
  })
  await page.reload()
  const solve = async (uc, limit = 0) => {
    const url = '/api/simulation/solver_config'
    await L.api(ctx, 'PUT', url, { ...await get(url), process_uc: uc, mip_time_limit_s: limit })
    log('run', uc, (await L.api(ctx, 'POST', '/api/simulation/run', {})).status())
    for (let i = 0; i < 600; i++) { await page.waitForTimeout(2000); const s = await get('/api/simulation/status'); if (!s.running && !['running', 'queued'].includes(s.status)) { log('solved', s.status, s.condition); break } }
    log('plan', JSON.stringify((await get('/api/results/objective_decomposition')).process_plan))
    await openResults()
    await page.getByTestId('results-process-plan').waitFor()
    await page.waitForTimeout(5000)
  }
  const openResults = async (tab = 'summary') => {
    await page.evaluate(v => localStorage.setItem('results:active-tab', v), tab)
    await page.reload(); await L.chooseMode(ctx, 'Expert')
    const row = page.getByTestId('sidebar-group-results').getByText('Results', { exact: true }), group = page.getByTestId('results-group-summary')
    for (let i = 0; i < 20 && !(await group.isVisible()); i++) {
      if (await row.isVisible()) await row.click().catch(() => {}); else await page.getByTestId('sidebar-section-results').click().catch(() => {})
      await group.waitFor({ timeout: 1500 }).catch(() => {})
    }
    if (tab === 'summary') await group.click()
  }
  await attempt('results-relaxed', async () => { await solve('relaxed'); await pic('results-without-real-starts', null, true) })
  await attempt('results-fallback', async () => { await solve('auto', 3); await pic('results-after-fallback', null, true) })
  await attempt('results-real', async () => { await solve('auto'); await pic('results-with-real-starts', null) })
  await attempt('prices', async () => {
    await openResults('prices'); await page.waitForTimeout(6000)
    await pic('prices', null)
  })
  // ADDED: the two undecided lists.
  await page.route('**/api/results/eh_redundancy*', async r => {
    const x = await r.fetch(); const b = await x.json().catch(() => null)
    if (b?.selection) b.selection.undecided_with = ['n1', 'two spare units', 'c', 'd', 'e', 'f']
    await r.fulfill({ response: x, json: b })
  })
  await attempt('study', async () => {
    await L.chooseMode(ctx, 'Guided'); await L.goSection(ctx, 'Readiness and run')
    await page.getByTestId('hub-run-start').click(); log('study started')
    for (let i = 0; i < 900; i++) { await page.waitForTimeout(2000); const s = await get('/api/results/eh_study').catch(() => null); if (s && s.status !== 'running') { log('study', s.status, s.error); await fs.writeFile(path.join(out, 'study.json'), JSON.stringify(s)); break } }
    await page.reload(); await L.chooseMode(ctx, 'Expert')
    await page.getByTestId('results-group-reliability').click().catch(() => {})
    await page.waitForTimeout(3000); await pic('reliability', null)
    await page.getByTestId('eh-reference-design-toggle').click(); await page.waitForTimeout(4000)
    const panel = page.getByTestId('eh-reference-design-toggle').locator('xpath=ancestor::*[2]')
    await pic('study-report', panel)
    await pic('expert-readiness', page.getByTestId('eh-readiness'))
    if (await page.getByTestId('eh-redundancy-undecided').count()) await pic('undecided', page.getByTestId('eh-redundancy-undecided').locator('xpath=..'), true)
    else log('no redundancy table in this study')
  })
} finally { await browser.close(); await L.stopBackend(backend.child) }
