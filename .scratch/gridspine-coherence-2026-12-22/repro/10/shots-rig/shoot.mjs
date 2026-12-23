import { createRequire } from 'node:module'
import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const pw = fs.readFileSync(process.env.PWFILE, 'utf8').trim(), OUT = process.env.OUT
const b = await chromium.launch()
const p = await b.newPage({ viewport: { width: 1240, height: 900 }, deviceScaleFactor: 2 })
p.on('console', m => m.type() === 'error' && console.log('CONSOLE', m.text().slice(0, 300))); p.on('pageerror', e => console.log('PAGEERR', String(e).slice(0, 300)))
try {
  await p.goto('http://127.0.0.1:5180/')
  await p.getByLabel('Email').fill('admin@example.com'); await p.getByLabel('Password').fill(pw)
  await p.getByRole('button', { name: 'Sign in' }).click(); await p.getByRole('link', { name: /Study quiet site/ }).first().waitFor()
  const theme = async t => { const x = p.getByRole('button', { name: /^(Switch to )?(light|dark) theme$/i }).first(); if (new RegExp(t, 'i').test(await x.innerText() + await x.getAttribute('aria-label'))) await x.click() }
  for (const [proj, id, out, t] of [['Study quiet site', 'source-notes', 'left-out-light', 'light'], ['Study quiet site', 'source-notes', 'left-out-dark', 'dark'], ['Study battery site', 'study-error', 'refused-light', 'light'], ['Study reused run', 'source-notes', 'reused-light', 'light'], ['Study of an old dispatch', 'source-notes', 'project-changed-light', 'light']].filter(x => !process.env.ONLY || process.env.ONLY.split(',').includes(x[2]))) {
    await p.goto('http://127.0.0.1:5180/')
    await p.getByRole('link', { name: new RegExp(proj) }).first().click()
    await p.getByRole('button', { name: 'Expert', exact: true }).click()
    await theme(t)
    const at = p.getByTestId(id)
    for (let i = 0; i < 6 && !await at.isVisible(); i++) { if (i) await p.getByRole('button', { name: /Planning/ }).first().click(); await p.waitForTimeout(3000) }
    await at.waitFor({ timeout: 20000 })
    await p.waitForTimeout(5000)
    console.log((await p.getByLabel('Source project').locator('option').allInnerTexts().catch(() => [])).join('|')); await p.getByTestId('study-panel-note').locator('..').screenshot({ path: `${OUT}/${out}.png`, animations: 'disabled' })
    console.log(out, (await at.innerText()).slice(0, 700))
  }
} catch (e) { console.log(String(e).slice(0, 600)); await p.screenshot({ path: `${OUT}/debug.png` }) } finally { await b.close() }
