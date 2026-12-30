const {chromium}=require('playwright'),http=require('http'),fs=require('fs');
(async()=>{const sv=http.createServer((q,r)=>{const f='mouse'+q.url.split('?')[0];if(fs.existsSync(f)&&fs.statSync(f).isFile()){r.writeHead(200,{'content-type':f.endsWith('.js')?'text/javascript':'text/html'});r.end(fs.readFileSync(f))}else{r.writeHead(404);r.end()}}).listen(0,'127.0.0.1');await new Promise(r=>sv.on('listening',r));
const base='http://127.0.0.1:'+sv.address().port+'/',b=await chromium.launch();
await Promise.all([['SiteMap',3400,1320],['SitePlan',3400,1320],['SiteThree',3400,1320],['Expert3D',980,1600]].map(async([n,h,w])=>{const p=await b.newPage({viewport:{width:w,height:h}}),er=[];p.on('pageerror',e=>er.push(e.message.slice(0,200)));await p.goto(base+n+'.dc.html',{waitUntil:'domcontentloaded'});await p.waitForTimeout(3500);
 const svg=p.locator('svg[aria-label^="Map of"],svg[aria-label="Site plan"],svg[aria-label="Site in 3D"]').first();if(!await svg.count()){console.log(n,'NO SVG',er);await p.screenshot({path:'mouse/'+n+'.png'});return}
 const info=()=>svg.evaluate(s=>[...s.querySelectorAll('g[style*="move"],circle[style*="move"]')].map(g=>{const r=g.getBoundingClientRect();return [g.tagName,Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)]}));
 const out=[];const ctr=(t,i)=>svg.evaluate((s,[t,i])=>{const L=[...s.querySelectorAll(t+'[style*="move"]')],e=i==='sel'?L.find(g=>[...g.children].some(c=>c.getAttribute('stroke')==='#d0021b')):L[i];if(!e)return null;const c=t==='g'?(e.querySelector('path[pointer-events]')||e.querySelector('rect')||e.children[0]):e,r=c.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2,L.length]},[t,i]);
 const N=await svg.evaluate(s=>s.querySelectorAll('g[style*="move"]').length);const X=p.locator('button[aria-label^="Close"]');let ok=0;
 for(let i=0;i<N;i++){while(await X.count()&&await X.first().isVisible()){await X.first().click();await p.waitForTimeout(50)}
  const q=await ctr('g',i);if(!q)continue;
  const top=await svg.evaluate((s,[x,y,i])=>{const L=[...s.querySelectorAll('g[style*="move"]')],e=document.elementFromPoint(x,y);return e?L.findIndex(g=>g.contains(e)):-1},[q[0],q[1],i]);
  await p.mouse.click(q[0],q[1]);await p.waitForTimeout(100);const n=await X.count();if(n)ok++;else out.push('no card '+i+' top '+top)}
 console.log('CLICK',n,ok+'/'+N,out.join(' | '),er.length?er:'no errors')}));
await b.close();sv.close()})()