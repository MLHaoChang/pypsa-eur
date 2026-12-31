import fs from 'node:fs'
import { createRequire } from 'node:module'
const { chromium } = createRequire('/opt/')('playwright')
const W = '/tmp/claude-0/s/103869748011/scratchpad', OUT = W + '/shots'; fs.mkdirSync(OUT, { recursive: true })
const BASE = 'http://127.0.0.1:5173', PW = fs.readFileSync(W + '/home/data/PyPSA Studio/dev-admin-password', 'utf8').trim()
const A = 'Wind and solar plant', G = 'Plant with a GBP price'
const six = fs.existsSync(W + '/m/six.json') ? JSON.parse(fs.readFileSync(W + '/m/six.json')) : null
const only = process.argv[2]
const b = await chromium.launch()
const own = await b.newContext(); const lp = await own.newPage()
await lp.goto(BASE + '/login'); await lp.locator('#email').fill('admin@example.com'); await lp.locator('#password').fill(PW)
await lp.getByRole('button', { name: 'Sign in', exact: true }).click(); await lp.waitForURL(/\/projects/); await lp.waitForLoadState('networkidle')
const auth = await own.storageState(); await own.close()
export async function open(project, mode, scheme, patch) {
  const c = await b.newContext({ storageState: auth, viewport: { width: +(process.env.VW ?? 1440), height: 1000 }, deviceScaleFactor: +(process.env.DSF ?? 2), colorScheme: scheme, reducedMotion: 'reduce' })
  await c.route(u => u.hostname !== '127.0.0.1' && u.protocol.startsWith('http'), r => r.abort())
  await c.addInitScript(({ mode, project, scheme }) => { const p = 'network-diagram:'
    localStorage.setItem(p + 'current-project', project); localStorage.setItem(p + 'ui-mode', mode); localStorage.setItem(p + 'ui-mode-explicit', '1'); localStorage.setItem(p + 'theme', scheme) }, { mode, project, scheme })
  const p = await c.newPage(); p.setDefaultTimeout(12000); p.on('pageerror', e => console.log('PAGEERR', e.message))
  if (patch) await patch(p)
  await p.goto(BASE + '/'); await p.waitForLoadState('networkidle').catch(() => {})
  const r = p.getByRole('link', { name: /Resume project/ }); if (await r.count()) { await r.first().click(); await p.waitForTimeout(1500) }
  await p.getByText(project).first().waitFor(); await p.waitForTimeout(2500)
  return p
}
const hide = p => p.addStyleTag({ content: '[data-testid="companion-launcher"]{visibility:hidden!important}' })
export async function shot(p, sel, name) {
  await hide(p); const l = typeof sel === 'string' ? p.getByTestId(sel).first() : sel
  try { await l.waitFor(); await l.scrollIntoViewIfNeeded(); await l.screenshot({ path: `${OUT}/${name}.png` }); console.log('ok', name) }
  catch (e) { console.log('FAIL', name, e.message.split('\n')[0]); await p.screenshot({ path: `${OUT}/fail-${name}.png` }) }
}
export const goto = { expert: p => p.evaluate(async () => (await import('/src/layout/flowNavigation.ts')).showResultsTab('investment')),
  guided: async p => { await p.evaluate(async () => (await import('/src/store/uiStore.ts')).useUIStore.getState().setSlidePanel('hubDesign')); await p.getByTestId('hub-rail-step-results').click(); await p.waitForTimeout(2500) } }
const page = (p, n) => p.screenshot({ path: `${OUT}/${n}.png` })
const skip = p => p.getByText('Skip tour').click({ timeout: 2000 }).catch(() => {})
const run = async p => { await p.getByTestId('ic-run').first().click(); await p.waitForTimeout(800); await p.getByRole('button', { name: 'Run the investment case' }).first().waitFor({ timeout: 40000 }); await p.waitForFunction(() => { const b = document.querySelector('[data-testid="ic-run"]'); return b && !b.disabled }, null, { timeout: 60000 }).catch(() => console.log('STILL GREY')); await p.waitForTimeout(3000) }
const expertCase = async p => { await goto.expert(p); await p.getByRole('tab', { name: 'Investment case' }).or(p.getByRole('button', { name: 'Investment case', exact: true })).last().click(); await p.waitForTimeout(1500) }
const setFin = (p, over) => p.evaluate(async o => { const g = await (await fetch('/api/simulation/finance')).json()
  const csrf = document.cookie.split('; ').find(c => /csrf/i.test(c))?.split('=')[1]
  const r = await fetch('/api/simulation/finance', { method: 'PUT', headers: { 'content-type': 'application/json', ...(csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf) } : {}) }, body: JSON.stringify({ finance: { ...g.finance, ...o } }) }); return [r.status, g.finance.escalation, (await r.text()).slice(0, 200)] }, over)
