import { createRequire } from 'node:module'; import fs from 'node:fs'
const require = createRequire(import.meta.url); const { chromium } = require('playwright')
const S = '/tmp/shots-02', B = 'http://127.0.0.1:5173', only = process.argv.slice(2)
const b = await chromium.launch(); const pw = fs.readFileSync(S + '/app/dev-admin-password', 'utf8').trim()
async function page(name, mode, theme, panel, extra) {
  const ctx = await b.newContext({ viewport: { width: 1500, height: 1100 }, deviceScaleFactor: 2 })
  await ctx.request.post(B + '/api/auth/login', { data: { email: 'admin@example.com', password: pw } })
  const list = await (await ctx.request.get(B + '/api/projects/')).json()
  const p = await ctx.newPage(); if (extra) await extra(p)
  await p.goto(`${B}/app?project=${list.find(x => x.name === name).id}`); await p.waitForTimeout(3500)
  await p.evaluate(async ([name, mode, theme, panel]) => {
    const { useUIStore } = await import('/src/store/uiStore.ts'); const { useHubDesignStore } = await import('/src/pages/hubDesign/hubDesignStore.ts')
    useUIStore.getState().setUiMode(mode, { explicit: true }); useUIStore.setState({ theme })
    useUIStore.getState().setSlidePanel(panel)
    if (panel === 'hubDesign') useHubDesignStore.setState({ project: name, ready: true, step: 'results' })
  }, [name, mode, theme, panel]); await p.waitForTimeout(3000)
  const skip = p.getByRole('button', { name: 'Skip tour' }); if (await skip.count()) await skip.first().click()
  if (panel === 'hubDesign') { await p.evaluate(async () => { const { useHubDesignStore } = await import('/src/pages/hubDesign/hubDesignStore.ts'); useHubDesignStore.getState().setStep('results', { user: true }) }); await p.waitForTimeout(2500) }
  if (panel === 'campusResults') { const a = p.getByRole('button', { name: /^Add AC power/ }); if (await a.count()) { await a.click(); await p.waitForTimeout(4000) } }
  return p
}
const crop = async (p, loc, file, pad = 0) => {
  try { await loc.waitFor({ timeout: 9000 }); await loc.scrollIntoViewIfNeeded(); await p.waitForTimeout(500); await loc.screenshot({ path: `${S}/shots/${file}.png` }); console.log('ok', file) }
  catch (e) { console.log('MISS', file, e.message.slice(0, 120)); await p.screenshot({ path: `${S}/shots/MISS-${file}.png` }) }
}
const cuts = async p => {
  const t = 'The checks used your size from the campus file. “BESS” is 12 MW, and the latest solve built 20 MW. That can be why some checks still fail. To check what the solve built, enter that size in the campus file and run the grid checks again.'
  await p.route('**/island/cuts', r => r.fulfill({ json: { limit: 'Bridge-energy and pickup failures get no cut.', max_trials: 1, proposed: [], applied: [], trials: [{ trial: 1, added: [], objective: 2000, verdict: 'fails at 1 hour', refreshed: [{ unit: 'BESS', field: 'p_mw', kept: 12, solve: 20 }] }] } }))
  await p.route('**/island/cuts/apply', r => r.fulfill({ json: { state: 'done', started_at: 1, finished_at: 2, trials: 1, max_trials: 1, stopped: 'N reached', error: null, message: '', note: t } }))
}
const jobs = {
  block: async () => { for (const th of ['light', 'dark']) { const p = await page('Every kind 3', 'expert', th, 'campusResults'); await crop(p, p.getByTestId('campus-follow'), `block-every-kind-${th}`) } },
  older: async () => { let p = await page('Older project 3', 'expert', 'light', 'campusResults'); await crop(p, p.getByTestId('campus-follow'), 'block-older-project')
    p = await page('Older with ties 3', 'expert', 'light', 'campusResults'); await crop(p, p.getByTestId('campus-follow'), 'block-left-out-and-ties')
    for (const [name, file] of [['Six left out 3', 'block-six-left-out'], ['Typed kind 3', 'block-typed-kind'], ['One old value 4', 'block-one-old-value'], ['One updated value 6', 'block-one-updated-value']]) { p = await page(name, 'expert', 'light', 'campusResults'); await crop(p, p.getByTestId('campus-follow'), file) } },
  refusalE: async () => { for (const [name, file] of [['Refused 3', 'refusal-expert'], ['Refused bus 4', 'refusal-bus-expert']]) { const p = await page(name, 'expert', 'light', 'campusStudy'); const btn = p.getByRole('button', { name: /Run study$/ }); await btn.scrollIntoViewIfNeeded(); await btn.click(); await p.waitForTimeout(3000)
    await crop(p, p.locator('section').filter({ has: btn }).last(), file) } },
  guided: async () => { const add = async p => { const a = p.getByTestId('hub-chapter-grid_plan').getByRole('button', { name: /^Add Grid/ }); if (await a.count()) { await a.click(); await p.waitForTimeout(3000) } }; let p = await page('Every kind 3', 'guided', 'light', 'hubDesign'); await add(p); await p.getByTestId('hub-campus-follow').waitFor({ timeout: 30000 }); await crop(p, p.getByTestId('hub-chapter-grid_plan'), 'tile-guided')
    for (const [name, file] of [['Refused 3', 'refusal-guided'], ['Refused bus 4', 'refusal-bus-guided']]) { p = await page(name, 'guided', 'light', 'hubDesign'); await add(p); const g = p.getByTestId('hub-run-grid-checks-button'); try { await g.click({ timeout: 8000 }) } catch (e) { console.log('no button') } await p.waitForTimeout(3000)
    await crop(p, p.getByTestId('hub-chapter-grid_plan'), file) } },
  cuts: async () => { for (const th of ['light', 'dark']) {
    const ctx = await b.newContext({ viewport: { width: 900, height: 700 }, deviceScaleFactor: 2 }); const p = await ctx.newPage(); await cuts(p)
    await p.goto(`${B}/src/cuts.tmp.html?theme=${th}`); await crop(p, p.locator('#frame'), `cuts-kept-size-${th}`) } },
}
await Promise.all((only.length ? only : Object.keys(jobs)).map(async k => { try { await jobs[k]() } catch (e) { console.log('ERR', k, e.message.slice(0, 200)) } }))
await b.close()
