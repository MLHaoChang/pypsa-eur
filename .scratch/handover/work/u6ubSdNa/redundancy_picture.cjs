const { chromium } = require('playwright')
const S=process.env.OUT_DIR || '.'
const note='the cost leaves out the 50 MW supply behind it. Only that supply\'s running cost is counted.'
const red={options:[
 {scenario_id:'base',status:'ok',condition:'optimal',cost_at_target_eur:9.1e6,achieved_ens_mwh:310,meets_target:false},
 {scenario_id:'n1_generation',status:'not_applicable',not_applicable:true,condition:'the site has no electrical load for a spare to back up'},
 {scenario_id:'n1_conversion',status:'ok',condition:'optimal',cost_at_target_eur:9.6e6,achieved_ens_mwh:0,meets_target:true,cost_note:note},
 {scenario_id:'parallel_storage@1',status:'ok',condition:'optimal',cost_at_target_eur:10.4e6,achieved_ens_mwh:0,meets_target:true}],
 selection:{selected_id:'n1_conversion',note:'Not compared: Spare generation.'}}
const report={archetype:'weak_flexible',completeness:{target:'ok',redundancy:'ok'},cost_at_target_eur:9.6e6,ens_cap_permyriad:1,achieved_ens_permyriad:0}
;(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1100,height:1400},deviceScaleFactor:2})
p.on('pageerror',e=>console.log('ERR',e.message.slice(0,200)))
await p.route(u=>u.pathname.startsWith('/api/'),r=>{const u=r.request().url()
 const j=x=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(x)})
 if(u.includes('eh_study'))return j({status:'done',study:'eh_study',archetype:'weak_flexible',report})
 if(u.includes('eh_redundancy'))return j(red)
 if(u.includes('reliability_goal'))return j({target_lole_h:{value:null,source:'default'},ens_cap_permyriad:{value:1,source:'stored'},mc_draws:{value:500,source:'default'},site_archetype:{value:'weak_flexible',source:'template'}})
 return r.fulfill({status:204,body:''})})
await p.goto('http://127.0.0.1:5199/shot.html')
await p.getByTestId('eh-reference-design-toggle').click()
const t=p.getByTestId('eh-redundancy');await t.waitFor({timeout:30000});await t.screenshot({path:S+'/redundancy-dark.png'})
await b.close()})().catch(e=>{console.log(String(e).slice(0,600));process.exit(1)})
