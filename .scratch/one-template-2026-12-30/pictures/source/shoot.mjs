import http from 'http';import fs from 'fs';import path from 'path';import {createRequire} from 'module'
const {chromium}=createRequire('/opt/')('playwright')
const s=http.createServer((q,r)=>{const p='.'+decodeURI(q.url.split('?')[0]);fs.readFile(p,(e,d)=>{if(e){r.writeHead(404);return r.end()}r.writeHead(200,{'content-type':p.endsWith('js')?'text/javascript':'text/html'});r.end(d)})}).listen(8791)
const b=await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']})
const jobs=(process.argv[2]||'dc,dc+,h2,h2+,nh3,mg,mg+,cc,ipp,own').split(',')
await Promise.all([0,1,2].map(async w=>{const p=await b.newPage({viewport:{width:1280,height:800}});p.on('pageerror',e=>console.log('ERR',e.message));p.on('console',m=>m.type()=='error'&&console.log(m.text()));await p.goto('http://localhost:8791/scene.html');await p.waitForFunction('window.ready');for(let i=w;i<jobs.length;i+=3){const j=jobs[i];try{await p.evaluate(([k,t])=>window.draw(k,t),[j.replace('+',''),j.endsWith('+')]);await p.locator('canvas').screenshot({path:`p-${j.replace('+','-staged')}.png`})}catch(e){console.log(j,e.message.slice(0,300))}}}))
await b.close();s.close()
