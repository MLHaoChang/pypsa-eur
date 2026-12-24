import { open, OUT } from './lib.mjs'
const [mode, theme] = process.argv.slice(2)
const { b, p } = await open(mode, theme)
p.setDefaultTimeout(8000)
const tag = `${mode}-${theme}`
const step = async (name, f) => { try { await f(); console.log('ok', name) } catch (e) { console.log('MISS', name, String(e).slice(0, 200)); await p.screenshot({ path: `${OUT}/miss-${name}-${tag}.png` }) } }
const shot = (name, loc) => step(name, async () => { await loc.first().waitFor({ timeout: 10000 }); await loc.first().scrollIntoViewIfNeeded(); await p.mouse.move(2, 2); await p.waitForTimeout(400); await loc.first().screenshot({ path: `${OUT}/${name}-${tag}.png` }) })
const tab = async t => { await p.evaluate(async t => (await import('/src/layout/flowNavigation.ts')).showResultsTab(t), t); await p.waitForTimeout(1500) }
const up = id => p.locator(`xpath=//*[starts-with(@data-testid,"${id}")]/ancestor::section[1]`)
try {
  await p.getByRole('button', { name: 'Skip tour' }).click({ timeout: 1500 }).catch(() => {})
  await tab('grid_code')
  const add = p.getByRole('button', { name: /^Add (AC power flow|Grid code)/ }); if (await add.count()) { await add.first().click(); await p.waitForTimeout(2000) }
  await shot('compliance', up('compliance-transformer_loading'))
  if (mode === 'expert') {
    await p.getByRole('button', { name: 'Grid connection' }).first().click(); await p.waitForTimeout(1500)
    await step('open-scorecard', () => p.getByText('Open the scorecard ›').first().click()); await p.waitForTimeout(1500)
    for (const id of ['planning_criteria', 'campus_scr']) { await p.getByTestId('gr-more-' + id).click().catch(() => {}); await shot(id, p.getByTestId('gr-row-' + id)) }
  }
} finally { await b.close() }
