// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRequire } from 'node:module'; import fs from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const S='/tmp/claude-0/s/985384511701/scratchpad/shots/', BASE='http://127.0.0.1:5180'
const b = await chromium.launch(); const ctx = await b.newContext(); const p = await ctx.newPage()
await p.goto(BASE+'/login'); await p.fill('input[type=email]','admin@example.com'); await p.fill('input[type=password]', fs.readFileSync(S+'data/dev-admin-password','utf8').trim()); await p.keyboard.press('Enter'); await p.waitForURL(/projects/)
const api = (m,u,d,params) => p.evaluate(async([m,u,d,params])=>{ const {default:c}=await import('/src/api/client.ts'); try{ const r=await c.request({method:m,url:u,data:d,params,skipErrorToast:true}); return r.data }catch(e){ return {ERR:e?.response?.status, detail:e?.response?.data ?? String(e)} } },[m,u,d,params])
const wait = async (u,busy=['running','queued','idle']) => { for(let i=0;i<50;i++){ const r=await api('get',u); if(r?.ERR) return r; if(r&&!busy.includes(r.status)) return r; await p.waitForTimeout(500)} }
const load = async (nc,name) => { const x=fs.readFileSync(S+nc).toString('base64'); const r=await p.evaluate(async([x,n])=>{ const {ioApi}=await import('/src/api/io.ts'); const f=new File([Uint8Array.from(atob(x),c=>c.charCodeAt(0))],n); return ioApi.importNetcdf(f)},[x,nc]); return api('post','/projects/'+name,null,{force:true,rebind:true}) }
const cfg = o => api('put','/simulation/solver_config',{solver_name:'highs',voll:3000,...o})
const run = async()=>{ const r=await api('post','/simulation/run'); if(r?.ERR) return r; return wait('/simulation/status') }
const log=(k,v)=>console.log(k, JSON.stringify(v)?.slice(0,700))
log('lp', await load('lp.nc','Stopped')); log('cfg',await cfg({solver_options:{},solve_strategy:'full',fixed_sizes:'off'})); log('run', await run()); log('hist', (await api('get','/simulation/log_history'))?.lines?.slice(-12))
await cfg({solver_options:{time_limit:1e-6}})
const P=await api('post','/results/coupling_loop',{target_lole_h:5,draws:500,seed:5,max_solves:3}); log('post',P); const L=await wait('/results/coupling_loop',['running']); log('loop', L); fs.writeFileSync(S+'loop.json',JSON.stringify(L))
await api('post','/results/frontier',{targets_permyriad:[100,50]}); const F=await wait('/results/frontier',['running']); log('frontier', F); fs.writeFileSync(S+'front-stop.json',JSON.stringify(F))
await cfg({solver_options:{}}); await api('post','/results/frontier',{targets_permyriad:[1000,500,100,50]}); const G=await wait('/results/frontier',['running']); log('frontier ok', G); fs.writeFileSync(S+'front-ok.json',JSON.stringify(G))
await api('post','/projects/Stopped',null,{force:true})
log('mip', await load('mip.nc','Curve')); const FS={solve_strategy:'full',fixed_sizes:'off'}; await cfg({...FS,solver_options:{mip_max_improving_sols:1,mip_rel_gap:0,presolve:'off'}}); await api('post','/results/frontier',{targets_permyriad:[100,50]}); const M=await wait('/results/frontier',['running']); log('mip front', M); fs.writeFileSync(S+'front-mip.json',JSON.stringify(M??null))
log('op', await load('op.nc','Windows')); log('cfg', await cfg({voll:0,solve_strategy:'rolling',rolling_horizon:2,rolling_overlap:0,fixed_sizes:'nameplate'})); log('run', await run())
log('gap', await api('get','/results/operational_gap')); await api('post','/projects/Windows',null,{force:true})
await ctx.storageState({path:S+'auth.json'}); await b.close()
