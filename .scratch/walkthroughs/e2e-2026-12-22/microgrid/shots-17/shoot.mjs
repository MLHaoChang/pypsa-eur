// Usage: OUT=<dir> node shoot.mjs ; mocked API and its own Vite server (no sign-in gate). Crops the Adequacy page down to the screening chips.
import { chromium } from '/opt/node22/lib/node_modules/playwright/index.mjs'
import { mockFor, PROJECT } from '../../../../../pypsa-gui/frontend/scripts/result-navigation-mocks.mjs'
import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
const frontend = fileURLToPath(new URL('../../../../../pypsa-gui/frontend', import.meta.url))
const load = async n => import(pathToFileURL(createRequire(frontend + '/package.json').resolve(n)))
const { createServer } = await import(pathToFileURL(frontend + '/node_modules/vite/dist/node/index.js'))
const react = (await load('@vitejs/plugin-react')).default, tailwind = (await import(pathToFileURL(frontend + '/node_modules/@tailwindcss/vite/dist/index.mjs'))).default
const spa = { name: 'spa', configureServer(s) { s.middlewares.use((q, _r, next) => { if (/^\/app/.test(q.url)) q.url = '/spa.html'; next() }) } }
const server = await createServer({ configFile: false, root: frontend, appType: 'mpa', logLevel: 'error', plugins: [spa, react(), tailwind()],
  server: { host: '127.0.0.1', port: 5199, fs: { strict: false } } })
await server.listen()
const OUT = process.env.OUT || '.'
const study = stale => ({ status: 'done', archetype: 'off_grid', edited_since_study: stale, report: { sections: { certification: { payload: {
  verdict: 'fail', lole_h_per_year: 87.6, horizon_years: 18, lole_ci: [1121.4, 1947.6], target_lole_h: 3 } } } } })
const review = stale => ({ status: 'ok', stale, findings: [], summary: { verdict: 'fail', mc_lole_h_per_year: 87.6, target_lole_h: 3 } })
// Plan of several periods: its worst one leads the row.
const worst = { period: '2035', years: 5, lole_h_per_year: 120, lole_ci_h_per_year: [100, 140], eue_mwh_per_year: 1, verdict: 'fail' }
const staged = { ...study(false), report: { sections: { certification: { payload: { ...study(false).report.sections.certification.payload,
  stages: [{ ...worst, period: '2030', lole_h_per_year: 55, lole_ci_h_per_year: [50, 60] }, worst], worst_stage: worst } } } } }
const stagedReview = { ...review(false), summary: { ...review(false).summary, worst_stage: worst } }
const COPT = { engine: 'copt', fidelity: 'analytic_convolution', metrics: { lole_hours: 0, eue_mwh: 0, lolp_max: 0, time_basis: 'hours_per_year', horizon_years: 1 },
  fleet: { units: 6, must_take: 1, delta_mw: 1 }, voll_eur_per_mwh: 4000, per_mode: [] }
const b = await chromium.launch()
await Promise.all([['fail-light', 'expert', 'light', false], ['fail-dark', 'expert', 'dark', false],
  ['out-of-date-light', 'expert', 'light', true], ['fail-guided-light', 'guided', 'light', false], ['staged-light', 'expert', 'light', false]].map(async ([name, mode, theme, stale]) => {
  const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2, colorScheme: theme })).newPage()
  p.on('pageerror', e => console.log(name, 'PAGEERR', e.message.slice(0, 200)))
  await p.addInitScript(([project, mode]) => {
    localStorage.setItem('network-diagram:current-project', project)
    localStorage.setItem('network-diagram:open-tabs', JSON.stringify([project]))
    localStorage.setItem('network-diagram:ui-mode', mode)
    localStorage.setItem('network-diagram:ui-mode-explicit', '1')
  }, [PROJECT, mode])
  await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
    const url = new URL(r.request().url()), path = url.pathname
    if (path.endsWith('/eh_study')) return r.fulfill({ json: name.startsWith('staged') ? staged : study(stale) })
    if (path.endsWith('/eh_review')) return r.fulfill({ json: name.startsWith('staged') ? stagedReview : review(stale) })
    if (path.endsWith('/copt')) return r.fulfill({ json: COPT })
    if (path.endsWith('/flow/scope')) return r.fulfill({ status: 404, json: { detail: 'mock' } }) // every card in scope
    if (path.endsWith('/study-chain/assumptions')) return r.fulfill({ json: { rows: [] } })
    if (path.endsWith('/reliability_goal')) return r.fulfill({ json: { target_lole_h: { value: 3, source: 'project' },
      ens_cap_permyriad: { value: null, source: 'default' }, mc_draws: { value: 200, source: 'project' }, site_archetype: { value: 'off_grid', source: 'project' } } })
    if (path === '/api/results/adequacy') return r.fulfill({ status: 204 })
    const m = r.request().method() === 'GET' ? mockFor(url, 'single') : undefined
    if (m) return r.fulfill(m[0] === 204 ? { status: 204 } : { status: m[0], json: m[1] })
    if (path.startsWith('/api/network/')) return r.fulfill({ json: [] })
    if (/\/results\//.test(path)) return r.fulfill({ status: 204 })
    r.fulfill({ status: 404, json: { detail: 'mock' } })
  })
  await p.goto('http://127.0.0.1:5199/app'); await p.waitForTimeout(4000)
  await p.evaluate(async theme => {
    const { useUIStore } = await import('/src/store/uiStore.ts')
    document.documentElement.classList.toggle('dark', theme === 'dark')
    useUIStore.getState().setSlidePanel('results')
    useUIStore.getState().requestResultsTab('adequacy')
  }, theme)
  const view = p.getByTestId('results-view-adequacy')
  try { await p.getByTestId('copt-chips').waitFor({ timeout: 8000 }) }
  catch { console.log(name, 'NO CHIPS', p.url(), (await p.evaluate(() => document.body.innerText)).slice(0, 500)); await p.screenshot({ path: `${OUT}/${name}-err.png` }); return }
  await p.waitForTimeout(800)
  await p.addStyleTag({ content: '[role=status],[role=alert]{display:none!important}' })
  const a = await view.boundingBox(), c = await p.getByTestId('copt-chips').boundingBox()
  await p.screenshot({ path: `${OUT}/${name}.png`, clip: { x: a.x, y: a.y, width: a.width, height: c.y + c.height - a.y + 8 } })
  console.log(name, 'ok')
}))
await b.close(); await server.close(); process.exit(0)
