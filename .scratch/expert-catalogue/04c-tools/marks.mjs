// Review shots for 04c marks: dimmed+selected, both triangle tones, the Assumed
// dot, the legend open with zoom tools, and the three empty states.
//   node .scratch/expert-catalogue/04c-tools/marks.mjs <outDir>
// env: THEME=light|dark (default light), LENS (default short_circuit),
// SHOT=marks|empty (default marks). Mode is expert. Needs API :8000, Vite :5173.
// marks: project "04c marks" (eh_datacenter, buses placed, a site, one Link's
// bus1 blanked so it blocks a run). empty: "04c unplaced" (fresh template, no
// placement) for map + 3D, "04c empty" (all buses deleted) for the SLD.
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const fe = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const req = createRequire(path.join(fe, 'package.json'))
const { chromium } = req('playwright')
const { devCredentials } = await import(path.join(fe, 'scripts/dev-credentials.mjs'))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const [outDir] = process.argv.slice(2)
const THEME = process.env.THEME || 'light'
const LENS = process.env.LENS || 'adequacy'
const DIM_LENS = process.env.DIM_LENS || 'short_circuit'
const SHOT = process.env.SHOT || 'marks'
const out = s => path.join(outDir, `${s}-expert-${THEME}.png`)

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1, reducedMotion: 'reduce' })
await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
await ctx.addInitScript(theme => {
  localStorage.setItem('network-diagram:ui-mode', 'expert'); localStorage.setItem('network-diagram:ui-mode-explicit', '1')
  localStorage.setItem('network-diagram:theme-schema', '2'); localStorage.setItem('network-diagram:theme', theme)
  for (const k of ['pypsa.canvasLegendOpen', 'pypsa.mapLegendOpen', 'pypsa.siteLegendOpen']) localStorage.setItem(k, 'true')
}, THEME)
const page = await ctx.newPage(); page.setDefaultTimeout(60000)
const hideToasts = () => page.addStyleTag({ content: 'div[style*="z-index: 9999"]{display:none !important}' })
await page.goto(BASE)
const c = devCredentials()
await page.locator('#email').fill(c.email); await page.locator('#password').fill(c.password)
await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await page.waitForURL(/\/projects/)
await page.waitForLoadState('networkidle')

// kind: 'marks' | 'unplaced' | 'empty'
const setup = (name, kind) => page.evaluate(async ({ name, kind }) => {
  const { projectsApi } = await import('/src/api/projects.ts')
  const { networkApi } = await import('/src/api/network.ts')
  const list = await projectsApi.list().catch(() => [])
  if (list.some(p => p.name === name)) { await projectsApi.activate(name); return 'existing' }
  await projectsApi.createFromTemplate('eh_datacenter', name); await projectsApi.activate(name)
  const buses = await networkApi.getBuses()
  if (kind === 'empty') { for (const b of buses) await networkApi.deleteBusCascade(b.name); return 'created empty' }
  if (kind === 'unplaced') return `created unplaced (${buses.map(b => `${b.name}@${b.x},${b.y}`).join(' ')})`
  const { sitesApi } = await import('/src/api/sites.ts')
  const lng = 8.68, lat = 50.11
  const at = [[0, 0], [0.0012, 0.0004], [0.0012, -0.0005]]
  for (const [i, b] of buses.entries()) await networkApi.updateBus(b.name, { ...b, x: lng + at[i % 3][0], y: lat + at[i % 3][1] })
  const d = 0.003
  await sitesApi.putSites(name, { version: 1, sites: [{ id: 'campus', name: 'Campus', buses: buses.map(b => b.name),
    boundary: [[lng - d, lat - d], [lng + d, lat - d], [lng + d, lat + d], [lng - d, lat + d]], origin: { lng, lat }, placements: {} }] })
  const links = await networkApi.getLinks()
  const l = links[0]
  if (l) await networkApi.updateLink(l.name, { ...l, bus1: '' })
  return `created marks; blanked bus1 of ${l?.name}`
}, { name, kind })
const open = async name => {
  await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
  if (page.url().includes('/projects')) {
    await page.locator('a, button').filter({ hasText: name }).first().click()
    await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle')
  }
  await hideToasts()
}
const view = v => page.evaluate(async v => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSlidePanel(null); useUIStore.getState().setCanvasView(v) }, v)
const lens = l => page.evaluate(async l => { const { usePanelView } = await import('/src/catalogue/panelStore.ts'); usePanelView.getState().setLens(l) }, l)
const probe = () => page.evaluate(() => ({
  needs: [...document.querySelectorAll('[data-testid="asset-needs"]')].map(e => e.getAttribute('aria-label') ?? e.getAttribute('title')).slice(0, 6),
  assumed: document.querySelectorAll('[data-testid="asset-assumed"]').length,
  dimmed: document.querySelectorAll('[data-lens-dimmed]').length,
  legend: [...document.querySelectorAll('[data-testid^="legend-state-"]')].map(e => e.textContent),
}))
const overlap = (l, z) => page.evaluate(([l, z]) => {
  const a = document.querySelector(l)?.getBoundingClientRect(), b = document.querySelector(z)?.getBoundingClientRect()
  if (!a || !b) return `missing ${a ? '' : l} ${b ? '' : z}`
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom ? 'OVERLAP' : 'clear'
}, [l, z])
const unscroll = () => page.evaluate(() => { window.scrollTo(0, 0); for (const e of document.querySelectorAll('*')) if (e.scrollLeft && !e.closest('[data-testid$="legend"]')) e.scrollLeft = 0 })
const shoot = async (s, extra = '') => { await unscroll(); await page.waitForTimeout(150); await page.screenshot({ path: out(s) }); console.log(s, JSON.stringify(await probe()), extra) }

