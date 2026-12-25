import { createRequire } from 'node:module'; const { chromium } = createRequire(import.meta.url)('playwright')
import fs from 'node:fs'
const S='/tmp/claude-0/s/269909315304/scratchpad', B='http://127.0.0.1:5173'
const out=S+'/listed'; fs.mkdirSync(out,{recursive:true})
const pw=fs.readFileSync(S+'/appdata/dev-admin-password','utf8').trim()
const designs=JSON.parse(fs.readFileSync('src/pages/results/__fixtures__/integratedDesign.json','utf8'))
const b=await chromium.launch(), name='Data centre'
const ctx=await b.newContext({viewport:{width:1500,height:950},deviceScaleFactor:1,reducedMotion:'reduce'})
const p=await ctx.newPage(); const errs=[]; p.on('pageerror',e=>errs.push(e.message))
let r=await p.request.post(B+'/api/auth/login',{data:{email:'admin@example.com',password:pw}}); console.log('login',r.status())
const list=await (await p.request.get(B+'/api/projects')).json()
if(!JSON.stringify(list).includes(name)){ r=await p.request.post(B+'/api/projects/from_template/eh_datacenter?name='+encodeURIComponent(name),{data:{},headers:{'X-CSRF-Token':(await ctx.cookies()).find(c=>/csrf/i.test(c.name))?.value}}); console.log('create',r.status(),(await r.text()).slice(0,200)) }
await p.goto(B+'/'); await p.waitForTimeout(4000)
await p.screenshot({path:out+'/first.png'})
console.log(p.url(), (await p.locator('body').innerText()).slice(0,600)); console.log(errs)
fs.writeFileSync(S+'/state.json',JSON.stringify(await ctx.storageState())); await b.close()
