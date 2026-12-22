// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { session, S, BASE } from './prep.mjs'
const only=process.argv[2]

const {b,p,api}=await session({viewport:{width:680,height:1100},deviceScaleFactor:2})
const REASON="the plan was solved one period at a time, so the solve's cost covers only the last period"
p.on('pageerror',e=>console.log('ERR',e.message.slice(0,300))); p.on('console',m=>{if(m.type()==='error')console.log('C',m.text().slice(0,200))})
const ids=Object.fromEntries((await api('GET','/projects/')).map(x=>[x.name,x.id??x.project_id]))
const pt=(e,ens,h)=>({target_permyriad:e,status:'cost_not_established',cost_reason:REASON,binding:'ens_cap',period_basis:'npv_multi_period',
  point:{cap_mwh:ens,achieved_ens_mwh:ens,achieved_shed_hours:h,total_system_cost_eur:null,engine:'lp',fidelity:'copperplate'}})
const pts=[pt(10,412.6,96),pt(5,206.3,61),pt(1,41.3,18)]
function noCost(rep){ if(!rep?.sections) return rep
  rep.cost_at_target_eur=null
  rep.completeness.cost='not_established'; rep.sections.cost={status:'not_established',note:'Study cost not established: '+REASON,payload:{reason:'objective_covers_last_period_only',total_system_cost_eur:null}}
  const note='Cost per MWh served not established: '+REASON
  rep.tea={...rep.tea,lcoe_eur_per_mwh:null,lcoe_status:'not_established',lcoe_note:'Not established: '+REASON,notes:note}
  rep.completeness.tea='not_established'; rep.sections.tea={status:'not_established',note,payload:rep.tea}
  rep.completeness.frontier='ok'; rep.sections.frontier={status:'ok',note:null,payload:{...rep.sections.frontier?.payload,points:pts,knee_index:null}}
  return rep }
const H='Hydrogen hub 2',D='Data centre 2'
const J=[
 // First, on the project seeded last: opening another drops the study's solve, and Summary then shows only the verdict.
 ['3-summary-cost-not-established',D,'summary','light',true,null],
 ['4-guided-results-product-short',H,'results','light',false,'hub-results-headline'],
 ['4-guided-results-product-short-dark',H,'results','dark',false,'hub-results-headline'],
 ['4-review-delivery-not-met',H,'improve','light',false,null],
 ['3-guided-cost-not-established',D,'results','light',true,'hub-results-headline'],
 ['3-guided-cost-not-established-dark',D,'results','dark',true,'hub-results-headline'],
 ['3-guided-cost-not-established-operation',D,'results','light',true,'hub-chapters'],
 ['3-expert-frontier-cost-not-established',D,'eh','light',true,'eh-frontier'],
 ['3-frontier-cost-not-established',D,'frontier','light',true,null],
 ['3-front-cost-not-established',D,'front','light',true,null],
 ['5-guided-old-project',D,'results','light',false,'hub-results-headline'],
 ['5-expert-old-project',D,'eh','light',false,null],
]
for (const [name,proj,c,theme,mock,tid] of J) {
  if (only ? !name.startsWith(only) : name.startsWith('5-')) continue
  await api('POST',`/projects/${ids[proj]}/activate`)
  if (name.startsWith('5-')) await api('GET',`/projects/${encodeURIComponent(proj)}`)  // read the file again
  await p.unrouteAll({behavior:'ignoreErrors'})
  if (mock) {
    await p.route(/\/api\/results\/(eh_study|eh_reference_design)(\?.*)?$/, async r=>{const x=await r.fetch();const j=await x.json(); noCost(j?.report??j); await r.fulfill({response:x,json:j})})
    await p.route(/\/api\/results\/frontier$/, r=>r.fulfill({json:{status:'done',points:pts,knee:null,voll_eur_per_mwh:5000,base_restored:true}}))
    await p.route(/\/api\/results\/objective_decomposition/, async r=>{const x=await r.fetch();const j=await x.json().catch(()=>({}))??{}; await r.fulfill({json:{...j,cost_before_shortfall_eur:null,cost_before_shortfall_reason:REASON,served_from:'study'}})})
  }
  const wide=['eh','frontier','front','summary'].includes(c)
  await p.setViewportSize({width:wide?1000:680,height:1100})
  await p.goto(`http://127.0.0.1:5181/shots3060.tmp.html?c=${c}&theme=${theme}&project=${encodeURIComponent(proj)}`)
  if (['eh','frontier','front'].includes(c)) { await p.waitForTimeout(1500); const btn=p.getByTestId('harness').locator('button').first(); if (await btn.getAttribute('aria-expanded')!=='true') await btn.click() }
  if (c==='improve') { const w=p.getByTestId('harness').getByRole('button',{name:/Why/}).first(); await w.click({timeout:15000}).catch(()=>console.log('no Why')) }
  if (c==='summary') for (let k=3;;k--) {  // the line the shot is for; Vite may answer 504 while it rebuilds its dependency cache
    try { await p.getByTestId('summary-study-cost-reason').waitFor({timeout:40000}); break } catch(e) { if(k===1) throw e; console.log('reload'); await p.reload() }
  }
  await p.waitForTimeout(3500)
  let el=p.getByTestId('harness')
  if (tid && await p.getByTestId(tid).count()) el=p.getByTestId(tid).first(); else if (tid) console.log('no',tid)
  await el.screenshot({timeout:8000,path:`${S}/shots/${name}.png`,animations:'disabled'}); console.log(name)
}
await b.close()
