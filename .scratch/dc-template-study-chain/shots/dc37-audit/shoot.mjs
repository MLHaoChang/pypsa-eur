// DC 37 audit, real app (dev API :8000, Vite :5173). A data-centre template project, a three-futures
// scenario bundle run (BUNDLE=1 ... ) leaves each future with a started chain; OPEN=<future name> opens it.
// Guided stepper (hub Results card) next to the Expert workspace (Results page): stage rows, to-check items, run buttons.
//   BUNDLE=1 NOSOLVE=1 ONLYAPI=1 node shoot.mjs   (once, makes the bundle)   then
//   OPEN="<project>-future-1" THEME=light|dark OUT=<dir> NODE_PATH=$(npm root -g) node shoot.mjs
import { createRequire } from 'node:module'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5173'
const OUT = process.env.OUT ?? '.'
const THEME = process.env.THEME || 'light'
const PROJECT = process.env.OPEN ?? process.env.PROJECT ?? `DC37 audit ${Date.now() % 100000}`
const pw = fs.readFileSync(path.join(os.homedir(), '.local/share/PyPSA Studio/dev-admin-password'), 'utf8').trim()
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
  if (!process.env.OPEN) {
  await api('POST', `/projects/from_template/eh_datacenter`, undefined, { name: PROJECT })
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`)
  const rev = (await api('GET', `/projects/${encodeURIComponent(PROJECT)}/site-anchor`)).revision
  await api('PUT', `/projects/${encodeURIComponent(PROJECT)}/site-anchor`,
            { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: rev })
  await api('POST', `/projects/${encodeURIComponent(PROJECT)}`, undefined, { force: true, rebind: true })

  if (!process.env.NOSOLVE) {
    await api('POST', '/simulation/run')
    for (;;) {
      const st = await api('GET', '/simulation/status')
      if (!['running', 'queued'].includes(st.status)) { console.log('solve:', st.status); break }
      await p.waitForTimeout(2000)
    }
    await api('POST', `/projects/${encodeURIComponent(PROJECT)}`, undefined, { force: true, rebind: true })
  }
  if (process.env.BUNDLE) {
    const pn = encodeURIComponent(PROJECT)
    console.log('bundle create:', JSON.stringify(await api('POST', `/projects/${pn}/scenario-bundle`, { forks: [{ load_growth: 0.9 }, { load_growth: 1.0 }, { load_growth: 1.2 }] })).slice(0, 200))
    console.log('bundle run:', JSON.stringify(await api('POST', `/projects/${pn}/scenario-bundle/run`)).slice(0, 200))
    await p.waitForTimeout(8000)
    console.log('chain:', JSON.stringify(await api('GET', `/projects/${pn}/study-chain`)).slice(0, 400))
    if (process.env.ONLYAPI) process.exit(0)
  }
  }
  await p.goto(`${BASE}/`)
  if (process.env.OPEN) {
    const bd = await api('GET', `/projects/${encodeURIComponent(process.env.OPEN.replace(/-future-\d$/, ''))}/scenario-bundle`)
    const id = bd.forks.find(f => f.name === PROJECT).project_id
    await p.goto(`${BASE}/app?project=${id}`)
  } else await p.getByRole('link', { name: new RegExp(PROJECT) }).first().click()
  const toggle = p.getByRole('button', { name: /^Switch to (light|dark) theme$/ }).first()
  await toggle.waitFor({ timeout: 30000 })
  if (await toggle.getAttribute('aria-label') === `Switch to ${THEME} theme`) await toggle.click()
  const skip = p.getByRole('button', { name: 'Skip tour' })
  await skip.waitFor({ timeout: 8000 }).then(() => skip.click()).catch(() => {})

  const shot = async (name, el) => {
    await el.evaluate(e => e.scrollIntoView({ block: 'start' }))
    await p.waitForTimeout(400)
    const box = await el.boundingBox()
    const clip = { x: Math.max(box.x - 8, 0), y: Math.max(box.y - 8, 0), width: box.width + 16, height: Math.min(box.height + 16, 1150) }
    await p.screenshot({ path: path.join(OUT, name), clip, animations: 'disabled' })
    console.log(path.join(OUT, name))
  }
  const dump = async (root) => root.evaluate(el => {
    const rows = [...el.querySelectorAll('[data-testid^="stage-"]')]
      .filter(e => /^stage-[a-z_0-9]+$/.test(e.dataset.testid))
    return rows.map(r => ({
      stage: r.dataset.testid.slice(6),
      text: r.innerText.replace(/\s+/g, ' ').trim(),
      items: [...r.querySelectorAll('[data-testid="section-item"]')].map(l => l.innerText.replace(/\s+/g, ' ').trim()),
      buttons: [...r.querySelectorAll('button')].map(x => (x.getAttribute('aria-label') || x.innerText).trim()),
    }))
  })

  // Guided: the hub's Results card.
  const guided = p.getByRole('button', { name: 'Guided', exact: true })
  if (await guided.count()) await guided.first().click()
  const rail = p.getByTestId('hub-rail'); await rail.waitFor({ timeout: 30000 })
  if (!process.env.OPEN) await rail.getByRole('button', { name: /^Readiness/ }).first().click()
  const start = p.getByTestId('hub-run-start')
  if (!process.env.NORUN && !process.env.BUNDLE && !process.env.OPEN) await start.first().click()
  await rail.getByRole('button', { name: /^Results/ }).first().click()
  const stepper = p.getByTestId('study-chain-stepper'); await stepper.waitFor({ timeout: Number(process.env.WAITCHAIN ?? 30000) })
  await p.waitForTimeout(Number(process.env.SETTLE ?? 20000))
  const g = await dump(stepper)
  await shot(`dc37-audit-guided-${THEME}.png`, stepper)

  // Expert: the Results page.
  const expert = p.getByRole('button', { name: 'Expert', exact: true })
  if (await expert.count()) await expert.first().click()
  await p.waitForTimeout(1500)
  if (process.env.DEBUG) console.log('nav:', JSON.stringify(await p.getByRole('navigation').first().innerText().catch(() => '')))
  let ws = p.getByTestId('study-chain-workspace')
  if (!(await ws.count())) {
    await p.getByRole('link', { name: /^Results/ }).first().click().catch(() => {})
    await p.getByRole('button', { name: /^Results/ }).first().click().catch(() => {})
  }
  await ws.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1500)
  const e = await dump(ws)
  await shot(`dc37-audit-expert-${THEME}.png`, ws)

  const header = await p.getByRole('button', { name: /run study/i }).evaluateAll(es => es.map(x => x.innerText.trim()))
  const out = { guided: g, expert: e, expertRunStudyButtonsOnPage: header }
  fs.writeFileSync(path.join(OUT, `dump-${THEME}.json`), JSON.stringify(out, null, 1))
  const gs = g.map(r => r.stage), es = e.map(r => r.stage)
  console.log('guided stages:', gs.join(','))
  console.log('expert stages:', es.join(','))
  console.log('in guided not expert:', gs.filter(s => !es.includes(s)))
  console.log('expert stage cards with a run-like button:', e.filter(r => r.buttons.some(t => /run|start|solve/i.test(t))).map(r => [r.stage, r.buttons]))
  console.log('guided stage cards with a run-like button:', g.filter(r => r.buttons.some(t => /run|start|solve/i.test(t))).map(r => [r.stage, r.buttons]))
  console.log('Run study buttons on Expert page:', header)
} catch (err) {
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw err
} finally {
  await b.close()
}
