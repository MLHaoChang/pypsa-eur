// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRequire } from 'node:module'; import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const S='/tmp/claude-0/s/985384511701/scratchpad/shots/', BASE='http://127.0.0.1:5180', J=f=>JSON.parse(fs.readFileSync(S+f))
const loop=J('loop.json'), ok=J('front-ok.json'), pt=(t,s)=>({target_permyriad:t,status:s,point:null})
const front={...ok, knee:null, targets_permyriad:[1000,500,100,50,10], points:[ok.points[0],{...ok.points[2],target_permyriad:500}, pt(100,'terminated_by_limit (gap 0.31)'), pt(50,'infeasible_or_unbounded'), pt(10,'infeasible')]}
front.points=[ok.points[0], ok.points.find(p=>p.target_permyriad===100), pt(50,'terminated_by_limit (gap 0.31)'), pt(20,'infeasible_or_unbounded'), pt(10,'infeasible')]
front.targets_permyriad=front.points.map(p=>p.target_permyriad)
const V='Failed: round 1 hit the time limit before it finished, so it has no result. Raise or remove the time limit in the solver settings and run the sizing loop again.'
const irow={intent:'B',status:'failed',outcome:'failed',verdict:V,cost_eur:null,assets:{},transformer_mva:null,statcom_mvar:null,checks:[],basis_note:'',warnings:[],backup_autonomy_h:null,backup_energy_mwh:null}
const b=await chromium.launch()
if(!process.env.ONLY){ const ctx=await b.newContext({storageState:S+'auth.json'}); const p=await ctx.newPage(); await p.goto(BASE+'/login')
  console.log('hub', await p.evaluate(async x=>{ const {projectsApi}=await import('/src/api/projects.ts'), {ioApi}=await import('/src/api/io.ts'), {default:c}=await import('/src/api/client.ts'); try{
   if(!(await projectsApi.list()).some(q=>q.name==='Hub site')) await projectsApi.createFromTemplate('eh_microgrid_staged','Hub site',{}); await projectsApi.activate('Hub site')
   await ioApi.importNetcdf(new File([Uint8Array.from(atob(x),c=>c.charCodeAt(0))],'lp.nc'))
   await c.put('/simulation/solver_config',{solver_name:'highs',voll:3000,target_lole_h:5,mc_draws:500,solve_strategy:'full',fixed_sizes:'off',solver_options:{simplex_iteration_limit:5,presolve:'off'}})
   return JSON.stringify((await c.post('/projects/'+encodeURIComponent('Hub site'),null,{params:{force:true}})).data) }catch(e){return JSON.stringify(e?.response?.data??String(e))} }, fs.readFileSync(S+'lp.nc').toString('base64'))); await ctx.close() }
const SHOTS=[ // name, project, mode, theme
 ['failure','Stopped','expert','light'],['failure','Stopped','guided','light'],
 ['frontier','Hub site','expert','light'],['loop','Hub site','expert','light'],['loop','Hub site','expert','dark'],
 ['windows','Windows','expert','light'],['windows','Windows','guided','light'],['sizing','Curve','expert','light']]
for (const [what,proj,mode,theme] of SHOTS) {
  if (process.env.ONLY && !process.env.ONLY.split(',').includes(what)) continue
  const f=`${S}out/${what}-${mode}-${theme}.png`
  const ctx=await b.newContext({storageState:S+'auth.json',viewport:{width:1280,height:1000},deviceScaleFactor:2,reducedMotion:'reduce'})
  await ctx.addInitScript(({mode,theme,proj})=>{const s=(k,v)=>localStorage.setItem('network-diagram:'+k,v); s('current-project',proj);s('ui-mode',mode);s('ui-mode-explicit','1');s('theme',theme)},{mode,theme,proj})
  const p=await ctx.newPage(); p.setDefaultTimeout(6000)
  try {
    if(what==='loop') await p.route(u=>u.pathname==='/api/results/coupling_loop',r=>r.request().method()==='GET'?r.fulfill({json:loop}):r.continue())
    if(what==='frontier') await p.route(u=>u.pathname==='/api/results/frontier',r=>r.request().method()==='GET'?r.fulfill({json:front}):r.continue())
    if(what==='sizing') await p.route(u=>u.pathname.endsWith('/intent-comparison'),r=>r.fulfill({json:{status:'done',progress:{B:'done'},rows:[irow],error:null}}))
    await p.goto(`${BASE}/login`); const act=await p.evaluate(async n=>{const {projectsApi}=await import('/src/api/projects.ts'); try{await projectsApi.activate(n);return 'ok'}catch(e){return JSON.stringify(e?.response?.data)}},proj); if(act!=='ok')console.log(proj,act)
    await p.goto(`${BASE}/app?project=${encodeURIComponent(proj)}`); await p.waitForTimeout(2000)
    if(what==='failure'){ await p.evaluate(async()=>{ const {default:c}=await import('/src/api/client.ts'); await c.put('/simulation/solver_config',{solver_name:'highs',voll:3000,solve_strategy:'full',fixed_sizes:'off',solver_options:{simplex_iteration_limit:5,presolve:'off'}}) }); await p.getByRole('button',{name:/^Run LOPF/}).click(); await p.waitForFunction(async()=>!!(await import('/src/store/simulationStore.ts')).useSimulationStore.getState().lastFailure,null,{timeout:20000}) }
    await p.evaluate(async(w)=>{ const u=(await import('/src/store/uiStore.ts')).useUIStore.getState(); if(w==='failure') u.setSlidePanel('issues'); else if(w==='sizing') u.setSlidePanel('campusStudy'); else {u.setSlidePanel('results'); u.requestResultsTab(w==='windows'?'summary':'adequacy')} },what)
    let t
    if(what==='failure') t=p.getByText('Solver iteration limit reached').locator('xpath=ancestor::div[contains(@class,"border-l-4")][1]')
    if(what==='loop'){ t=p.getByTestId('loop-panel'); await t.waitFor(); if(!await p.getByTestId('loop-verdict').count()) await p.getByTestId('loop-toggle').click(); await p.getByTestId('loop-verdict').waitFor() }
    if(what==='frontier'){ t=p.getByTestId('frontier-panel'); await t.waitFor(); if(!await p.getByText(/have no result|has no result/).count()) await t.getByRole('button').first().click(); await p.getByText(/have no result|has no result/).waitFor() }
    if(what==='windows') t=p.getByTestId('operational-gap-stopped').locator('xpath=ancestor::*[self::section or contains(@class,"rounded")][1]')
    if(what==='sizing') t=p.getByTestId('intent-table')
    await t.first().waitFor(); await t.first().scrollIntoViewIfNeeded(); await p.waitForTimeout(600); await t.first().screenshot({path:f}); console.log('ok',f)
  } catch(e){ console.log('FAIL',what,mode,e.message.slice(0,300)); await p.screenshot({path:f.replace('.png','.FAIL.png')}).catch(()=>{}) }
  await ctx.close()
}
await b.close()
