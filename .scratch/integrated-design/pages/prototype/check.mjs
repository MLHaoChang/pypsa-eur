// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE walk-through: every click path that joins the screens. node check.mjs <prototype.html>
import { createRequire } from 'node:module'
import path from 'node:path'
import assert from 'node:assert/strict'
const { chromium } = createRequire(import.meta.url)('playwright')
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1360, height: 1000 } })
const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text()))
p.setDefaultTimeout(4000)
await p.goto(`file://${path.resolve(process.argv[2])}`)
const has = async t => assert.ok(await p.getByText(t).first().isVisible(), String(t))
await p.getByRole('button', { name: 'Look at this design' }).click(); await has(/You are looking at 3 generators/)
await p.getByRole('button', { name: 'Back to the proposed design' }).click()
await p.getByRole('button', { name: 'Show as table' }).click(); await p.getByRole('button', { name: 'Show 1 generator', exact: true }).click(); await has(/looking at 1 generator for/)
await p.getByRole('button', { name: 'Change the goal ›' }).click(); await p.getByRole('button', { name: /Reliability/ }).first().click()
await p.getByLabel('Allowed shortfall, hours per year').fill(''); await has('A ticked goal has no valid value yet.')
await p.getByLabel('Allowed shortfall, hours per year').fill('2'); await has('Lowest investment with at most 2 h of shortfall a year and a grid connection of 60 MW.')
await p.getByRole('button', { name: 'Expert' }).click(); assert.equal(await p.getByLabel('Allowed shortfall, hours per year').inputValue(), '2')
await p.getByRole('button', { name: 'Keep all proposed values' }).click(); await has('You have looked at every value.')
await p.getByRole('button', { name: 'Save goal' }).click(); await p.getByRole('button', { name: /Results & reports/ }).click(); await has('Out of date')
await p.getByRole('button', { name: 'Go to Readiness and run ›' }).click(); await p.getByRole('button', { name: 'Run integrated design' }).click(); await has('Step 2 of 3: upgrades')
await p.getByRole('button', { name: 'Cancel the run' }).click(); await has('Run again starts from the beginning.')
await p.getByLabel('Version').selectOption('full'); await p.getByRole('button', { name: 'Resume' }).click(); await has('Step 3 of 4: full outage simulation')
assert.deepEqual(errs, []); console.log('walk-through ok'); await b.close()
