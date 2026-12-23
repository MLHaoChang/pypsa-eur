// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict'

// A control that moves between press and release gets no click, so these stay where they are first painted.
const CONTROLS = ['[data-testid="ui-mode-guided"]', '[data-testid="ui-mode-expert"]',
  'button[aria-label$="properties panel"]', '[data-testid="header-settings"]', ':scope > :last-child > :last-child > :last-child']

/** Reloads the open project with slow answers and compares every painted frame, in both modes and on narrow and wide windows. */
export async function headerKeepsItsPlaces(page, { widths = [1024, 1280, 1440, 1920] } = {}) {
  const size = page.viewportSize()
  const mode = await page.evaluate(() => localStorage.getItem('network-diagram:ui-mode'))
  await page.addInitScript(controls => {
    const seen = window.__headerPlaces = {}
    const frame = () => {
      const header = document.querySelector('header[data-no-panel-close]')
      for (const control of header ? controls : []) {
        const box = header.querySelector(control)?.getBoundingClientRect()
        const at = box ? `${Math.round(box.x)},${Math.round(box.y)}` : 'missing'
        const places = seen[control] ??= []
        if (places.at(-1) !== at) places.push(at)
      }
      // Run's label changes; only its right edge has to stay.
      const run = header?.querySelector('[data-testid="run-button"]')?.getBoundingClientRect()
      const at = run && `${Math.round(run.right)},${Math.round(run.y)}`
      const places = seen.run ??= []
      if (at && places.at(-1) !== at) places.push(at)
      requestAnimationFrame(frame)
    }
    requestAnimationFrame(frame)
  }, CONTROLS)
  // Every route answers after its own delay, so each late part of the header arrives by itself.
  const isApi = url => url.pathname.startsWith('/api/')
  await page.route(isApi, async route => {
    const name = new URL(route.request().url()).pathname
    const delay = /\/(health|me)$/.test(name) ? 0 : [...name].reduce((sum, c) => (sum * 31 + c.charCodeAt(0)) % 1500, 0)
    await new Promise(resolve => setTimeout(resolve, delay))
    await route.continue().catch(() => {}) // the page may have been left meanwhile
  })
  try {
    for (const m of ['guided', 'expert']) for (const width of widths) {
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate(value => localStorage.setItem('network-diagram:ui-mode', value), m)
      await page.reload()
      await page.getByRole('group', { name: 'Interface mode' }).waitFor()
      if (m === 'expert') await page.getByTestId('run-blocker').waitFor()
      else await page.getByTestId('hub-design-panel').waitFor()
      await page.waitForTimeout(2000)
      const places = await page.evaluate(() => window.__headerPlaces)
      for (const control of CONTROLS) {
        assert.equal(places[control]?.length, 1, `${m}, ${width} px: ${control} moved: ${places[control]?.join(' > ')}`)
        assert.notEqual(places[control][0], 'missing', `${m}, ${width} px: ${control} is missing`)
      }
      assert.ok(places.run.length <= 1, `${m}, ${width} px: Run moved: ${places.run.join(' > ')}`)
      if (m === 'expert') assert.equal(places.run.length, 1, `${width} px: Run is missing`)
      const last = await page.locator('header[data-no-panel-close] > :last-child > :last-child > :last-child').boundingBox()
      assert.ok(last.x + last.width <= width, `${m}, ${width} px: the account menu is outside the window`)
    }
  } finally {
    await page.unroute(isApi)
    await page.evaluate(value => localStorage.setItem('network-diagram:ui-mode', value), mode)
    await page.setViewportSize(size)
  }
}
