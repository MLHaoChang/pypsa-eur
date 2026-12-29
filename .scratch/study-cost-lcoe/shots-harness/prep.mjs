// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRequire } from 'node:module'
import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
export const S=process.env.SHOTS_DIR, BASE='http://127.0.0.1:5180'
export async function session(opts={}) {
  const b = await chromium.launch()
  // One login for the whole run: the study's own solve is held for the session that ran it.
  const state = S+'/login.json', again = fs.existsSync(state)
  const ctx = await b.newContext({ viewport:{width:1440,height:1200}, deviceScaleFactor:1, ...(again ? {storageState:state} : {}), ...opts })
  const p = await ctx.newPage()
  if (!again) {
    const pw = fs.readFileSync(S+'/data/dev-admin-password','utf8').trim()
    await p.goto(BASE+'/')
    await p.getByLabel('Email').fill('admin@example.com'); await p.getByLabel('Password').fill(pw)
    await p.getByLabel('Password').press('Enter'); await p.waitForTimeout(1500)
    await ctx.storageState({path:state})
  }
  const csrf=(await ctx.cookies()).find(c=>c.name==='pypsa_gui_csrf')?.value
  const api=async(method,url,data,params)=>{ const r=await p.request.fetch(`${BASE}/api${url}`,{method,headers:{'X-CSRF-Token':csrf,Origin:BASE},data,params,timeout:120000})
    if(r.status()>=300) throw new Error(`${method} ${url}: ${r.status()} ${(await r.text()).slice(0,300)}`); return r.json() }
  return {b,ctx,p,api}
}
