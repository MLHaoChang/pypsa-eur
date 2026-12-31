import path from 'node:path'
import fs from 'node:fs/promises'
import * as L from './scripts/template-journeys-lib.mjs'
const out = path.resolve(process.argv[2]); await fs.mkdir(out, { recursive: true })
const backend = await L.startBackend(await L.tmpdir('ev-')); const browser = await L.openBrowser()
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a)
let page
try {
  const context = await browser.newContext({ viewport: { width: 1400, height: 1000 } }); page = await context.newPage(); page.setDefaultTimeout(20000)
  await page.addInitScript(() => { const g = Storage.prototype.getItem; Storage.prototype.getItem = function (k) { return String(k).startsWith('pypsa-guide-offered:') ? '1' : g.call(this, k) } })
  await L.signIn(context, page, backend.base, backend.credentials_file ?? backend.credentialsFile ?? backend.credentials)
  const ctx = L.newContext({ page, context, base: backend.base, out, template: 'h2', mode: 'short' })
  const get = async u => (await L.api(ctx, 'GET', u)).json()
  await page.goto(backend.base + '/projects')
  const name = await L.createFromTemplate(ctx, process.argv[3])
  log('anchor', (await L.api(ctx, 'PUT', `/api/projects/${encodeURIComponent(name)}/site-anchor`, { anchor: { lat: 52.0, lng: 4.3, source: 'manual', confirmed: true }, expected_revision: 0 })).status())
  const wait = async u => { for (let i = 0; i < 300; i++) { await page.waitForTimeout(1500); const s = await get(u); if (!s.running && !['running', 'queued', 'starting'].includes(s.status)) return s.status } }
  log('run', (await L.api(ctx, 'POST', '/api/simulation/run', {})).status(), await wait('/api/simulation/status'))
  const kase = async () => { log('case', (await L.api(ctx, 'POST', '/api/results/investment_case', {})).status(), await wait('/api/results/investment_case')); const r = await get('/api/results/investment_case/report?detail=full'); log('npv', r.npv_at_wacc, JSON.stringify([r.sections?.project?.status, r.sections?.project?.note, r.sections?.project?.payload?.project_post_tax_npv_without_end_value])); await fs.writeFile(path.join(out,'rep'+(r.npv_at_wacc==null?'0':'1')+'.json'), JSON.stringify(r)) }
  const guided = async file => { await page.reload(); await L.chooseMode(ctx, 'Guided'); await L.goSection(ctx, 'Results'); await page.waitForTimeout(4000)
    for (const t of file.dark ? ['light', 'dark'] : ['light']) { await page.evaluate(v => { document.documentElement.dataset.theme = v }, t); await page.waitForTimeout(300)
      const el = page.getByText('What the design is worth').first().locator('xpath=ancestor::*[@data-state][1]'); await el.scrollIntoViewIfNeeded(); await page.screenshot({ path: path.join(out, `${file.name}-${t}.png`) }); await el.screenshot({ path: path.join(out, `${file.name}-tile-${t}.png`) }); log('tile', await el.innerText()) } }
  const expert = async name => { await page.evaluate(() => localStorage.setItem('results:active-tab', 'investment')); await page.reload(); await L.chooseMode(ctx, 'Expert')
    const row = page.getByTestId('sidebar-group-results').getByText('Results', { exact: true })
    const h = page.getByTestId('ic-headlines')
    await row.click().catch(() => {}); await page.waitForTimeout(3000); await page.getByText('Commercial & finance', { exact: true }).first().click(); await page.waitForTimeout(800); await page.getByText('Investment case', { exact: true }).locator('visible=true').last().click(); await page.waitForTimeout(2500)
    for (let i = 0; i < 15 && !(await h.isVisible().catch(() => false)); i++) { if (await row.isVisible()) await row.click().catch(() => {}); else await page.getByTestId('sidebar-section-results').click().catch(() => {}); await h.waitFor({ timeout: 2500 }).catch(() => {}) }
    await page.screenshot({ path: path.join(out, `x-${name}.png`) }); await h.scrollIntoViewIfNeeded(); await h.screenshot({ path: path.join(out, `${name}.png`) }); log('expert', (await h.innerText()).slice(0, 900)) }
  await kase(); if (0) await guided({ name: 'signs-guided', dark: true }).catch(e => log('FAIL', String(e).slice(0, 300))); await page.screenshot({ path: path.join(out, 'last.png') }); await expert('signs-expert').catch(e => log('FAIL', String(e).slice(0, 300)))
  const f = (await get('/api/simulation/finance')).finance; const { inflation, ...rest } = f
  log('no inflation', (await L.api(ctx, 'PUT', '/api/simulation/finance', { finance: { ...rest, inflation: null } })).status()); await kase()
  await expert('no-inflation-expert').catch(e => log('FAIL', String(e).slice(0, 300)))
} catch (e) { log('ERR', String(e).slice(0, 600)); await page?.screenshot({ path: path.join(out, 'err.png') }) } finally { await browser.close(); await backend.stop?.(); backend.child?.kill?.(); process.exit(0) }
