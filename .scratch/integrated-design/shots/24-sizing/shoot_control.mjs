// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The control proposal's state and the investment section. argv: mode theme
import { open, OUT } from './lib.mjs'
const [mode, theme] = process.argv.slice(2), tag = `${mode}-${theme}`
const { b, p } = await open(mode, theme); p.setDefaultTimeout(8000)
const shot = async (name, loc) => { try { await loc.first().waitFor(); await loc.first().scrollIntoViewIfNeeded(); await p.mouse.move(2, 2); await p.waitForTimeout(400); await loc.first().screenshot({ path: `${OUT}/${name}-${tag}.png` }); console.log('ok', name) }
  catch (e) { console.log('MISS', name, String(e).slice(0, 200)); await p.screenshot({ path: `${OUT}/miss-${name}-${tag}.png` }) } }
const tab = async t => { await p.evaluate(async t => (await import('/src/layout/flowNavigation.ts')).showResultsTab(t), t); await p.waitForTimeout(1500) }
try {
  await p.getByRole('button', { name: 'Skip tour' }).click({ timeout: 1500 }).catch(() => {})
  await tab('grid_code')
  const add = p.getByRole('button', { name: /^Add (AC power flow|Grid code)/ }); if (await add.count()) { await add.first().click(); await p.waitForTimeout(2000) }
  await tab('electrical_design')
  await shot('investment', p.locator('xpath=//*[@data-testid="needs-not-judged"]/ancestor::section[1]'))
  if (mode === 'expert') { await tab('grid_forming'); const c = p.getByRole('button', { name: 'Add Control' }); if (await c.count()) await c.first().click() }
  else await p.evaluate(async () => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSlidePanel('hubDesign'); (await import('/src/pages/hubDesign/hubDesignStore.ts')).useHubDesignStore.getState().setStep('results', { user: true }); useUIStore.getState().requestControlChapter(true) })
  await p.waitForTimeout(1500)
  await shot('control', p.getByTestId('cs-section'))
} finally { await b.close() }
