// SCU 15d, the scenario columns end to end in the real app (rig API :8010, Vite :5180), after the K4 rig:
// the same data-centre project plus a 20 MW PV at the MV bus (so the design cuts grid
// import), a 70/30 bill split, a solved case; Results > Investment case > "My view":
// each party, then a second scenario (PV 40 MW) for the scenario columns.
// The K4 header follows.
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
const PROJECT = process.env.PROJECT ?? `DC K5 view ${Date.now() % 100000}`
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
    const t = await r.text(); return t ? JSON.parse(t) : null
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

  // The grid supply is free in the template, so a PV ties with it in the LP: price its
  // energy (the commodity the bill's energy line reads), then the PV displaces import.
  await api('PUT', '/network/generators/grid_supply', { name: 'grid_supply', bus: 'grid', marginal_cost: 60 })
  await api('POST', '/network/generators', { name: 'pv_k5', bus: 'dc_mv', carrier: 'solar', p_nom: 20, p_max_pu: 0.4, marginal_cost: 0, build_year: 2030, overnight_cost: 900000, capital_cost: 80000, lifetime: 25 })
  // The template's idle storage units write all-zero dispatch columns that a save drops, so a reopened
  // case reads out of date (.scratch/dispatch-digest-save-roundtrip, open): this rig removes them, so the
  // scenario columns are checked on a project whose save round-trips.
  const gone = (await api('GET', '/network/storage_units')).map(x => x.name)
  for (const u of gone) await api('DELETE', `/network/storage_units/${u}`)
  // The stored owners still name them, and the case refuses an owner asset not in the network.
  { const v0 = await api('GET', '/simulation/commercial/value_flows')
    await api('PUT', '/simulation/commercial/value_flows', { value_flows: { ...v0.value_flows, asset_owners: v0.value_flows.asset_owners.filter(o => !gone.includes(o.asset_id)) } }) }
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
  // The new PV is the site's asset (the designer lists it; the template's stored owners predate it).
  await designer.getByLabel('Owner of Generator pv_k5').selectOption('site')
  await designer.getByRole('button', { name: 'Save participants' }).click()
  await p.waitForTimeout(2000)
  await shot(`k5-e2e-0-board-70-30-saved-${THEME}.png`, designer.locator('section[aria-labelledby="vf-d-splits"]'))
  const vf = await api('GET', '/simulation/commercial/value_flows')
  console.log('owners:', JSON.stringify(vf.value_flows.asset_owners), 'owner:', JSON.stringify(vf.value_flows.owner ?? vf.value_flows.participants?.map(p => [p.id, p.role])))
  console.log('vf after put:', JSON.stringify(vf.value_flows).slice(0, 700))
  console.log('stored splits:', JSON.stringify(vf.value_flows.splits))

  // A branch taken now, before the base is solved, has no stored case: the view names it as not shown.
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}/scenarios`, { name: `${PROJECT} draft`, scenario_type: 'scenario' })

  // Run: the solve, then the investment case.
  await api('POST', '/simulation/run')
  const st = await poll('/simulation/status', s => !['running', 'queued'].includes(s.status))
  console.log('solve:', st.status)
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`, undefined, { force: true, rebind: true })
  await api('POST', '/results/investment_case', {})
  const rec = await poll('/results/investment_case', s => s.status !== 'running')
  console.log('case:', rec.status, JSON.stringify(rec).slice(0, 900))
  const rep = await api('GET', '/results/investment_case/report', undefined, { detail: 'full' })
  console.log('gens:', JSON.stringify((await api('GET', '/network/generators')).map(g => [g.name, g.p_nom, g.marginal_cost])))
  console.log('party_npv:', JSON.stringify(rep.sections?.participants?.payload?.party_npv))

  // Results: the party view.
  await p.goto(`${BASE}/`)
  await p.getByRole('link', { name: new RegExp(PROJECT + '$') }).first().click()
  await rail.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1000)
  await rail.getByRole('button', { name: /^Results/ }).first().click()
  await p.waitForTimeout(1500)
  await p.getByText('Open the detail', { exact: true }).first().click()
  await p.waitForTimeout(2500)
  await p.getByRole('tab', { name: 'Investment case', exact: true }).last().click()
  await p.waitForTimeout(2000)
  const npv = p.getByTestId('ic-party-npv')
  await npv.waitFor({ timeout: 60000 })
  console.log('NPV by party:', (await npv.innerText()).replace(/\s+/g, ' '))
  await shot(`k5-e2e-1-npv-by-party-${THEME}.png`, npv)
  const view = p.getByTestId('ic-party-view')
  await view.waitFor({ timeout: 30000 })
  const sel = p.getByTestId('ic-party-view-select')
  let n = 2
  for (const v of ['landlord', 'tenant']) {
    await sel.selectOption(v)
    await p.waitForTimeout(2500)
    console.log(v, 'view:', (await view.innerText()).replace(/\s+/g, ' '))
    await shot(`k5-e2e-${n++}-my-view-${v}-${THEME}.png`, view)
  }
  await sel.selectOption({ index: (await sel.locator('option').count()) - 1 })
  await p.waitForTimeout(800)
  console.log('owner view:', (await view.innerText()).replace(/\s+/g, ' '))
  await shot(`k5-e2e-${n++}-my-view-owner-${THEME}.png`, view)
  // Scenarios (15d): a plain branch of the solved base with a 40 MW PV, solved, its case run;
  // a second branch taken before the base was solved. The scenario columns list the first (its own tenant
  // NPV beside the base's), and name the second as not shown, with why.
  const SC = `${PROJECT} PV 40`
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}/scenarios`, { name: SC, scenario_type: 'scenario' })
  await api('POST', `/projects/${encodeURIComponent(SC)}`, undefined, { force: true, rebind: true })
  await api('PUT', '/network/generators/pv_k5', { name: 'pv_k5', bus: 'dc_mv', p_nom: 40, p_max_pu: 0.4, marginal_cost: 0, carrier: 'solar', build_year: 2030, overnight_cost: 900000, capital_cost: 80000, lifetime: 25 })
  await api('POST', '/simulation/run')
  await poll('/simulation/status', s => !['running', 'queued'].includes(s.status))
  await api('POST', '/results/investment_case', {})
  const rec2 = await poll('/results/investment_case', s => s.status !== 'running')
  const rep2 = await api('GET', '/results/investment_case/report', undefined, { detail: 'full' })
  console.log('scenario case:', rec2.status, JSON.stringify(rep2.sections?.participants?.payload?.party_npv))
  await api('POST', `/projects/${encodeURIComponent(SC)}`, undefined, { force: true })  // save the scenario's own solve and case

  await p.goto(`${BASE}/`)
  await p.getByRole('link', { name: new RegExp(PROJECT + '$') }).first().click()
  await rail.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1000)
  await rail.getByRole('button', { name: /^Results/ }).first().click()
  await p.waitForTimeout(1500)
  await p.getByText('Open the detail', { exact: true }).first().click()
  await p.waitForTimeout(2500)
  await p.getByRole('tab', { name: 'Investment case', exact: true }).last().click()
  const view2 = p.getByTestId('ic-party-view')
  await view2.waitFor({ timeout: 60000 })
  await p.getByTestId('ic-party-view-select').selectOption('tenant')
  const across = p.getByTestId('ic-party-view-scenarios')
  await across.waitFor({ timeout: 60000 })
  await p.waitForTimeout(800)
  console.log('across:', (await across.innerText()).replace(/\s+/g, ' '))
  await shot(`k5d-across-scenarios-tenant-${THEME}.png`, across)
  console.log('party-scenarios tenant', JSON.stringify(await api('GET', '/results/party-scenarios', undefined, { party: 'tenant' })))
} catch (e) {
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw e
} finally {
  await b.close()
}
