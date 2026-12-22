// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE shots: node shots.mjs <prototype.html> <outDir> [name filter]. Prints console errors and sideways overflow.
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
const { chromium } = createRequire(import.meta.url)('playwright')
const [html, out, only = ''] = process.argv.slice(2)
fs.mkdirSync(out, { recursive: true })
const B = 'screen=result&version=first&layout=A'
const V = {
  'b1-reached-guided-light': B, 'b1-reached-expert-dark': `${B}&mode=expert&theme=dark`, 'b1-reached-expert-light': `${B}&mode=expert`,
  'b1-curve-first-guided-light': `${B}&layout=B`,
  'b1-running-guided-light': `${B}&state=running`, 'b1-cancelled-expert-dark': `${B}&state=stopped&mode=expert&theme=dark`,
  'b1-failed-guided-dark': `${B}&state=failed&theme=dark`, 'b1-out-of-date-guided-light': `${B}&state=stale`,
  'b1-out-of-date-expert-dark': `${B}&state=stale&mode=expert&theme=dark`, 'b1-not-run-guided-light': `${B}&state=empty`,
  'b1-not-reached-guided-light': `${B}&state=not_reached`, 'b1-check-fails-expert-light': `${B}&state=check_fails&mode=expert`,
  'b2-reached-guided-light': `${B}&version=full`, 'b2-validated-expert-dark': `${B}&version=full&state=validated&mode=expert&theme=dark`,
  'b2-not-reached-expert-light': `${B}&version=full&state=not_reached&mode=expert`, 'b2-running-guided-dark': `${B}&version=full&state=running&theme=dark`,
  'b2-running-expert-light': `${B}&version=full&state=running&mode=expert`, 'b2-cancelled-guided-light': `${B}&version=full&state=stopped`,
  'b2-quick-guided-light': `${B}&version=full&state=quick`,
  'a-guided-1-cost-light': 'screen=goal', 'a-guided-2-reliability-light': 'screen=goal#1', 'a-guided-3-sustainability-dark': 'screen=goal&theme=dark#2',
  'a-guided-4-limits-light': 'screen=goal#3', 'a-guided-5-missing-light': 'screen=goal#4',
  'a-expert-first-light': 'screen=goal&mode=expert', 'a-expert-full-dark': 'screen=goal&mode=expert&theme=dark&version=full',
  'a-run-full-guided-light': 'screen=run&version=full', 'a-run-first-guided-dark': 'screen=run&theme=dark',
}
const browser = await chromium.launch()
await Promise.all([0, 1, 2, 3].map(async w => {
  const page = await browser.newPage({ viewport: { width: Number(process.env.W || 1360), height: 900 } })
  const errs = []; page.on('pageerror', e => errs.push(e.message)); page.on('console', m => m.type() === 'error' && errs.push(m.text()))
  for (const [name, hash] of Object.entries(V).filter(([n]) => n.includes(only)).filter((_, i) => i % 4 === w)) {
    const [q, step] = hash.split('#')
    const params = new URLSearchParams(q); params.set('bar', '0')
    await page.goto('about:blank'); await page.setViewportSize({ width: Number(process.env.W || 1360), height: 900 })
    await page.goto(`file://${path.resolve(html)}#${params}`)
    if (step) await page.locator('ol[aria-label="Parts of the goal"] button').nth(Number(step)).click()
    const h = await page.evaluate(() => { const m = document.querySelector('main'); return m.scrollHeight + 46 })
    await page.setViewportSize({ width: Number(process.env.W || 1360), height: Math.max(700, Math.min(h, 2400)) })
    await page.waitForTimeout(250)
    const over = await page.evaluate(() => { const m = document.querySelector('main'); return m.scrollWidth - m.clientWidth })
    if (over > 0) errs.push(`main overflows sideways by ${over}px`)
    await page.screenshot({ path: path.join(out, `${name}.png`) })
    if (errs.length) console.log(name, errs.splice(0))
  }
}))
await browser.close()
