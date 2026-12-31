// One real run of the integrated design through the pages: goal, run, result, use. node real.mjs <template card> <out> [form]
import fs from 'node:fs/promises'
const root = process.env.ROOT
const L = await import(`${root}/pypsa-gui/frontend/scripts/template-journeys-lib.mjs`)
const [card, out, form] = process.argv.slice(2)
await fs.mkdir(out, { recursive: true })
const storage = await L.tmpdir('real-design-')
const { child, base, credentials_file } = await L.startBackend(storage)
const browser = await L.openBrowser()
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 })
await context.addInitScript(() => {
  const getItem = Storage.prototype.getItem
  Storage.prototype.getItem = function (key) { return typeof key === 'string' && key.startsWith('pypsa-guide-offered:hub_design:') ? '1' : getItem.call(this, key) }
})
const page = await context.newPage()
const bad = []
page.on('pageerror', e => bad.push(`pageerror ${e.message}`))
page.on('response', r => { if (r.status() >= 400 && r.url().includes('/api/')) bad.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`) })
const say = (t, x) => console.log(`\n## ${t}\n${String(x).replace(/\n+/g, ' | ').slice(0, 3500)}`)
const pic = n => page.screenshot({ path: `${out}/${n}.png`, fullPage: true })
try {
  await L.signIn(context, page, base, credentials_file)
  const ctx = L.newContext({ page, context, base, out, template: card, mode: 'short' })
  const name = await L.createFromTemplate(ctx, card, form === 'dc' ? { form: async p => { await p.getByTestId('dc-form-create').click() } } : {})
  await L.goSection(ctx, 'Scenarios & optimisation')
  const goal = page.locator('#integrated-goal-card')
  await goal.waitFor({ timeout: 60000 })
  await page.getByTestId('integrated-goal-sentence').waitFor({ timeout: 60000 })
  say('GOAL', await goal.innerText()); await pic('1-goal')
  await L.goSection(ctx, 'Readiness and run')
  const run = page.locator('section[aria-labelledby="integrated-run"]')
  await run.waitFor({ timeout: 60000 })
  say('RUN before', await run.innerText()); await pic('2-run-before')
  const start = page.getByRole('button', { name: 'Run the integrated design' })
  for (let i = 0; i < 60 && !(await start.isEnabled()); i++) await page.waitForTimeout(500)
  say('start enabled', await start.isEnabled())
  if (!(await start.isEnabled())) throw new Error('cannot start')
  const t0 = Date.now(); await start.click()
  await page.getByTestId('integrated-run-steps').waitFor({ timeout: 90000 })
  await page.waitForTimeout(8000); say('RUN during', await page.getByTestId('integrated-run-steps').innerText()); await pic('3-run-during')
  const see = page.getByRole('button', { name: /See the result/ }), ended = page.getByTestId('integrated-run-ended')
  await see.or(ended).first().waitFor({ timeout: 6000000 })
  say(`RUN after ${Math.round((Date.now() - t0) / 1000)} s`, await run.innerText()); await pic('4-run-after')
  await see.click()
  await page.getByTestId('design-answer').waitFor({ timeout: 60000 })
  await page.waitForTimeout(1500)
  say('RESULT', await page.getByTestId('design-answer').innerText()); await pic('5-result')
  const data = await (await L.api(ctx, 'GET', `/api/projects/${encodeURIComponent(name)}/integrated-design`)).json().catch(e => String(e))
  await fs.writeFile(`${out}/result.json`, JSON.stringify(data, null, 1))
  const use = page.getByRole('button', { name: 'Use this design' }).first()
  await use.click(); await page.getByRole('dialog').waitFor({ timeout: 60000 }); await page.waitForTimeout(3000)
  say('USE list', await page.getByRole('dialog').innerText()); await pic('6-use')
  const yes = page.getByRole('dialog').getByRole('button', { name: /^(Use|Put)/ }).last()
  if (await yes.isEnabled()) { await yes.click(); await page.getByTestId('design-taken').waitFor({ timeout: 120000 }); say('USED', await page.getByTestId('design-taken').innerText()); await pic('7-used') }
} catch (e) { say('STOPPED', e.message); await pic('stopped').catch(() => {}) }
finally { say('server/page errors', bad.join('\n') || 'none'); await fs.copyFile(`${storage}/backend.log`, `${out}/backend.log`).catch(() => {}); await browser.close(); await L.stopBackend(child) }
