// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { session } from './prep.mjs'
const {b,p,api}=await session()
for (const [name,tid,cut] of [['Hydrogen hub 2','eh_h2_hub_staged',true],['Data centre 2','eh_datacenter_staged',false]]) {
  if (process.env.ONLY && process.env.ONLY!==name) continue
  const e=encodeURIComponent(name), t0=Date.now()
  await api('POST',`/projects/from_template/${tid}`,undefined,{name}).catch(async err=>{ if(!/409|400/.test(err.message)) throw err; console.log(err.message)})
  const a=(await api('GET',`/projects/${e}/eh_template`)).recommended_archetype
  const rev=(await api('GET',`/projects/${e}/site-anchor`)).revision
  await api('PUT',`/projects/${e}/site-anchor`,{anchor:{lat:52.52,lng:13.4,source:'manual',confirmed:true},expected_revision:rev})
  if (cut) for (const l of await api('GET','/network/links')) if (l.name.includes('electrolyser'))
    await api('PUT',`/network/links/${l.name}`,{...l,p_nom:l.name==='electrolyser'?10:0.001,p_nom_extendable:false})
  await api('POST','/results/eh_study',{archetype:a})
  for(;;){ const s=await api('GET','/results/eh_study'); if(!['running','queued'].includes(s.status)){console.log(name,s.status,JSON.stringify(s.report?.completeness),(Date.now()-t0)/1000);break} await p.waitForTimeout(2000)}
  await api('POST',`/projects/${e}`,undefined,{force:true,rebind:true})
}
await b.close()
