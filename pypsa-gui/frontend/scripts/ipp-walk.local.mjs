// te2e 27 shots (local, git-excluded): IPP Guided section 10 across the run states; section 8; the
// Investment tile; a load-template regression. OUT=<dir> PYPSA_COMPOSER_PYTHON=<python> node scripts/ipp-walk.local.mjs
import fs from 'node:fs/promises'
import path from 'node:path'
import * as L from './template-journeys-lib.mjs'

const OUT = process.env.OUT || await L.tmpdir('ipp-walk-')
await fs.mkdir(OUT, { recursive: true })
const { child, base, credentials_file: file } = await L.startBackend(path.join(OUT, 'storage'))
const browser = await L.openBrowser()
let failed = false
const shot = async (page, name, testId = 'hub-design-panel') => {
  await page.waitForTimeout(800)
  const el = page.getByTestId(testId)
  await el.screenshot({ path: path.join(OUT, `${name}.png`) }).catch(() => page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true }))
  console.log('shot', name)
}
async function open(templateCard) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, colorScheme: 'light' })
  await context.addInitScript(() => { try { localStorage.setItem('theme', 'light') } catch {} })
  const page = await context.newPage()
  page.setDefaultTimeout(60000)
  await L.signIn(context, page, base, file)
  const ctx = L.newContext({ page, context, base, out: OUT, template: 'x', mode: 'Guided' })
  const name = await L.createFromTemplate(ctx, templateCard)
  await page.getByRole('button', { name: 'Skip tour' }).click({ timeout: 4000 }).catch(() => {})
  const put = await L.api(ctx, 'PUT', `/api/projects/${encodeURIComponent(name)}/site-anchor`,
    { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: 0 })
  if (!put.ok()) throw new Error(`site anchor ${put.status()}`)
  await page.reload()
  await page.getByRole('button', { name: 'Skip tour' }).click({ timeout: 4000 }).catch(() => {})
  await L.chooseMode(ctx, 'Guided')
  await L.ensurePanel(ctx)
  return { ctx, page, context }
}
const results = async ctx => { await L.goSection(ctx, 'Results & reports'); await ctx.page.getByTestId('hub-card-results').waitFor() }
try {
  const { ctx, page, context } = await open('Renewables IPP with battery')
  await results(ctx)
  await shot(page, '27-s10-before-run', 'hub-card-results')
  await L.goSection(ctx, 'Scenarios & optimisation')
  await shot(page, '27-s8-goal')
  await L.goSection(ctx, 'Readiness and run')
  await page.getByTestId('hub-run-solve').click()
  await results(ctx)
  await shot(page, '27-s10-lopf-running', 'hub-card-results')
  await page.getByTestId('hub-plant-net-revenue').and(page.locator('[data-state="ready"]')).waitFor({ timeout: 300000 })
  await shot(page, '27-s10-after-lopf-ic-idle', 'hub-card-results')
  await page.getByTestId('hub-card-results').getByTestId('ic-run').click()
  await page.waitForTimeout(150)
  await page.getByTestId('hub-card-results').screenshot({ path: path.join(OUT, '27-s10-ic-busy.png') })
  console.log('shot 27-s10-ic-busy')
  await page.getByTestId('hub-plant-npv').and(page.locator('[data-state="ready"],[data-state="unavailable"]')).waitFor({ timeout: 300000 })
  await shot(page, '27-s10-after-both', 'hub-card-results')
  const tile = page.locator('[data-testid^="hub-chapter-investment"]').first()
  if (await tile.count()) { await tile.scrollIntoViewIfNeeded(); await shot(page, '27-investment-tile-no-reload', 'hub-chapter-investment') }
  else console.log('no investment tile testid found')
  // An edit after both runs: one generator's marginal cost, through the API the Expert table uses.
  const gens = await (await L.api(ctx, 'GET', '/api/network/generators')).json()
  const rows = Array.isArray(gens) ? gens : gens.rows ?? gens.items ?? []
  console.log('generators', rows.map(r => r.name).join(', '))
  const g = rows.find(r => r.name !== 'grid') ?? rows[0]
  const edit = await L.api(ctx, 'PUT', `/api/network/generators/${encodeURIComponent(g.name)}`, { ...g, marginal_cost: Number(g.marginal_cost ?? 0) + 0.5 })
  console.log('edited', g.name, edit.status(), edit.ok() ? '' : (await edit.text()).slice(0, 300))
  await page.reload()
  await L.chooseMode(ctx, 'Guided')
  await page.waitForTimeout(1500)
  await results(ctx)
  await page.getByTestId('hub-plant-net-revenue').and(page.locator('[data-state="stale"]')).waitFor({ timeout: 30000 }).catch(() => console.log('net revenue not stale'))
  await shot(page, '27-s10-out-of-date', 'hub-card-results')
  await context.close()
  const load = await open('Island Microgrid')
  await results(load.ctx)
  await shot(load.page, '27-load-template-s10-regression', 'hub-card-results')
  await load.context.close()
  console.log('shots in', OUT)
} catch (e) { failed = true; console.error(e) } finally { await browser.close(); await L.stopBackend(child) }
process.exit(failed ? 1 : 0)
