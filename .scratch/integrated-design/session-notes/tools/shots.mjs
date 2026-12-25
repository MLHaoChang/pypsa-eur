import { createRequire } from 'node:module'; const { chromium } = createRequire('/home/user/pypsa-eur/')('playwright')
import fs from 'node:fs'
const S='/tmp/claude-0/s/269909315304/scratchpad', B='http://127.0.0.1:5173', out=process.argv[2]
fs.mkdirSync(out,{recursive:true})
const designs=JSON.parse(fs.readFileSync(S+'/show/pypsa-gui/frontend/src/pages/results/__fixtures__/integratedDesign.json','utf8'))
const only=process.argv[3]
const b=await chromium.launch(); const problems=[]
const WITH=designs[process.env.FIX||'not_reached']
const shots=[]
for (const m of ['guided','expert']) for (const s of ['goal','run','tab-none','tab-result','summary']) shots.push(['light',m,s])
shots.push(['dark','guided','goal'],['dark','expert','tab-result'])
for (const [theme,mode,s] of shots) {
  const id=`listed-${theme}-${mode}-${s}`; if (only && !id.includes(only)) continue
  const ctx=await b.newContext({viewport:{width:1440,height:s==='goal'?1500:1000},deviceScaleFactor:+(process.env.DPR||1),reducedMotion:'reduce',colorScheme:theme,storageState:S+'/state.json'})
  await ctx.addInitScript(([t,m])=>{localStorage.setItem('network-diagram:theme',t);localStorage.setItem('network-diagram:ui-mode',m);localStorage.setItem('network-diagram:ui-mode-explicit','1')},[theme,mode])
  const p=await ctx.newPage(); p.on('pageerror',e=>problems.push(id+': '+e.message))
  if(s==='tab-result'||s==='summary') await p.route('**/api/projects/*/integrated-design',r=>r.fulfill({json:s==='summary'?{...WITH,state:'out_of_date',text:'The goal has changed since this run.'}:WITH}))
  await p.goto(B+'/projects'); await p.locator('button,a').filter({hasText:'Open Data centre'}).first().evaluate(e=>e.click()); await p.waitForURL(u=>!u.pathname.endsWith('/projects'),{timeout:15000}); await p.waitForTimeout(3000)
  await p.evaluate(async ([t,m,s])=>{ document.documentElement.classList.toggle('dark',t==='dark'); document.documentElement.dataset.theme=t
    const {useUIStore:U}=await import('/src/store/uiStore.ts'); const nav=await import('/src/layout/flowNavigation.ts')
    U.getState().setUiMode(m); U.setState({assistantDockOpen:false})
    if(s==='goal') nav.openDesignGoal()
    else if(s==='run'){ if(m==='guided') nav.openSectionInGuided('readiness'); else nav.openSectionInExpert('readiness') }
    else nav.showResultsTab(s==='summary'?'summary':'integrated_design')
  },[theme,mode,s])
  await p.waitForTimeout(3500)
  const skip=p.getByRole('button',{name:'Skip tour'}); if(await skip.count()) { await skip.click(); await p.waitForTimeout(300) }
  if(s==='run'){ await p.getByRole('button',{name:'Run the integrated design'}).scrollIntoViewIfNeeded().catch(e=>problems.push(id+': no run button')) ; await p.waitForTimeout(400)}
  await p.screenshot({path:`${out}/${id}.png`}); console.log(id)
  await ctx.close()
}
console.log(problems); await b.close()
