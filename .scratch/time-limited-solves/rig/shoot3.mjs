// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRequire } from 'node:module'; import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const S='/tmp/claude-0/s/985384511701/scratchpad/shots/', BASE='http://127.0.0.1:5180'
const b=await chromium.launch()
for (const what of (process.env.ONLY||'windows,failure').split(',')) {
  const proj=what==='windows'?'Windows':'Stopped'
  const ctx=await b.newContext({storageState:S+'auth.json',viewport:{width:1280,height:1000},deviceScaleFactor:2,reducedMotion:'reduce'})
  await ctx.addInitScript(p=>{const s=(k,v)=>{ localStorage.setItem('network-diagram:'+k,v)}; s('current-project',p);s('ui-mode','expert');s('ui-mode-explicit','1');s('theme','light')},proj)
  const p=await ctx.newPage(); p.setDefaultTimeout(8000)
  const panel=w=>p.evaluate(async w=>{const u=(await import('/src/store/uiStore.ts')).useUIStore.getState(); if(w==='failure')u.setSlidePanel('issues'); else {u.setSlidePanel('results');u.requestResultsTab('summary')}},w)
  try{
    await p.route(u=>u.pathname==='/api/results/operational_gap',async r=>{const q=await r.fetch(); if(!q.ok()) return r.fulfill({response:q}); const j=await q.json(); if(j.windows) j.windows.stopped=1; return r.fulfill({response:q,json:j})})
    await p.goto(BASE+'/login'); await p.evaluate(async n=>(await import('/src/api/projects.ts')).projectsApi.activate(n),proj)
    await p.goto(`${BASE}/app?project=${proj}`); await p.waitForTimeout(2000)
    await p.evaluate(async w=>{const {default:c}=await import('/src/api/client.ts'); await c.put('/simulation/solver_config', w==='failure'
      ?{solver_name:'highs',voll:3000,solve_strategy:'full',fixed_sizes:'off',solver_options:{simplex_iteration_limit:5,presolve:'off'}}
      :{solver_name:'highs',voll:0,solve_strategy:'rolling',rolling_horizon:2,rolling_overlap:0,fixed_sizes:'nameplate',solver_options:{}})},what)
    console.log('buttons', (await p.getByRole('button',{name:/run/i}).allInnerTexts()).slice(0,6)); await p.getByRole('button',{name:/Run (LOPF|study)|^Run/}).first().click()
    await p.waitForFunction(async w=>{const s=(await import('/src/store/simulationStore.ts')).useSimulationStore.getState(); return w==='failure'?!!s.lastFailure:true},what,{timeout:20000})
    if(what==='windows'){ await p.waitForTimeout(1500); for(let i=0;i<40;i++){ const s=await p.evaluate(async()=>(await (await import('/src/api/client.ts')).default.get('/simulation/status')).data); if(!s.running&&!['running','queued'].includes(s.status)){console.log(s.status,s.condition);break}; await p.waitForTimeout(500)}
      console.log(JSON.stringify(await p.evaluate(async()=>{const d=(await (await import('/src/api/client.ts')).default.get('/results/operational_gap')).data; return [d.flag,d.windows]}))) }
    for(const mode of ['expert','guided']){
      if(mode==='guided'){ await p.evaluate(async()=>{const st=(await import('/src/store/uiStore.ts')).useUIStore.getState(); (st.setUiMode||st.setUIMode||st.setMode)('guided')}); await p.waitForTimeout(1200); const sk=p.getByText('Skip tour'); if(await sk.count()) await sk.first().click() }
      await panel(what); await p.waitForTimeout(1200)
      const t=(what==='failure'? p.getByText('Solver iteration limit reached').locator('xpath=ancestor::div[contains(@class,"border-l-4")][1]') : p.getByTestId('operational-gap-stopped').locator('xpath=ancestor::*[self::section or contains(@class,"rounded")][1]')).first()
      await t.waitFor(); await t.scrollIntoViewIfNeeded(); await t.screenshot({path:`${S}out/${what}-gap-${mode}-light.png`}); console.log('ok',what,mode)
    }
  }catch(e){console.log('FAIL',what,e.message.slice(0,250)); await p.screenshot({path:`${S}out/${what}.FAIL.png`}).catch(()=>{})}
  await ctx.close()
}
await b.close()
