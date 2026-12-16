// K6a shots: the party template picker and the data centre and C&I templates built on a
// site in the real app (setup.py seeds it): picker, build dialog, board, per theme.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5180'
const PROJECT = process.env.K6A_SHOTS_PROJECT ?? 'Edge Site'
const OUT = process.env.OUT ?? '.'
const THEME = process.env.THEME || 'light'
const pw = fs.readFileSync(process.env.PWFILE, 'utf8').trim()
fs.mkdirSync(OUT, { recursive: true })

const b = await chromium.launch()
let p
try {
  p = await b.newPage({ viewport: { width: 1440, height: 1200 }, deviceScaleFactor: 1 })
  await p.goto(`${BASE}/`)
  await p.getByLabel('Email').fill('admin@example.com')
  await p.getByLabel('Password').fill(pw)
  await p.getByRole('button', { name: 'Sign in' }).click()
  await p.getByRole('link', { name: new RegExp(PROJECT) }).first().click()
  const toggle = p.getByRole('button', { name: /^Switch to (light|dark) theme$/ }).first()
  await toggle.waitFor({ timeout: 30000 })
  if (await toggle.getAttribute('aria-label') === `Switch to ${THEME} theme`) await toggle.click()
  const guided = p.getByRole('button', { name: 'Guided', exact: true })
  if (await guided.count()) await guided.first().click()
  // Guided opens the stepper (with its tour on a fresh profile): skip the tour, then step 7.
  const rail = p.getByTestId('hub-rail')
  await rail.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1000)
  const skip = p.getByRole('button', { name: 'Skip tour' })
  if (await skip.isVisible().catch(() => false)) await skip.click()
  const step7 = rail.getByRole('button', { name: /^Commercial & parties/ })
  console.log('step 7 buttons:', await step7.count())
  await step7.first().click()
  const block = p.getByTestId('commercial-block-parties')
  await block.waitFor({ timeout: 30000 })
  const edit = p.getByTestId('commercial-edit-parties')
  await edit.evaluate(el => { el.open = true })
  const picker = p.locator('section[aria-labelledby="vf-d-template"]')
  await picker.waitFor({ timeout: 30000 })
  await p.waitForTimeout(1200)

  const TOAST = '[role="status"][aria-live]'
  const shot = async (name, el) => {
    await p.waitForFunction(sel => ![...document.querySelectorAll(sel)].some(e => e.innerText.trim()),
                            TOAST, { timeout: 20000 }).catch(() => console.log(`${name}: a toast is still up`))
    const els = Array.isArray(el) ? el : [el]
    await els[els.length - 1].evaluate(e => e.scrollIntoView({ block: 'center' }))
    await p.waitForTimeout(300)
    const boxes = await Promise.all(els.map(e => e.boundingBox()))
    const x0 = Math.min(...boxes.map(b => b.x)), y0 = Math.min(...boxes.map(b => b.y))
    const box = { x: x0, y: y0, width: Math.max(...boxes.map(b => b.x + b.width)) - x0,
                  height: Math.max(...boxes.map(b => b.y + b.height)) - y0 }
    const clip = { x: Math.max(box.x - 8, 0), y: Math.max(box.y - 8, 0), width: box.width + 16, height: box.height + 16 }
    await p.screenshot({ path: path.join(OUT, name), clip, animations: 'disabled' })
    console.log(path.join(OUT, name))
  }

  const designer = p.getByTestId('vf-designer')
  console.log('options:', JSON.stringify(await picker.locator('option').allTextContents()))
  await shot(`k6a-picker-${THEME}.png`, picker)
  const build = async (id, tag) => {
    await picker.getByLabel('Party template').selectOption(id)
    await picker.getByRole('button', { name: 'Build' }).click()
    const dialog = p.getByRole('dialog')
    await dialog.waitFor({ timeout: 30000 })
    await p.waitForTimeout(500)
    console.log(tag, (await dialog.innerText()).replace(/\s+/g, ' ').slice(0, 400))
    return dialog
  }
  // Data centre: no drafts; the board shows the operator, the IT tenant and the bill split.
  let dialog = await build('data_centre', 'dc')
  await shot(`k6a-data-centre-built-${THEME}.png`, dialog)
  await dialog.getByRole('button', { name: 'Use this template' }).click()
  await dialog.waitFor({ state: 'hidden', timeout: 15000 })
  await p.waitForTimeout(800)
  await shot(`k6a-data-centre-board-${THEME}.png`, designer)
  // C&I: the PPA price and the battery service fee are needed before it is used.
  dialog = await build('c_and_i', 'ci')
  await shot(`k6a-c-and-i-needs-a-price-${THEME}.png`, dialog)
  await dialog.getByLabel('Price (EUR/MWh)').fill('60')
  await dialog.getByLabel('Service fee (EUR/yr)').fill('30000')
  await p.waitForTimeout(300)
  await dialog.getByRole('button', { name: 'Save contracts and use' }).click()
  await dialog.waitFor({ state: 'hidden', timeout: 15000 })
  await p.waitForTimeout(800)
  await shot(`k6a-c-and-i-board-${THEME}.png`, designer)
} catch (e) {
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw e
} finally {
  await b.close()
}