const sixPatch = p => p.route(u => u.pathname === '/api/results/investment_case/report', async r => { try { const res = await r.fetch(); if (res.status() !== 200) return r.fulfill({ response: res }); const j = await res.json(); const f = v => { if (v && typeof v === 'object') { if ('money_conversion' in v) v.money_conversion = six; Object.values(v).forEach(f) } }; f(j); await r.fulfill({ response: res, json: j }) } catch (e) { console.log('route', e.message.split('\n')[0]) } })
const plant = 'hub-plant-result'
const guided = (proj, name, patch) => async s => { const p = await open(proj, 'guided', s, patch); await skip(p); await goto.guided(p); await run(p); await shot(p, plant, `${name}-${s}`); await p.context().close() }
const expert = (proj, name, patch, block = true) => async s => { const p = await open(proj, 'expert', s, patch); await skip(p); await expertCase(p); await run(p); await shot(p, 'ic-headlines', `${name}-head-${s}`); if (block) await shot(p, 'ic-money-conversion', `${name}-block-${s}`)
  const w = p.getByTestId('ic-currency-warning'); if (await w.count()) await shot(p, 'ic-currency-warning', `${name}-warning-${s}`); await p.context().close() }
const check = (over, name) => async s => {
  let p = await open(A, 'expert', s); await skip(p); const old = await p.evaluate(async () => (await (await fetch('/api/simulation/finance')).json()).finance)
  console.log(JSON.stringify(await setFin(p, over({ ...old, escalation: { ...old.escalation, capex: 0.02 } }))).slice(0, 90)); await p.reload(); await p.waitForTimeout(3000); await expertCase(p); await run(p); await p.getByTestId('ic-needs').filter({ hasText: name === 'year' ? 'Currency year:' : 'Escalation capex:' }).waitFor({ timeout: 30000 }).catch(() => console.log('no needs')); await shot(p, 'ic-run-panel', `expert-check-${name}-${s}`); await page(p, `expert-check-page-${name}`); await p.context().close()
  p = await open(A, 'guided', s); await skip(p); await goto.guided(p); await run(p); await p.getByTestId('ic-needs').filter({ hasText: name === 'year' ? 'Currency year:' : 'Escalation capex:' }).waitFor({ timeout: 30000 }).catch(() => console.log('no needs')); await shot(p, plant, `guided-check-${name}-${s}`)
  console.log(JSON.stringify(await setFin(p, { escalation: { ...old.escalation, capex: 0.02 }, currency_year: 2030 })).slice(0, 90)); await p.evaluate(n => fetch(`/api/projects/${encodeURIComponent(n)}?force=true&rebind=true`, { method: 'POST', headers: { 'X-CSRF-Token': decodeURIComponent(document.cookie.split('; ').find(c => /csrf/i.test(c))?.split('=')[1] ?? '') } }).then(r => r.status), A).then(r => console.log('save', r)); await p.context().close() }
const jobs = {
  gbp: async s => { await guided(G, 'guided-gbp')(s); await expert(G, 'expert-gbp')(s) },
  gbpDark: async () => { await guided(G, 'guided-gbp')('dark'); await expert(G, 'expert-gbp')('dark') },
  six: async s => { await guided(G, 'guided-six', sixPatch)(s); await expert(G, 'expert-six', sixPatch)(s) },
  noRate: check(o => ({ escalation: Object.fromEntries(Object.entries(o.escalation).filter(([k]) => k !== 'capex')) }), 'no-rate'),
  year: check(() => ({ currency_year: 2031 }), 'year'),
  grid: async s => { const p = await open(A, 'expert', s); await skip(p); await p.evaluate(async () => (await import('/src/store/uiStore.ts')).useUIStore.getState().setSlidePanel('campusResults')); await p.waitForTimeout(2000); await p.getByText('Electrical design', { exact: true }).first().click(); await p.waitForTimeout(3000); await p.getByTestId('invest-cost-basis').waitFor().catch(() => {})
    await shot(p, 'invest-price-year-mismatch', `grid-line-${s}`)
    await p.evaluate(async () => { const u = (await import('/src/store/uiStore.ts')).useUIStore.getState(); u.requestEconomicsTab('finance'); u.setSlidePanel('economics') }); await p.waitForTimeout(3000)
    await shot(p, p.getByLabel(/Currency year/).locator('xpath=ancestor::fieldset[1]'), `currency-year-hint-${s}`); await p.context().close() },
}
const [, , pick = 'gbp'] = process.argv
for (const k of pick.split(',')) await jobs[k]('light')
await b.close()
