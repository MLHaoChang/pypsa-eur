// Theme-toggle shot pair (expert-catalogue 04a, UX 37 condition 1): the Expert
// SLD in light, then right after the sidebar theme toggle with no reload, then
// toggled back. Logs an asset node's border and a bus edge's stroke each time.
//   node .scratch/expert-catalogue/04a-tools/theme-toggle.mjs <outDir> [templateId]
//   env: OFF=<generator> switches that generator out of service first; MODE=guided|expert (default expert).
// Needs the API on :8000 and Vite on :5173 (BASE overrides).
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const fe = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../pypsa-gui/frontend')
const req = createRequire(path.join(fe, 'package.json'))
const { chromium } = req('playwright')
const { devCredentials } = await import(path.join(fe, 'scripts/dev-credentials.mjs'))
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const [outDir, tpl = 'eh_datacenter'] = process.argv.slice(2)
const name = `04a theme toggle ${tpl}`
const MODE = process.env.MODE || 'expert'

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
console.log(await page.evaluate(async ({ tpl, name }) => {
  const { projectsApi } = await import('/src/api/projects.ts')
  const list = await projectsApi.list().catch(() => [])
  if (list.some(p => p.name === name)) { await projectsApi.activate(name); return 'existing' }
  await projectsApi.createFromTemplate(tpl, name); await projectsApi.activate(name); return 'created'
}, { tpl, name }))
if (process.env.OFF) await page.evaluate(async g => { const { networkApi } = await import('/src/api/network.ts'); try { const cur = (await networkApi.getGenerators()).find(x => x.name === g); await networkApi.updateGenerator(g, { ...cur, active: false }) } catch (e) { throw new Error(JSON.stringify(e.response?.data).slice(0, 400)) } }, process.env.OFF)
await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
if (page.url().includes('/projects')) {
  await page.locator('a, button').filter({ hasText: name }).first().click()
  await page.waitForURL(u => !u.pathname.startsWith('/projects')); await page.waitForLoadState('networkidle')
}
await page.evaluate(async () => { const { useUIStore } = await import('/src/store/uiStore.ts'); useUIStore.getState().setSlidePanel(null) })
await page.waitForSelector('.react-flow__node'); await page.waitForTimeout(2500)

const probe = () => page.evaluate(() => {
  const n = document.querySelector('[data-testid^="asset-node"], .react-flow__node-asset .rounded, .react-flow__node-asset > div')
  const strokes = [...document.querySelectorAll('.react-flow__edge path')].map(e => getComputedStyle(e)).filter(c => c.strokeOpacity !== '0' && c.stroke !== 'none' && c.stroke !== 'rgb(0, 0, 0)' && c.stroke !== 'transparent').map(c => c.stroke)
  return { theme: document.documentElement.dataset.theme, node: n && getComputedStyle(n).borderTopColor, edges: [...new Set(strokes)].slice(0, 3) }
})
const toggle = page.getByRole('button', { name: /^Switch to (dark|light) theme$/ }).first()
const shots = [['light-before-toggle', null], ['dark-after-toggle', toggle], ['light-after-toggle-back', toggle]]
for (const [tag, btn] of shots) {
  if (btn) { await btn.click(); await page.waitForTimeout(400) }
  const out = path.join(outDir, `sld-${MODE}-${tag}.png`)
  await page.screenshot({ path: out })
  console.log(out, JSON.stringify(await probe()))
}
await browser.close()
