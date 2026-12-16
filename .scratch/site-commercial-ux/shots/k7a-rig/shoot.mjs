// K7a shots (PR #2799): section 7b, Contracts & PPAs, in Expert mode (Economics panel).
// Needs the seeded backend on :8010 and Vite on :5180 (run.sh starts both).
//   NODE_PATH=$(npm root -g) PWFILE=<app-data>/dev-admin-password OUT=<dir> node shoot.mjs
// THEME=light|dark (default light). Writes k7a-ppa-eligible.png, k7a-refusal.png,
// k7a-refused-chip.png, k7a-ppa-ineligible.png, k7a-dr-loads.png. Each shot is clipped to the editor inside its scroll
// panel, so the status bar ("LP objective: —", bottom right) is never in it.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5180'
const PROJECT = process.env.K7A_SHOTS_PROJECT ?? 'Edge Site'
const OUT = process.env.OUT ?? '.'
const THEME = process.env.THEME || 'light'
const pw = fs.readFileSync(process.env.PWFILE, 'utf8').trim()
fs.mkdirSync(OUT, { recursive: true })

const b = await chromium.launch()
let p
try {
  p = await b.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 })
  await p.goto(`${BASE}/`)
  await p.getByLabel('Email').fill('admin@example.com')
  await p.getByLabel('Password').fill(pw)
  await p.getByRole('button', { name: 'Sign in' }).click()
  await p.getByRole('link', { name: new RegExp(PROJECT) }).first().click()
  await p.getByRole('button', { name: 'Expert', exact: true }).click()
  const toggle = p.getByRole('button', { name: /^Switch to (light|dark) theme$/ }).first()
  if (await toggle.getAttribute('aria-label') === `Switch to ${THEME} theme`) await toggle.click()
  await p.getByRole('button', { name: 'Economics', exact: true }).first().click()
  // The panel slides in: click the tab until it is the selected one.
  const tab = p.getByRole('tab', { name: 'Contracts & PPAs' })
  for (let i = 0; i < 10 && await tab.getAttribute('aria-selected') !== 'true'; i++) {
    await tab.click(); await p.waitForTimeout(500)
  }
  const editor = p.getByTestId('contracts-editor')
  await editor.getByTestId('ce-row-3').getByTestId('ce-dispatch-chip').waitFor({ timeout: 30000 })
  // Let any toast ("Expert mode on", …) clear before shooting.
  await p.getByText('Expert mode on').waitFor({ state: 'hidden', timeout: 15000 }).catch(() => {})
  await p.waitForTimeout(800)

  // Clip `from`..`to` (locators) to the visible part of the editor's scroll panel.
  // react-hot-toast (ToasterHost, bottom right) renders each toast as role=status aria-live.
  const TOAST = '[role="status"][aria-live]'
  const shot = async (name, from, to = from) => {
    // Only a toast with words counts: an empty live region (a screen-reader announcer) shows nothing.
    const t = (await p.locator(TOAST).allInnerTexts()).filter(x => x.trim())
    if (t.length) console.log(`${name}: waiting for toast(s) to clear:`, JSON.stringify(t))
    await p.waitForFunction(sel => ![...document.querySelectorAll(sel)].some(e => e.innerText.trim()),
                            TOAST, { timeout: 20000 })
      .catch(() => console.log(`${name}: a toast is still up`))
    await from.evaluate(el => el.scrollIntoView({ block: 'start' }))
    await p.waitForTimeout(300)
    const top = await from.boundingBox()
    const bottom = await to.boundingBox()
    const panel = await editor.evaluate(el => {
      let s = el.parentElement
      while (s && !/(auto|scroll)/.test(getComputedStyle(s).overflowY)) s = s.parentElement
      const r = (s ?? document.documentElement).getBoundingClientRect()
      return { x: r.x, y: r.y, bottom: r.bottom, width: r.width }
    })
    const y = Math.max(top.y - 8, panel.y)
    const clip = { x: panel.x, y, width: panel.width, height: Math.min(bottom.y + bottom.height + 8, panel.bottom) - y }
    await p.screenshot({ path: path.join(OUT, name), clip, animations: 'disabled' })
    console.log(path.join(OUT, name))
  }

  // 3. The list with the refused chip on ppa_wind, and the key that names the chip.
  await shot('k7a-refused-chip.png', editor.getByTestId('ce-dispatch-key'), editor.getByTestId('ce-list'))

  // 1. ppa_solar's form: its dispatch tick is eligible.
  await editor.getByTestId('ce-row-0').getByRole('button', { expanded: false }).first().click()
  await editor.getByTestId('ce-contract-0').getByTestId('ce-dispatch-note').waitFor()
  await shot('k7a-ppa-eligible.png', editor.getByTestId('ce-row-0'))

  // 2. ppa_offsite's form: its seller is not on the party board.
  await editor.getByTestId('ce-row-1').getByRole('button', { expanded: false }).first().click()
  const form = editor.getByTestId('ce-contract-1')
  await form.getByTestId('ce-not-on-board').waitFor()
  // The seller row: its label and its select on one row (same top within a few px).
  const sellerSelect = form.getByRole('combobox', { name: / seller$/ })
  const sellerLabel = form.getByText(/^seller/).first()
  const [lb, sb] = [await sellerLabel.boundingBox(), await sellerSelect.boundingBox()]
  console.log(`seller row: label y=${lb.y.toFixed(1)} h=${lb.height.toFixed(1)}, select y=${sb.y.toFixed(1)} h=${sb.height.toFixed(1)}, `
    + `same row=${Math.abs((lb.y + lb.height / 2) - (sb.y + sb.height / 2)) < sb.height / 2}`)
  await shot('k7a-refusal.png', editor.getByTestId('ce-row-1'))

  // 4. ppa_offtake's form: the site sells, so the rule refuses the dispatch; the buyer is
  // off the board and one asset is gone from the network (both with a Missing link).
  await editor.getByTestId('ce-row-3').getByRole('button', { expanded: false }).first().click()
  await editor.getByTestId('ce-contract-3').getByTestId('ce-not-in-network').waitFor()
  await shot('k7a-ppa-ineligible.png', editor.getByTestId('ce-row-3'))

  // 5. dr_flex's form: its loads picker, the counterparty off the board.
  await editor.getByTestId('ce-row-4').getByRole('button', { expanded: false }).first().click()
  await editor.getByTestId('ce-contract-4').getByRole('checkbox', { name: /site_load/ }).waitFor()
  await shot('k7a-dr-loads.png', editor.getByTestId('ce-row-4'))
} catch (e) {
  // A failed run leaves the page as it was: debug.png (shrink it with shots.sh before reading).
  await p?.screenshot({ path: path.join(OUT, 'debug.png') }).catch(() => {})
  throw e
} finally {
  await b.close()
}
