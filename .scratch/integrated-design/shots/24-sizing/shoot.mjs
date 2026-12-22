// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { open, OUT } from './lib.mjs'
const [mode, theme] = process.argv.slice(2)
const { b, p } = await open(mode, theme)
p.setDefaultTimeout(8000)
const tag = `${mode}-${theme}`
const step = async (name, f) => { try { await f(); console.log('ok', name) } catch (e) { console.log('MISS', name, String(e).slice(0, 200)); await p.screenshot({ path: `${OUT}/miss-${name}-${tag}.png` }) } }
const shot = (name, loc) => step(name, async () => { await loc.first().waitFor({ timeout: 10000 }); await loc.first().scrollIntoViewIfNeeded(); await p.mouse.move(2, 2); await p.waitForTimeout(400); await loc.first().screenshot({ path: `${OUT}/${name}-${tag}.png` }) })
const tab = async t => { await p.evaluate(async t => (await import('/src/layout/flowNavigation.ts')).showResultsTab(t), t); await p.waitForTimeout(1500) }
await p.route(/\/api\/campus-electrical\/[^/?]+(\?.*)?$/, async r => { if (r.request().method() !== 'GET') return r.continue()
  const res = await r.fetch(), j = await res.json(), t = j.results?.transformers
  // the run has one group, too small: a copy of it that is large enough shows the other state
  if (t?.length === 1 && t[0].note) t.unshift({ ...t[0], group: 'T_EXPORT+T_IMPORT', unit_rating_mva: 200, adequate: null, note: t[0].note.replace(/^.*?only cause: /, 'Not judged: ') })
  return r.fulfill({ response: res, json: j }) })
const up = id => p.locator(`xpath=//*[starts-with(@data-testid,"${id}")]/ancestor::section[1]`)
try {
  await p.getByRole('button', { name: 'Skip tour' }).click({ timeout: 1500 }).catch(() => {})
  await tab('grid_code')
  const add = p.getByRole('button', { name: /^Add (AC power flow|Grid code)/ }); if (await add.count()) { await add.first().click(); await p.waitForTimeout(2000) }
  await shot('scan', up('scan-chart'))
  await shot('compliance', up('compliance-transformer_loading'))
  await shot('outage', up('planning-').or(up('n1-')))
  await tab('electrical_design'); await shot('transformers', up('trafo-verdict-'))
  await tab('equipment_schedule'); await shot('schedule', up('schedule-table'))
  if (mode === 'expert') {
    await p.getByRole('button', { name: 'Grid connection' }).first().click(); await p.waitForTimeout(1500)
    await step('open-scorecard', () => p.getByText('Open the scorecard ›').first().click()); await p.waitForTimeout(1500)
    for (const id of ['voltage_stability_pv', 'ssti_uif']) { await p.getByTestId('gr-more-' + id).click().catch(() => {}); await shot(id, p.getByTestId('gr-row-' + id)) }
    await shot('after-run', p.getByTestId('gr-after-run'))
  }
} finally { await b.close() }