if (SHOT === 'marks') {
  const name = '04c marks'
  console.log(await setup(name, 'marks'))
  console.log('assumed_fields', JSON.stringify(await page.evaluate(async () => {
    const { networkApi } = await import('/src/api/network.ts'); return networkApi.assumedFields()
  })).slice(0, 600))
  // An SLD asset node that blocks a run: a heat-pump Link (an asset type, so a node) with bus1 blank.
  console.log('blocker', await page.evaluate(async () => {
    const { networkApi } = await import('/src/api/network.ts')
    const ls = await networkApi.getLinks()
    if (ls.some(l => l.name === 'hp_blocker')) return 'exists'
    try { await networkApi.createLink({ name: 'hp_blocker', bus0: 'it_bus', bus1: '', carrier: 'heat pump', p_nom: 100 }); return 'created' }
    catch (e) { return 'refused ' + JSON.stringify(e?.response?.data ?? String(e)).slice(0, 300) }
  }))
  await open(name)

  const ui = fn => page.evaluate(async src => { const { useUIStore } = await import('/src/store/uiStore.ts'); const s = useUIStore.getState(); (0, eval)(src)(s) }, fn.toString())
  // More canvas for the mark close-ups: the Properties panel shut, the table low.
  const roomy = () => ui(s => { if (s.rightPanelOpen) s.toggleRightPanel(); s.setBottomPanelHeight(60) })
  const normal = () => ui(s => { if (!s.rightPanelOpen) s.toggleRightPanel(); s.setBottomPanelHeight(200) })
  const select = (type, name) => page.evaluate(async ([type, name]) => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSelectedComponent(type ? { type, name } : null) }, [type, name])
  const nodeBox = async text => page.locator('.react-flow__node').filter({ hasText: text }).first().boundingBox({ timeout: 5000 }).catch(() => null)

  // ── SLD ──
  await view('blank'); await page.waitForTimeout(2500)
  const indiv = page.getByRole('button', { name: /^Individual/i }).first()
  if (await indiv.count()) { await indiv.click().catch(() => {}); await page.waitForTimeout(800) }
  await shoot('sld-legend-open', await overlap('[data-testid="canvas-legend"]', '.react-flow__controls'))
  await page.locator('.react-flow__controls-fitview').click().catch(() => {}); await page.waitForTimeout(600)
  // Move hp_blocker off dc_mv (the layout seeds it under the bus, hiding its triangle), then zoom on dc_mv.
  const dc = await nodeBox('dc_mv')
  if (dc) { await page.mouse.move(dc.x + dc.width / 2 - 60, dc.y - 20); for (let i = 0; i < 3; i++) { await page.mouse.wheel(0, -120); await page.waitForTimeout(250) } }
  await unscroll(); await page.waitForTimeout(300)
  // Put hp_blocker in the clear space right of the dc_mv–it_bus edge (the layout can seed it under a bus or the Results pill).
  const hp = await nodeBox('hp_blocker')
  if (hp) { await page.mouse.move(hp.x + hp.width / 2, hp.y + hp.height / 2); await page.mouse.down(); await page.mouse.move(830, 330, { steps: 10 }); await page.mouse.up(); await page.waitForTimeout(400) }
  await select(null); await page.waitForTimeout(400)
  await page.mouse.move(5, 400); await page.waitForTimeout(600)
  await shoot('sld-assumed')
  await lens(LENS); await page.waitForTimeout(700)
  await shoot('sld-triangles-both', await overlap('[data-testid="canvas-legend"]', '.react-flow__controls'))
  if (THEME === 'light') {
    await lens(DIM_LENS); await page.waitForTimeout(700)
    // Pan the loads (dimmed by short circuit) up into view, then select one.
    await page.mouse.move(896, 470); await page.mouse.down(); await page.mouse.move(896, 290, { steps: 10 }); await page.mouse.up(); await page.waitForTimeout(500)
    const dim = page.locator('.react-flow__node').filter({ hasText: 'cooling' }).first()
    if (await dim.count()) {
      await dim.click(); await page.waitForTimeout(1200); await hideToasts()
      console.log('selected dimmed', await dim.locator('[data-lens-dimmed]').count(), await page.evaluate(async () => JSON.stringify((await import('/src/store/uiStore.ts')).useUIStore.getState().selectedComponent)))
      await page.mouse.move(5, 400); await page.waitForTimeout(300)
      await shoot('sld-dimmed-selected')
      await select(null)
    } else console.log('no dimmed SLD asset for lens', DIM_LENS)
  }
  await lens('all')

  // ── Map ──
  await view('satellite'); await page.waitForTimeout(2500)
  for (const m of await page.locator('.pypsa-bus-marker').all()) {
    await m.locator('div').first().dispatchEvent('contextmenu', { button: 2, bubbles: true }); await page.waitForTimeout(200)
    const all = page.locator('button:visible', { hasText: /^Show all$/ }); if (await all.count() && await all.first().isEnabled()) await all.first().dispatchEvent('click')
    await page.keyboard.press('Escape')
  }
  await page.locator('.leaflet-control-zoom-out').click(); await page.waitForTimeout(800)
  await shoot('map-legend-open', await overlap('[data-testid="map-legend"]', '.leaflet-control-zoom'))
  await roomy(); await page.waitForTimeout(800)
  await page.locator('.leaflet-control-zoom-in').click(); await page.waitForTimeout(800)
  await shoot('map-assumed')
  await lens(LENS); await page.waitForTimeout(700)
  await shoot('map-triangles-both', await overlap('[data-testid="map-legend"]', '.leaflet-control-zoom'))
  await lens('all'); await normal()

  // ── 3D ──
  await view('site'); await page.waitForTimeout(6000)
  await shoot('site3d-legend-open', `zoom controls: ${await page.locator('[aria-label*="zoom" i], [title*="zoom" i]').count()}`)
  await roomy(); await page.waitForTimeout(800)
  await select(null); await page.mouse.move(5, 400); await page.waitForTimeout(800)
  console.log('3d at-rest dots', await page.locator('[data-testid="asset-assumed"]').count())
  await shoot('site3d-assumed-rest')
  await select('Generator', 'genset_new'); await page.waitForTimeout(1500); await hideToasts()
  await page.mouse.move(5, 400)
  console.log('3d assumed label', await page.locator('[data-testid="site-label-assumed"]').allTextContents())
  await shoot('site3d-assumed')
  await select(null); await normal()
} else {
  // ── empty: map + 3D on an unplaced template project ──
  console.log(await setup('04c unplaced', 'unplaced'))
  await open('04c unplaced')
  await view('satellite'); await page.waitForTimeout(2500)
  await shoot('map-empty-unplaced')
  await view('site'); await page.waitForTimeout(5000)
  await shoot('site3d-empty')
  console.log(await setup('04c empty', 'empty'))
  await open('04c empty')
  await view('blank'); await page.waitForTimeout(2500)
  await shoot('sld-empty')
}
await browser.close()
