import http from 'node:http'; import {createRequire} from 'node:module'; import fs from 'node:fs'; import {execFileSync} from 'node:child_process'
const R='/home/user/pypsa-eur'; const S='/tmp/claude-0/s/557824004393/scratchpad'
const {chromium}=createRequire(R+'/pypsa-gui/frontend/package.json')('playwright')
const {devCredentials}=await import(R+'/pypsa-gui/frontend/scripts/dev-credentials.mjs')
const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1440,height:900},reducedMotion:'reduce',acceptDownloads:true})
const page=await ctx.newPage(); page.setDefaultTimeout(10000)
const log=[]; page.on('pageerror',e=>log.push('PAGEERR '+e.message)); page.on('response',r=>{if(r.status()>=400)log.push(r.status()+' '+r.request().method()+' '+r.url().replace(/^.*5173/,''))})
const {email,password}=devCredentials()
await page.goto('http://127.0.0.1:5173'); await page.locator('#email').fill(email); await page.locator('#password').fill(password)
await page.getByRole('button',{name:'Sign in',exact:true}).click(); await page.waitForURL(/\/projects/)
const h={
 shot:async n=>{const f=`${S}/shots/${n}.png`;await page.screenshot({path:f});execFileSync(R+'/scripts/coord/shots.sh',[f]);return f.replace('.png','.small.png')},
 text:async(sel='main',max=4000)=>{const l=page.locator(sel).first();return (await l.innerText()).replace(/\n+/g,' | ').slice(0,max)},
 api:async(m,u,d)=>{const tk=decodeURIComponent((await ctx.cookies()).find(c=>c.name==='pypsa_gui_csrf')?.value||'');const r=await ctx.request.fetch('http://127.0.0.1:5173'+u,{method:m,data:d,timeout:600000,headers:{'X-CSRF-Token':tk}});const t=await r.text();let j;try{j=JSON.parse(t)}catch{j=t.slice(0,2000)}return {s:r.status(),j}},
 mode:async m=>{await page.getByRole('group',{name:'Interface mode'}).getByRole('button',{name:m}).click();await page.waitForTimeout(800)},
 open:async(p,m='expert')=>{await page.evaluate(([p,m])=>{localStorage.setItem('network-diagram:current-project',p);localStorage.setItem('network-diagram:assistant-dock','closed');localStorage.setItem('network-diagram:ui-mode',m);localStorage.setItem('network-diagram:ui-mode-explicit','1')},[p,m]);await page.goto('http://127.0.0.1:5173/app');await page.waitForTimeout(3500);const s=page.getByRole('button',{name:'Skip tour'});if(await s.isVisible().catch(()=>false))await s.click()},
 dl:async(click,name)=>{const [d]=await Promise.all([page.waitForEvent('download',{timeout:300000}),click()]);const f=`${S}/dl/${name||d.suggestedFilename()}`;await d.saveAs(f);return f+' ('+d.suggestedFilename()+')'},
}
const AF=Object.getPrototypeOf(async function(){}).constructor
http.createServer((q,r)=>{let s='';q.on('data',c=>s+=c);q.on('end',async()=>{log.length=0;let o;try{o=await new AF('page','ctx','h','log','fs',s)(page,ctx,h,log,fs)}catch(e){o='ERR '+e.message.slice(0,1200)}
 r.end((typeof o==='string'?o:JSON.stringify(o,null,1)??'')+(log.length?'\n--log '+[...new Set(log)].slice(0,12).join(' ; '):'')+'\n')})}).listen(+(process.env.P||9777),()=>console.log('up'))
