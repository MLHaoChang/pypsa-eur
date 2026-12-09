// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * THEME-LIGHT (d) follow-up: the toast and the crashed panel, light and dark, over the solved "cohesion datacenter"
 * project that ui-cohesion-shots.mjs creates. Both are mounted from the real app modules (react-hot-toast, ErrorBoundary).
 * Usage: node scripts/theme-shots-extra.mjs <outDir>     env: THEMES=light,dark  BASE=http://127.0.0.1:5173
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { devCredentials } from './dev-credentials.mjs'

const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:5173'
const OUT = path.resolve(process.argv[2] || 'theme-shots-extra')
const THEMES = (process.env.THEMES || 'light,dark').split(',')
const PROJECT = 'cohesion datacenter'
await fs.mkdir(OUT, { recursive: true })
const browser = await chromium.launch()

const login = await browser.newContext()
const lp = await login.newPage()
await lp.goto(BASE)
const c = devCredentials()
await lp.locator('#email').fill(c.email)
await lp.locator('#password').fill(c.password)
await lp.getByRole('button', { name: 'Sign in', exact: true }).click()
await lp.waitForURL(/\/projects/)
const auth = await login.storageState()
await login.close()

for (const theme of THEMES) {
  const ctx = await browser.newContext({ storageState: auth, viewport: { width: 1280, height: 800 }, reducedMotion: 'reduce' })
  await ctx.route(u => ['http:', 'https:'].includes(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort())
  await ctx.addInitScript(({ project, theme }) => {
    localStorage.setItem('network-diagram:current-project', project)
    localStorage.setItem('network-diagram:ui-mode', 'expert')
    localStorage.setItem('network-diagram:ui-mode-explicit', '1')
    localStorage.setItem('network-diagram:theme', theme)
  }, { project: PROJECT, theme })
  const page = await ctx.newPage()
  await page.goto(`${BASE}/`); await page.waitForLoadState('networkidle')
  await page.evaluate(async n => { const { projectsApi } = await import('/src/api/projects.ts'); await projectsApi.activate(n) }, PROJECT)
  await page.reload(); await page.waitForLoadState('networkidle')
  await page.getByRole('link', { name: /Resume project/ }).click().catch(() => {})
  await page.waitForLoadState('networkidle'); await page.waitForTimeout(2500)

  // The toast: success, error and a plain one, as the app raises them.
  await page.evaluate(async () => {
    // The app's own react-hot-toast instance (same ?v= URL as the app imported), so its Toaster renders these.
    const url = performance.getEntriesByType('resource').map(r => r.name).find(n => /react-hot-toast\.js/.test(n))
    const { default: toast } = await import(url)
    toast.success('Scenario saved'); toast.error('Solve failed: infeasible'); toast('Autosaved 2 changes')
  })
  await page.waitForTimeout(900)
  await page.screenshot({ path: path.join(OUT, `toast-${theme}.jpg`), type: 'jpeg', quality: 72 })

  // The crashed panel: the app's ErrorBoundary around a child that throws, mounted over the page.
  await page.evaluate(async () => {
    const [rd, rx, { ErrorBoundary }] = await Promise.all([
      import('/node_modules/.vite/deps/react-dom_client.js'), import('/node_modules/.vite/deps/react.js'), import('/src/components/ErrorBoundary.tsx'),
    ])
    const createRoot = (rd.createRoot || rd.default.createRoot), React = rx.default || rx
    const host = document.createElement('div')
    host.style.cssText = 'position:fixed;top:80px;left:120px;width:620px;height:360px;z-index:99999;border:1px solid var(--border, #888);background:var(--bg, Canvas)'
    document.body.appendChild(host)
    const Boom = () => { throw new Error('Cannot read properties of undefined (reading "map")') }
    createRoot(host).render(React.createElement(ErrorBoundary, { label: 'Comparison failed to render' }, React.createElement(Boom)))
  })
  await page.waitForTimeout(700)
  await page.screenshot({ path: path.join(OUT, `crashed-${theme}.jpg`), type: 'jpeg', quality: 72 })
  await ctx.close()
}
await browser.close()
console.log('done', OUT)
