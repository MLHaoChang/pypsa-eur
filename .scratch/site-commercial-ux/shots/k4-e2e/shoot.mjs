// SCU 04 K4 box 3, end to end in the real app (dev API :8000, Vite :5173):
// a data-centre project from the template, its site anchor set (the solve
// refuses an unlocated site), then in the UI: section 7e, add a landlord and a
// tenant, split the energy bill 70/30, save; solve and run the investment case
// (the API calls the Run buttons make); then Results "NPV by party".
//   NODE_PATH=$(npm root -g) OUT=<dir> THEME=light node shoot.mjs
// Then: scripts/coord/shots.sh <dir>/*.png and read the .small.png.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5173'
const OUT = process.env.OUT ?? '.'
const THEME = process.env.THEME || 'light'
const PROJECT = process.env.PROJECT ?? `DC party board ${Date.now() % 100000}`
const pw = fs.readFileSync(process.env.PWFILE ??
  path.join(os.homedir(), '.local/share/PyPSA Studio/dev-admin-password'), 'utf8').trim()
fs.mkdirSync(OUT, { recursive: true })

const b = await chromium.launch()
let p
try {
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1200 }, deviceScaleFactor: 1 })
  p = await ctx.newPage()
  await p.goto(`${BASE}/`)
  await p.getByLabel('Email').fill('admin@example.com')
  await p.getByLabel('Password').fill(pw)
  await p.getByRole('button', { name: 'Sign in' }).click()
  await p.waitForTimeout(1500)
  const csrf = (await ctx.cookies()).find(c => c.name === 'pypsa_gui_csrf')?.value
  const H = { 'X-CSRF-Token': csrf, Origin: BASE }
  const api = async (method, url, data, params) => {
    const r = await p.request.fetch(`${BASE}/api${url}`, { method, headers: H, data, params })
    if (r.status() >= 300) throw new Error(`${method} ${url}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
    return r.json()
  }
  const poll = async (url, done, ms = 900000) => {
    const end = Date.now() + ms
    for (;;) {
      const s = await api('GET', url)
      if (done(s)) return s
      if (Date.now() > end) throw new Error(`timeout ${url}`)
      await p.waitForTimeout(2000)
    }
  }
  // The project, from the data-centre template, with its site located.
  await api('POST', `/projects/from_template/eh_datacenter`, undefined, { name: PROJECT })
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`)
  const rev = (await api('GET', `/projects/${encodeURIComponent(PROJECT)}/site-anchor`)).revision
  await api('PUT', `/projects/${encodeURIComponent(PROJECT)}/site-anchor`,
            { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: rev })
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`, undefined, { force: true, rebind: true })

  await p.goto(`${BASE}/`)
  await p.getByRole('link', { name: new RegExp(PROJECT) }).first().click()
  const toggle = p.getByRole('button', { name: /^Switch to (light|dark) theme$/ }).first()
  await toggle.waitFor({ timeout: 30000 })
  if (await toggle.getAttribute('aria-label') === `Switch to ${THEME} theme`) await toggle.click()
  const guided = p.getByRole('button', { name: 'Guided', exact: true })
  if (await guided.count()) await guided.first().click()
  const rail = p.getByTestId('hub-rail')
  await rail.waitFor({ timeout: 30000 })
  const skip = p.getByRole('button', { name: 'Skip tour' })
  await skip.waitFor({ timeout: 8000 }).then(() => skip.click()).catch(() => {})
  if (process.env.DEBUG) console.log('rail:', JSON.stringify(await rail.getByRole('button').evaluateAll(es => es.map(e => e.getAttribute('aria-label') || e.innerText))))
  await rail.getByRole('button', { name: /^Commercial & parties/ }).first().click()
  await p.getByTestId('commercial-block-parties').waitFor({ timeout: 30000 })
  await p.getByTestId('commercial-edit-parties').evaluate(el => { el.open = true })
  const designer = p.getByTestId('vf-designer')
  await designer.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1000)

  const TOAST = '[role="status"][aria-live]'
  const shot = async (name, el) => {
    await p.waitForFunction(sel => ![...document.querySelectorAll(sel)].some(e => e.innerText.trim()),
                            TOAST, { timeout: 20000 }).catch(() => console.log(`${name}: a toast is still up`))
    await el.evaluate(e => e.scrollIntoView({ block: 'center' }))
    await p.waitForTimeout(300)
    const box = await el.boundingBox()
    const clip = { x: Math.max(box.x - 8, 0), y: Math.max(box.y - 8, 0), width: box.width + 16, height: box.height + 16 }
    await p.screenshot({ path: path.join(OUT, name), clip, animations: 'disabled' })
    console.log(path.join(OUT, name))
  }

  // Add a landlord and a tenant.
  const rows = async () => designer.getByLabel(/^Participant \d+ id$/).count()
  for (const [id, name, role] of [['landlord', 'Landlord', 'landlord'], ['tenant', 'Tenant', 'tenant']]) {
    await designer.getByRole('button', { name: 'Add participant' }).click()
    const n = await rows()
    await designer.getByLabel(`Participant ${n} id`).fill(id)
    await designer.getByLabel(`Participant ${n} name`).fill(name)
    await designer.getByLabel(`Participant ${n} role`).selectOption(role)
  }
  // Split the whole energy bill 70 / 30.
  const splits = p.getByTestId('party-board-splits')
  await splits.getByLabel('Split a stream').selectOption('bill')
  await splits.getByRole('button', { name: 'Add split' }).click()
  const row = splits.getByTestId('split-row-bill')
  for (const [who, pct] of [[/^site share/, '0'], [/^Landlord share/, '70'], [/^Tenant share/, '30']]) {
    await row.getByLabel(who).fill(pct)
  }
  console.log('total:', await splits.getByTestId('split-total-bill').innerText())
  await designer.getByRole('button', { name: 'Save participants' }).click()
  await p.waitForTimeout(2000)
  await shot(`k4-e2e-1-board-70-30-saved-${THEME}.png`, designer.locator('section[aria-labelledby="vf-d-splits"]'))
  const vf = await api('GET', '/simulation/commercial/value_flows')
  console.log('stored splits:', JSON.stringify(vf.value_flows.splits))

  // Run: the solve, then the investment case.
  await api('POST', '/simulation/run')
  const st = await poll('/simulation/status', s => !['running', 'queued'].includes(s.status))
  console.log('solve:', st.status)
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`, undefined, { force: true, rebind: true })
  await api('POST', '/results/investment_case', {})
  const rec = await poll('/results/investment_case', s => s.status !== 'running')
  console.log('case:', rec.status)
  const rep = await api('GET', '/results/investment_case/report', undefined, { detail: 'full' })
  console.log('party_npv:', JSON.stringify(rep.sections?.participants?.payload?.party_npv))

  // Results: NPV by party.
  await p.reload()
  await rail.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1000)
  await rail.getByRole('button', { name: /^Results/ }).first().click()
  await p.waitForTimeout(1500)
  // The Investment card's "Open the detail" opens the investment case.
  await p.getByText('Open the detail', { exact: true }).first().click()
  await p.waitForTimeout(2500)
  // Participants: who pays whom, with the 70 / 30 bill legs.
  const vfTable = p.getByTestId('vf-table')
  await vfTable.waitFor({ timeout: 60000 })
  await shot(`k4-e2e-2-who-pays-whom-${THEME}.png`, vfTable)
  await p.getByRole('tab', { name: 'Investment case', exact: true }).last().click()
  await p.waitForTimeout(2000)
  const npv = p.getByTestId('ic-party-npv')
  await npv.waitFor({ timeout: 60000 }).catch(async () => {
    await p.screenshot({ path: path.join(OUT, 'debug-results.png') })
    throw new Error('NPV by party not found')
  })
  console.log('NPV by party:', (await npv.innerText()).replace(/\s+/g, ' '))
  await shot(`k4-e2e-3-npv-by-party-${THEME}.png`, npv)
} catch (e) {
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw e
} finally {
  await b.close()
}
