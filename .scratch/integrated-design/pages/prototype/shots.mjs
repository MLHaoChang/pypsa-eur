// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE shots: node shots.mjs <prototype.html> <outDir> [name filter]. Prints console errors and sideways overflow.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
const { chromium } = createRequire(import.meta.url)('playwright')
const [html, out, only = ''] = process.argv.slice(2)
fs.mkdirSync(out, { recursive: true })
const R = 'screen=result&version=first', F = 'screen=result&version=full', X = '&mode=expert', D = '&theme=dark'
const V = {
  'b1-found-guided-light': R, 'b1-found-expert-light': `${R}${X}`, 'b1-found-expert-dark': `${R}${X}${D}`,
  'b1-running-guided-light': `${R}&state=running`, 'b1-cancelled-expert-dark': `${R}&state=stopped${X}${D}`,
  'b1-failed-guided-dark': `${R}&state=failed${D}`, 'b1-out-of-date-guided-light': `${R}&state=stale`,
  'b1-out-of-date-expert-dark': `${R}&state=stale${X}${D}`, 'b1-not-run-guided-light': `${R}&state=empty`,
  'b1-not-reached-guided-light': `${R}&state=not_reached`, 'b1-check-fails-expert-light': `${R}&state=check_fails${X}`,
  'b2-reached-guided-light': F, 'b2-validated-expert-dark': `${F}&state=validated${X}${D}`, 'b2-not-decided-guided-light': `${F}&state=undecided`,
  'b2-not-reached-expert-light': `${F}&state=not_reached${X}`, 'b2-running-guided-dark': `${F}&state=running${D}`,
  'b2-cancelled-guided-light': `${F}&state=stopped`, 'b2-quick-guided-light': `${F}&state=quick`,
  's-microgrid-first-guided-light': `${R}&site=microgrid`, 's-microgrid-full-guided-light': `${F}&site=microgrid`, 's-microgrid-full-expert-dark': `${F}&site=microgrid${X}${D}`,
  's-hydrogen-first-guided-light': `${R}&site=hydrogen`, 's-hydrogen-full-guided-light': `${F}&site=hydrogen`, 's-hydrogen-full-expert-dark': `${F}&site=hydrogen${X}${D}`,
  's-staged-first-guided-light': `${R}&site=dc_staged`, 's-staged-full-guided-light': `${F}&site=dc_staged`, 's-staged-full-expert-dark': `${F}&site=dc_staged${X}${D}`,
  's-hybrid-full-guided-light': `${F}&site=hybrid`, 's-ammonia-staged-full-guided-light': `${F}&site=ammonia`, 's-concentrator-staged-full-guided-light': `${F}&site=concentrator`,
  'a-guided-1-cost-light': 'screen=goal', 'a-guided-2-reliability-light': 'screen=goal#1', 'a-guided-3-sustainability-dark': 'screen=goal&theme=dark#2',
  'a-guided-4-limits-light': 'screen=goal#3', 'a-guided-5-missing-light': 'screen=goal#4',
  'a-expert-first-light': 'screen=goal&mode=expert', 'a-expert-full-dark': 'screen=goal&mode=expert&theme=dark&version=full',
  'a-microgrid-expert-light': 'screen=goal&mode=expert&site=microgrid', 'a-hydrogen-guided-2-reliability-light': 'screen=goal&site=hydrogen#1',
  'a-hydrogen-expert-full-dark': 'screen=goal&mode=expert&theme=dark&version=full&site=hydrogen', 'a-staged-guided-2-reliability-light': 'screen=goal&site=dc_staged#1',
  'a-run-full-guided-light': 'screen=run&version=full', 'a-run-first-guided-dark': 'screen=run&theme=dark',
}
const browser = await chromium.launch()
await Promise.all([0, 1, 2, 3, 4, 5, 6, 7].map(async w => {
  const page = await browser.newPage({ viewport: { width: Number(process.env.W || 1360), height: 900 } })
  const errs = []; page.on('pageerror', e => errs.push(e.message)); page.on('console', m => m.type() === 'error' && errs.push(m.text()))
  for (const [name, hash] of Object.entries(V).filter(([n]) => n.includes(only)).filter((_, i) => i % 8 === w)) {
    const [q, step] = hash.split('#')
    const params = new URLSearchParams(q); params.set('bar', '0')
    await page.goto('about:blank'); await page.setViewportSize({ width: Number(process.env.W || 1360), height: 900 })
    await page.goto(`file://${path.resolve(html)}#${params}`)
    if (step) await page.locator('ol[aria-label="Parts of the goal"] button').nth(Number(step)).click()
    const h = await page.evaluate(() => { const m = document.querySelector('main'); return m.scrollHeight + 46 })
    await page.setViewportSize({ width: Number(process.env.W || 1360), height: Math.max(700, Math.min(h, 3600)) })
    await page.waitForTimeout(250)
    const over = await page.evaluate(() => { const m = document.querySelector('main'); return m.scrollWidth - m.clientWidth })
    if (over > 0) errs.push(`main overflows sideways by ${over}px`)
    await page.screenshot({ path: path.join(out, `${name}.png`) })
    if (errs.length) console.log(name, errs.splice(0))
  }
}))
await browser.close()
