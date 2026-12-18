// Map and 3D shots for expert-catalogue 04b (UX 37 A1, A3).
//   node .scratch/expert-catalogue/04b-tools/map3d.mjs <outDir>
// env: MODE=guided|expert (default expert). Needs the API (:8000) and Vite (:5173).
// Makes a project from eh_datacenter, places its buses around one point and
// stores a 3D site around them, shows every asset bubble on the map, then
// shoots the map (Satellite; tiles are blocked here, so the basemap is the
// empty grey or, for DARKBG, a synthetic dark backdrop) and 3D before and
// after the sidebar theme toggle, with no reload.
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
const name = '04b map and 3D'

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
await ctx.addInitScript(mode => {
  localStorage.setItem('network-diagram:ui-mode', mode); localStorage.setItem('network-diagram:ui-mode-explicit', '1')
  localStorage.setItem('network-diagram:theme-schema', '2'); localStorage.setItem('network-diagram:theme', 'light')
}, MODE)
const page = await ctx.newPage(); page.setDefaultTimeout(60000)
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
const view = v => page.evaluate(async v => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSlidePanel(null); useUIStore.getState().setCanvasView(v) }, v)
const toggle = page.getByRole('button', { name: /^Switch to (dark|light) theme$/ }).first()

await view('satellite'); await page.waitForTimeout(2500)
// Every bubble on: right-click each bus marker, "Show all".
for (const m of await page.locator('.pypsa-bus-marker').all()) {
  await m.locator('div').first().dispatchEvent('contextmenu', { button: 2, bubbles: true }); await page.waitForTimeout(200)
  const all = page.locator('button:visible', { hasText: /^Show all$/ }); if (await all.count() && await all.first().isEnabled()) await all.first().dispatchEvent('click')
  await page.keyboard.press('Escape')
}
await page.locator('.leaflet-control-zoom-out').click(); await page.waitForTimeout(800)
const mapProbe = () => page.evaluate(() => [...document.querySelectorAll('[data-asset-type]')].map(e => `${e.dataset.assetType}:${getComputedStyle(e).borderTopColor}`).slice(0, 6))
for (const theme of ['light', 'dark']) {
  await page.screenshot({ path: path.join(outDir, `map-${MODE}-${theme}.png`) })
  console.log('map', theme, JSON.stringify(await mapProbe()))
  if (theme === 'light') { await toggle.click(); await page.waitForTimeout(400) }
}
await page.addStyleTag({ content: '.leaflet-container{background:#1b2430 !important}' })
await page.screenshot({ path: path.join(outDir, `map-${MODE}-dark-darkbackdrop.png`) })
await toggle.click(); await page.waitForTimeout(400) // back to light

await view('site'); await page.waitForTimeout(6000)
const px = () => page.evaluate(() => { const cv = document.querySelector('canvas'); return cv ? cv.toDataURL('image/png').length : 0 })
for (const tag of ['light-before-toggle', 'dark-after-toggle']) {
  if (tag.startsWith('dark')) { await toggle.click(); await page.waitForTimeout(1500) }
  await page.screenshot({ path: path.join(outDir, `site3d-${MODE}-${tag}.png`) })
  console.log('3d', tag, await px())
}
await browser.close()
