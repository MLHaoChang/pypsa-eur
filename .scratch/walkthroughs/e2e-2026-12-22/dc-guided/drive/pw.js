// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// usage: node pw.js script.js  -> script exports async(page,h)
const {chromium}=require('playwright');const fs=require('fs'),S=__dirname;
(async()=>{const b=await chromium.connectOverCDP('http://127.0.0.1:9333');const c=b.contexts().find(x=>x.pages().some(p=>p.url().includes('5173')))||b.contexts()[0]||await b.newContext({viewport:{width:1440,height:900}});
let p=c.pages().find(p=>p.url().includes('5173'));if(!p){p=await c.newPage();}
await p.setViewportSize({width:1440,height:900});
p.setDefaultTimeout(6000);const errs=[];p.on('response',r=>{if(r.status()>=400)errs.push(r.status()+' '+r.request().method()+' '+r.url().replace(/.*5173/,''))});p.on('pageerror',e=>errs.push('PAGEERR '+e.message));
const h={S,errs,txt:async(sel='body',n=3000)=>(await p.locator(sel).first().innerText()).replace(/\n+/g,' | ').slice(0,n),shot:async n=>{await p.screenshot({path:S+'/shots/'+n+'.png'})},btns:async(sel='body')=>p.locator(sel).first().evaluate(e=>[...e.querySelectorAll('button,a,[role=tab],summary')].filter(x=>x.offsetParent).map(x=>(x.getAttribute('data-testid')||'')+':'+(x.innerText||x.getAttribute('aria-label')||'').replace(/\n/g,' ').slice(0,60)).join('\n')),sleep:ms=>p.waitForTimeout(ms)};
try{await require(require('path').resolve(process.argv[2]))(p,h,c)}catch(e){console.log('ERR',e.message.slice(0,700));await h.shot('err')}
if(errs.length)console.log('HTTPERR',[...new Set(errs)].join('\n'));process.exit(0)})()
