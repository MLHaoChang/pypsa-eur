// K7b shots: the party board's offsite PPA cards in the real app (setup.py seeds them).
// PROJECT=Edge Site: Guided board with the cards, the "not set" card, the jump to 7b and
// Back, then the Expert Parties tab. PROJECT=Empty Site: the empty state.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5180'
const PROJECT = process.env.K7B_SHOTS_PROJECT ?? 'Edge Site'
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
  const offsite = p.locator('section[aria-labelledby="vf-d-offsite"]')
  await offsite.waitFor({ timeout: 30000 })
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

  if (PROJECT === 'Empty Site') {
    await offsite.getByTestId('offsite-empty').waitFor()
    await shot(`k7b-empty-guided-${THEME}.png`, offsite)
  } else {
    await offsite.getByTestId('offsite-card-sleeved_wind').waitFor()
    const cards = await offsite.getByTestId(/^offsite-card-/).evaluateAll(els => els.map(e => e.dataset.testid))
    console.log('cards:', JSON.stringify(cards))
    await shot(`k7b-board-guided-${THEME}.png`, offsite)
    await shot(`k7b-card-not-set-${THEME}.png`, offsite.getByTestId('offsite-card-sleeved_draft'))

    // The one link: 7b opens with that contract, and Back returns to the board.
    await offsite.getByTestId('offsite-card-sleeved_wind').getByRole('button', { name: 'Edit in Contracts & PPAs ›' }).click()
    const ce = p.getByTestId('contracts-editor')
    await ce.waitFor({ timeout: 15000 })
    const opened = ce.locator('[data-testid^="ce-contract-"]').first()
    await opened.waitFor({ timeout: 15000 })
    console.log('7b open contract:', (await opened.innerText()).slice(0, 80).replace(/\s+/g, ' '))
    const back = p.getByRole('button', { name: /^Back to Parties/ }).first()
    await back.waitFor({ timeout: 10000 })
    await shot(`k7b-jump-7b-${THEME}.png`, [back, opened])
    await back.click()
    await offsite.waitFor({ timeout: 15000 })
    console.log('back on the board:', await offsite.isVisible())

    // Expert: the same board on the Parties tab.
    await p.getByRole('button', { name: 'Expert', exact: true }).click()
    await p.waitForTimeout(1000)
    const tab = p.getByRole('tab', { name: 'Parties' })
    for (let i = 0; i < 5 && !(await tab.count()); i++) {
      await p.getByRole('button', { name: 'Economics', exact: true }).last().click()
      await p.waitForTimeout(800)
    }
    for (let i = 0; i < 10 && await tab.getAttribute('aria-selected') !== 'true'; i++) {
      await tab.click(); await p.waitForTimeout(500)
    }
    await p.getByText('Expert mode on').waitFor({ state: 'hidden', timeout: 15000 }).catch(() => {})
    const xOffsite = p.locator('section[aria-labelledby="vf-d-offsite"]')
    await xOffsite.getByTestId('offsite-card-vppa_wind').waitFor({ timeout: 30000 })
    await shot(`k7b-board-expert-${THEME}.png`, xOffsite)
  }
} catch (e) {
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw e
} finally {
  await b.close()
}
