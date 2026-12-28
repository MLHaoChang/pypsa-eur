// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRequire } from 'node:module'; import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
export const OUT = process.env.OUT ?? '/tmp/t/shots/out'; fs.mkdirSync(OUT, { recursive: true })
const pw = fs.readFileSync(process.env.PWFILE, 'utf8').trim()
export async function open(mode, theme) {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1440, height: 1300 }, deviceScaleFactor: 2, colorScheme: theme })
  await ctx.addInitScript(([m, t]) => { localStorage.setItem('network-diagram:ui-mode', m); localStorage.setItem('network-diagram:ui-mode-explicit', '1')
    localStorage.setItem('network-diagram:theme', t); localStorage.setItem('network-diagram:theme-schema', '2') }, [mode, theme])
  const p = await ctx.newPage(); await p.goto('http://127.0.0.1:5180/')
  await p.getByLabel('Email').fill('admin@example.com'); await p.getByLabel('Password').fill(pw)
  await p.getByRole('button', { name: 'Sign in' }).click()
  await p.getByRole('link', { name: /Harbour plant/ }).first().click(); await p.waitForTimeout(3500)
  return { b, p }
}
