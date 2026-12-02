// Shots for expert-catalogue 04c: the shared legend, the empty state, the
// needs-input triangle and the lens on SLD, map and 3D (UX 37 items 1-3).
//   node .scratch/expert-catalogue/04c-tools/shots.mjs <outDir>
// env: MODE=guided|expert (default expert), THEME=light|dark (default light),
// LENS=<function id> (default load_flow). Needs the API (:8000) and Vite (:5173).
// Reuses the 04b project setup (eh_datacenter, buses placed around one point,
// a 3D site around them). Toasts are hidden (UX 37 item 2).
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const fe = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const req = createRequire(path.join(fe, 'package.json'))
const { chromium } = req('playwright')
const { devCredentials } = await import(path.join(fe, 'scripts/dev-credentials.mjs'))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const [outDir] = process.argv.slice(2)
const MODE = process.env.MODE || 'expert'
const THEME = process.env.THEME || 'light'
const LENS = process.env.LENS || 'load_flow'
const name = '04c canvases'
const tag = s => path.join(outDir, `${s.replace('-lens', `-lens-${LENS}`)}-${MODE}-${THEME}.png`)

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
await ctx.addInitScript(([mode, theme]) => {
  localStorage.setItem('network-diagram:ui-mode', mode); localStorage.setItem('network-diagram:ui-mode-explicit', '1')
  localStorage.setItem('network-diagram:theme-schema', '2'); localStorage.setItem('network-diagram:theme', theme)
}, [MODE, THEME])
const page = await ctx.newPage(); page.setDefaultTimeout(60000)
const hideToasts = () => page.addStyleTag({ content: 'div[style*="z-index: 9999"]{display:none !important}' })
await page.goto(BASE)
const c = devCredentials()
await page.locator('#email').fill(c.email); await page.locator('#password').fill(c.password)
await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await page.waitForURL(/\/projects/)
await page.waitForLoadState('networkidle')
console.log(await page.evaluate(async ({ name }) => {
  const { projectsApi } = await import('/src/api/projects.ts')
  const list = await projectsApi.list().catch(() => [])
  if (list.some(p => p.name === name)) { await projectsApi.activate(name); return 'existing' }
  await projectsApi.createFromTemplate('eh_datacenter', name); await projectsApi.activate(name)
  const { networkApi } = await import('/src/api/network.ts')
  const { sitesApi } = await import('/src/api/sites.ts')
  const lng = 8.68, lat = 50.11
  const buses = await networkApi.getBuses()
  const at = [[0, 0], [0.0012, 0.0004], [0.0012, -0.0005]]
  for (const [i, b] of buses.entries()) await networkApi.updateBus(b.name, { ...b, x: lng + at[i % 3][0], y: lat + at[i % 3][1] })
  const d = 0.003
  await sitesApi.putSites(name, { version: 1, sites: [{ id: 'campus', name: 'Campus', buses: buses.map(b => b.name),
    boundary: [[lng - d, lat - d], [lng + d, lat - d], [lng + d, lat + d], [lng - d, lat + d]], origin: { lng, lat }, placements: {} }] })
  return 'created'
}, { name }))
await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
if (page.url().includes('/projects')) {
  await page.locator('a, button').filter({ hasText: name }).first().click()
  await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle')
}
await hideToasts()
const view = v => page.evaluate(async v => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSlidePanel(null); useUIStore.getState().setCanvasView(v) }, v)
const lens = l => page.evaluate(async l => { const { usePanelView } = await import('/src/catalogue/panelStore.ts'); usePanelView.getState().setLens(l) }, l)
const probe = () => page.evaluate(() => ({
  needs: [...document.querySelectorAll('[data-testid="asset-needs"]')].map(e => e.getAttribute('aria-label') ?? e.querySelector('[data-needs]')?.getAttribute('data-needs')).slice(0, 4),
  dimmed: document.querySelectorAll('[data-lens-dimmed]').length,
  chip: document.querySelector('[data-testid="canvas-lens-chip"]')?.textContent ?? null,
  legend: [...document.querySelectorAll('[data-testid^="legend-state-"]')].map(e => e.textContent),
}))
// Whether the open legend covers a zoom control (the boxes intersect).
const overlap = (legendSel, zoomSel) => page.evaluate(([l, z]) => {
  const a = document.querySelector(l)?.getBoundingClientRect(), b = document.querySelector(z)?.getBoundingClientRect()
  if (!a || !b) return `missing ${a ? '' : l} ${b ? '' : z}`
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom ? 'OVERLAP' : 'clear'
}, [legendSel, zoomSel])

// ── SLD ──
await view('blank'); await page.waitForTimeout(2500)
const indiv = page.getByRole('button', { name: /^Individual/i }).first()
if (await indiv.count()) { await indiv.click().catch(() => {}); await page.waitForTimeout(800) }
await page.screenshot({ path: tag('sld') })
console.log('sld', JSON.stringify(await probe()), await overlap('[data-testid="canvas-legend"]', '.react-flow__controls'))
await lens(LENS); await page.waitForTimeout(600)
await page.screenshot({ path: tag('sld-lens') })
console.log('sld-lens', JSON.stringify(await probe()))
await lens('all')

// ── Map ──
await view('satellite'); await page.waitForTimeout(2500)
for (const m of await page.locator('.pypsa-bus-marker').all()) {
  await m.locator('div').first().dispatchEvent('contextmenu', { button: 2, bubbles: true }); await page.waitForTimeout(200)
  const all = page.locator('button:visible', { hasText: /^Show all$/ }); if (await all.count() && await all.first().isEnabled()) await all.first().dispatchEvent('click')
  await page.keyboard.press('Escape')
}
await page.locator('.leaflet-control-zoom-out').click(); await page.waitForTimeout(800)
await lens(LENS); await page.waitForTimeout(600)
await page.screenshot({ path: tag('map-lens') })
console.log('map-lens', JSON.stringify(await probe()), await overlap('[data-testid="map-legend"]', '.leaflet-control-zoom'))
await lens('all')

// ── 3D ──
await view('site'); await page.waitForTimeout(6000)
await lens(LENS); await page.waitForTimeout(800)
await page.screenshot({ path: tag('site3d-lens') })
console.log('3d-lens', JSON.stringify(await probe()))
await lens('all'); await page.waitForTimeout(400)
// UX 37 item 1: the scene alone, the overlay column hidden and the shot cropped to the canvas.
await page.addStyleTag({ content: '.pointer-events-none.absolute.left-3.top-12{visibility:hidden !important}' })
const box = await page.locator('canvas').first().boundingBox()
await page.screenshot({ path: tag('site3d-scene'), clip: box })
// UX 37 item 3: the PV colour in 3D against its token, sampled on the lit and the shaded faces.
console.log('pv token', await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--color-asset-pv').trim()))
await browser.close()
