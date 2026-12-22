// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE walk-through: every click path that joins the screens. node check.mjs <prototype.html>
import { createRequire } from 'node:module'
import path from 'node:path'
import assert from 'node:assert/strict'
const { chromium } = createRequire(import.meta.url)('playwright')
const browser = await chromium.launch(); const p = await browser.newPage({ viewport: { width: 1360, height: 1000 } })
const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text()))
p.setDefaultTimeout(4000)
await p.goto(`file://${path.resolve(process.argv[2])}`)
const has = async t => assert.ok(await p.getByText(t).first().isVisible(), String(t))
await p.getByRole('button', { name: 'Look at this design' }).click(); await has(/You are looking at 3 generators/)
await p.getByRole('button', { name: 'Back to the proposed design' }).click()
await p.getByRole('button', { name: 'Show as table' }).click(); await p.getByRole('button', { name: 'Show 1 generator, € 4.1 m', exact: true }).click(); await has(/looking at 1 generator for/)
await p.getByRole('button', { name: 'Change the goal ›' }).click(); await p.getByRole('button', { name: /Reliability/ }).first().click()
await p.getByLabel('Allowed shortfall, hours per year').fill(''); await has('A ticked goal has no valid value yet.')
await p.getByLabel('Allowed shortfall, hours per year').fill('2'); await has('Lowest investment with at most 2 h of shortfall a year and a grid connection of 60 MW.')
await p.getByRole('button', { name: 'Expert' }).click(); assert.equal(await p.getByLabel('Allowed shortfall, hours per year').inputValue(), '2')
await p.getByRole('button', { name: 'Keep all proposed values' }).click(); await has('You have looked at every value.')
await p.getByRole('button', { name: 'Save goal' }).click(); await p.getByRole('button', { name: /Results & reports/ }).click(); await has('Out of date')
await p.getByRole('button', { name: 'Go to Readiness and run ›' }).click(); await p.getByRole('button', { name: 'Run integrated design' }).click(); await has('Step 2 of 3: upgrades')
await p.getByRole('button', { name: 'Cancel the run' }).click(); await has('Run again starts from the beginning.')
await p.getByLabel('Version', { exact: true }).selectOption('full'); await p.getByRole('button', { name: 'Resume' }).click(); await has('Step 3 of 4: full outage simulation')

// The choice of baseline: named, one without a figure says why, and the proposed design stays.
const view = async (h, b = p) => { await b.goto('about:blank'); await b.goto(`file://${path.resolve(process.argv[2])}#bar=0&screen=result&${h}`); await b.locator('main').waitFor() }
const answer = () => p.locator('[data-block=verdict] h2').innerText()
await view('site=microgrid&version=full'); const before = await answer()
await p.getByLabel('Compared with').selectOption('bare'); await has(/Not calculated: Without its own units/); assert.equal(await answer(), before)
await view('site=dc'); await has('not judged: the simulation works in steps of one hour'); await has('Goal not decided yet')
await view('site=dc&version=full'); await has('Goal reached'); await view('site=dc&version=full&state=undecided'); await has('Goal not decided yet')
await p.getByRole('button', { name: 'Before switching over' }).click(); assert.ok(await p.locator('[data-block=outage] li', { hasText: 'Main board B: no supply' }).isVisible())
// Every site type, in both versions and in the closest design: the causes add up and none grows with the upgrades.
const num = t => Number(t.replace(/[^0-9.]/g, '')), sites = ['dc', 'dc_staged', 'microgrid', 'hydrogen', 'hybrid', 'ammonia', 'concentrator']
await Promise.all(sites.map(async s => {
  const b = await browser.newPage({ viewport: { width: 1360, height: 1000 } }); b.on('pageerror', e => errs.push(`${s}: ${e.message}`)); b.setDefaultTimeout(8000)
  for (const [version, state] of [['first', 'reached'], ['first', 'not_reached'], ['full', 'reached'], ['full', 'not_reached'], ['full', 'validated']]) {
    await view(`site=${s}&version=${version}&state=${state}`, b); const at = `${s} ${version} ${state}`
    const pill = await b.locator('[data-block=verdict] span').first().innerText()
    assert.equal(pill, state === 'not_reached' ? 'Goal not reached' : version === 'first' ? 'Goal not decided yet' : 'Goal reached', at)
    const ys = await b.locator('[data-curve] .recharts-yAxis .recharts-cartesian-axis-tick-value').allTextContents()
    assert.ok(ys.length >= 4 && ys.every(t => Number(t) >= 0), `${at}: cost axis ${ys}`)
    if (version === 'first') continue
    const cells = await b.locator('[data-block=causes] tbody tr').evaluateAll(rows => rows.map(r => [...r.querySelectorAll('td:not([aria-hidden])')].slice(-2).map(c => c.innerText)))
    const lines = cells.slice(0, -1), sum = cells.at(-1).map(num)
    for (const k of [0, 1]) assert.ok(Math.abs(lines.reduce((a, l) => a + (l[k].startsWith('<') ? 0 : num(l[k])), 0) - sum[k]) < 1e-6, `${at}: causes do not add up`)
    for (const l of lines) assert.ok(num(l[1]) <= num(l[0]), `${at}: a cause grows from ${l[0]} to ${l[1]}`)
  }
  await b.close()
}))
assert.deepEqual(errs, []); console.log('walk-through ok'); await browser.close()
