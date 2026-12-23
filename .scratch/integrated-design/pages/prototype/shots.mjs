// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE shots at 2x: node shots.mjs <prototype.html> <outDir> [name filter]. Then scripts/coord/shots.sh on them.
// One crop per block: name -> [hash, what to crop, clicks before it, width].
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
const { chromium } = createRequire(import.meta.url)('playwright')
const [html, out, only = ''] = process.argv.slice(2)
fs.mkdirSync(out, { recursive: true })
const R = 'screen=result', F = `${R}&version=full`, X = '&mode=expert', D = '&theme=dark', G = 'screen=goal'
const block = b => `[data-block=${b}]`, page = 'main > div:last-child', answer = block('verdict'), curve = '[data-chart-frame]:has([data-curve])'
const step = i => [`ol[aria-label="Parts of the goal"] button >> nth=${i}`], outage = (id, before) => [`select[aria-label=Outage]=${id}`, ...(before ? ['button:has-text("Before switching over")'] : [])]
const V = {
  // The first version (P0): the data centre in every state.
  'r1-answer': [R, answer], 'r1-compare': [R, block('compare')], 'r1-upgrades': [R, block('upgrades')], 'r1-curve': [R, curve], 'r1-grid': [R, block('grid')],
  'r1-expert-dark-compare': [R + X + D, block('compare')], 'r1-expert-dark-curve': [R + X + D, curve],
  'r1-other-baseline': [R, block('compare'), ['select >> nth=0=bare']], 'r1-other-set': [R + D, 'main [role=status]:has-text("You are looking")', ['button:has-text("Show as table")', 'button[aria-label^="Show 1 generator + second"]']],
  'r1-not-decided': [`${R}&state=undecided`, answer], 'r1-no-upgrade': [`${R}&state=not_needed`, answer], 'r1-only-sets-that-break-a-rule': [`${R}&state=rule_only${D}`, answer],
  'r1-not-reached': [`${R}&state=not_reached`, answer], 'r1-check-fails': [`${R}&state=check_fails`, answer], 'r1-check-fails-grid-expert-dark': [`${R}&state=check_fails${X}${D}`, block('grid')],
  'r1-running-first': [`${R}&state=running`, page], 'r1-running-earlier-result': [`${R}&state=running_old${D}`, block('progress')], 'r1-cancelled': [`${R}&state=stopped`, block('progress')], 'r1-failed-dark': [`${R}&state=failed${D}`, block('progress')],
  'r1-out-of-date': [`${R}&state=stale`, page], 'r1-not-run': [`${R}&state=empty`, page], 'r1-no-goal': [`${R}&state=no_goal`, page], 'r1-not-covered': [`${R}&site=dc_staged`, page], 'r1-summary-line': [R, page, ['[role=tab]:has-text("Summary")']],
  'r1-1024px': [R, page, [], 1024], 'r1-phone': [R, page, [], 390], 'r1-phone-dark-expert': [R + X + D, page, [], 390],
  // The full version: what the later packages add.
  'r2-goal-reached': [`${F}&state=goal_reached`, answer], 'r2-causes': [F, block('causes')], 'r2-not-validated': [F, answer], 'r2-validated': [`${F}&state=validated`, answer], 'r2-validated-expert-dark': [`${F}&state=validated${X}${D}`, answer], 'r2-validated-phone': [`${F}&state=validated`, answer, [], 390], 'r2-quick-estimate': [`${F}&state=quick`, answer], 'r2-running-dark': [`${F}&state=running_old${D}`, block('progress')],
  'r2-outage-before': [F, block('outage'), outage('t2', true)], 'r2-outage-after': [F, block('outage'), outage('t2')], 'r2-outage-overloaded': [F, block('outage'), outage('t2b')], 'r2-outage-ring-dark': [`${F}&site=concentrator${D}`, block('outage'), outage('r2')],
  // Every other site type.
  's-dc-staged-answer': [`${F}&site=dc_staged`, answer], 's-dc-staged-periods': [`${F}&site=dc_staged`, block('periods')], 's-dc-staged-curve-expert-dark': [`${F}&site=dc_staged${X}${D}`, curve],
  's-microgrid-answer': [`${F}&site=microgrid`, answer], 's-microgrid-not-reached': [`${F}&site=microgrid&state=not_reached`, answer], 's-microgrid-staged-periods': [`${F}&site=microgrid_staged`, block('periods')], 's-microgrid-staged-outage': [`${F}&site=microgrid_staged`, block('outage')],
  's-hydrogen-answer': [`${F}&site=hydrogen`, answer], 's-hydrogen-compare': [`${F}&site=hydrogen`, block('compare')], 's-hydrogen-staged-periods-dark': [`${F}&site=hydrogen_staged${D}`, block('periods')],
  's-hybrid-answer': [`${F}&site=hybrid`, answer], 's-hybrid-compare': [`${F}&site=hybrid`, block('compare')], 's-ammonia-answer': [`${F}&site=ammonia`, answer], 's-ammonia-compare-expert-dark': [`${F}&site=ammonia${X}${D}`, block('compare')], 's-concentrator-answer': [`${F}&site=concentrator`, answer],
  // The goal, and the run.
  'g-1-cost': [G, page, step(0)], 'g-2-reliability': [G, page, step(1)], 'g-3-sustainability-dark': [G + D, page, step(2)], 'g-4-limits': [G, page, step(3)], 'g-5-missing-values': [G, page, step(4)],
  'g-expert': [G + X, page], 'g-expert-microgrid-dark': [`${G}${X}${D}&site=microgrid`, page], 'g-hydrogen-reliability': [`${G}&site=hydrogen`, page, step(1)], 'g-hybrid-reliability': [`${G}&site=hybrid`, page, step(1)], 'g-concentrator-staged-expert': [`${G}${X}&site=concentrator&version=full`, page],
  'g-save-blocked': [G, page, [...step(1), 'input[type=number] >> nth=0=']], 'g-save-makes-out-of-date': [G, page, [...step(1), 'input[type=number] >> nth=0=2']], 'g-phone': [`${G}&site=hydrogen`, page, step(1), 390],
  // The report part.
  'p-first': ['screen=report', '[data-report]'], 'p-full': ['screen=report&version=full', '[data-report]'], 'p-validated': ['screen=report&version=full&state=validated', '[data-report]'], 'p-concentrator-staged': ['screen=report&version=full&site=concentrator', '[data-report]'], 'p-microgrid': ['screen=report&version=full&site=microgrid', '[data-report]'], 'p-not-reached': ['screen=report&version=full&state=not_reached', '[data-report]'], 'p-out-of-date': ['screen=report&state=stale', '[data-report]'],
  'g-run-first': ['screen=run', page], 'g-run-full-dark': [`screen=run&version=full${D}`, page], 'g-run-not-covered': ['screen=run&site=ammonia', page],
}
const browser = await chromium.launch(), all = Object.entries(V).filter(([n]) => n.includes(only)); let next = 0
await Promise.all(Array.from({ length: 6 }, async () => {
  while (next < all.length) {
    const [name, [hash, sel, clicks = [], width = 1360]] = all[next++]
    const p = await browser.newPage({ viewport: { width, height: 900 }, deviceScaleFactor: 2 }), errs = []
    p.setDefaultTimeout(5000); p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text()))
    try {
      await p.goto(`file://${path.resolve(html)}#bar=0&${hash}`); await p.locator('main').waitFor()
      for (const c of clicks) { const m = /^(select.*?|input.*?)=([^=\]]*)$/.exec(c); if (!m) await p.locator(c).first().click(); else if (m[1].startsWith('select')) await p.locator(m[1]).first().selectOption(m[2]); else await p.locator(m[1]).first().fill(m[2]) }
      const h = await p.evaluate(() => { const m = document.querySelector('main'); return m.scrollHeight + m.getBoundingClientRect().top })
      await p.setViewportSize({ width, height: Math.ceil(Math.max(700, h)) }); await p.waitForTimeout(300)
      await p.locator(sel).first().screenshot({ path: path.join(out, `${name}.png`) })
    } catch (e) { errs.push(e.message.split('\n')[0]) }
    if (errs.length) console.log(name, errs)
    await p.close()
  }
}))
await browser.close()
