import http from 'http';import fs from 'fs';import path from 'path';import {createRequire} from 'module'
const {chromium}=createRequire('/opt/')('playwright')
const s=http.createServer((q,r)=>{const p='.'+decodeURI(q.url.split('?')[0]);fs.readFile(p,(e,d)=>{if(e){r.writeHead(404);return r.end()}r.writeHead(200,{'content-type':p.endsWith('js')?'text/javascript':'text/html'});r.end(d)})}).listen(8791)
const b=await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']})
const p=await b.newPage();p.on('pageerror',e=>console.log(e.message));await p.goto('http://localhost:8791/scene.html');await p.waitForFunction('window.ready');for(const k of (process.argv[2]||'dc,nh3,mg,cc,ipp,own,port').split(',')){const d=await p.evaluate(k=>window.glb(k),k);fs.writeFileSync(`glb/${k}.glb`,Buffer.from(d,'base64'))}
await b.close();s.close()
