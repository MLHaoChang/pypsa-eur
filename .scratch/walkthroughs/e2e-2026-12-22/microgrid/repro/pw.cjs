// usage: node pw.cjs <snippet.js>   snippet gets {page, ctx, shot, text, click, sleep}
const { chromium } = require('playwright'); const fs=require('fs'); const cp=require('child_process')
;(async()=>{
 const b=await chromium.connectOverCDP('http://127.0.0.1:9333'); const ctx=b.contexts()[0]
 let page=ctx.pages().find(p=>p.url().includes('5173'))||ctx.pages()[0]||await ctx.newPage()
 await page.setViewportSize({width:1440,height:900}); page.setDefaultTimeout(4000)
 page.on('pageerror',e=>console.log('PAGEERROR',e.message.slice(0,200)))
 page.on('response',r=>{if(r.status()>=400&&r.url().includes('/api/'))console.log('HTTP',r.status(),r.request().method(),r.url().replace(/.*5173/,'').slice(0,140))})
 const shot=async(n,o={})=>{const f=`${__dirname}/shots/${n}.png`;await page.screenshot({path:f,...o});console.log(cp.execSync(`/home/user/pypsa-eur/scripts/coord/shots.sh ${f}`).toString().trim())}
 const text=async(sel='body',n=3000)=>{const t=(await page.locator(sel).first().innerText()).replace(/\n\s*\n+/g,'\n');console.log(t.slice(0,n))}
 const click=(name,role='button',i=0)=>page.getByRole(role,{name}).nth(i).click()
 const sleep=ms=>page.waitForTimeout(ms)
 try{ await eval(`(async()=>{${fs.readFileSync(process.argv[2],'utf8')}})()`) }catch(e){console.log('ERR',e.message.slice(0,600)); await shot('err')}
 process.exit(0)
})()
