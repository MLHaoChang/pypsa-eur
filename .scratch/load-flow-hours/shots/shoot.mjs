import { chromium } from '/opt/node22/lib/node_modules/playwright/index.mjs'
import fs from 'fs'
const D=process.argv[2], only=process.argv[3], theme=process.argv[4]||'light'
const b=await chromium.launch(), x=await b.newContext({viewport:{width:1500,height:1000},deviceScaleFactor:1})
const p=await x.newPage()
const base='http://127.0.0.1:5173'
const pw=fs.readFileSync(D+'/app/app/dev-admin-password','utf8').trim()
await x.request.post(base+'/api/auth/login',{data:{email:'admin@example.com',password:pw}})
const h={'X-CSRF-Token':(await x.cookies()).find(c=>c.name==='pypsa_gui_csrf')?.value||''}
const cases=[['1-partly','Partly solved','loadflow'],['2-none','Not solved','loadflow'],['3-above','Above limit','loadflow'],['4-failed','Failed flow','loadflow'],['5-dispatch','Partly solved','dispatch']]
const list=await (await x.request.get(base+'/api/projects/')).json()
for (const [id,name,tab] of cases) for (const mode of ['expert','guided']) {
  if (only && !id.startsWith(only)) continue
  const pr=(Array.isArray(list)?list:list.projects).find(q=>q.name===name)
  await p.goto(base+'/projects'); await p.waitForTimeout(1200)
  await p.goto(`${base}/app?project=${pr.id}`); await p.waitForTimeout(5000)
  await p.evaluate(async ({mode,tab,theme})=>{
    const {useUIStore}=await import('/src/store/uiStore.ts'); const s=useUIStore.getState()
    s.setTheme(theme); s.setUiMode(mode,{explicit:true}); s.requestResultsTab?.(tab)
    useUIStore.setState({resultSource:'ac_pf',activeSlidePanel:'results'})
  },{mode,tab,theme})
  await p.waitForTimeout(5000)
  const el=p.getByTestId(tab==='dispatch'?'results-view-dispatch':'results-view-loadflow')
  await el.first().waitFor({timeout:30000}).catch(()=>{}); await p.waitForTimeout(2500)
  const add=p.getByRole('button',{name:/^Add AC power flow/}); if(await add.count()){ await add.first().click(); await p.waitForTimeout(3000) }
  const n=await el.count(); console.log(id,mode,n,p.url())
  if(n){ const heads=await el.locator('h3').allTextContents(); console.log(heads.slice(0,12).join('|'))
    if(tab==='loadflow' && !id.startsWith('4')){ await el.getByText('AC Power Flow status').first().scrollIntoViewIfNeeded().catch(e=>console.log('no status')) } }
  await p.waitForTimeout(3500)
  await p.screenshot({path:`${D}/shots/${id}-${mode}${theme==='dark'?'-dark':''}.png`})
}
await b.close()
