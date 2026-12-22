const d=require('./drv.js');const http=require('http');(async()=>{const x=await d.open();x.p.setDefaultTimeout(8000);const g={};
http.createServer((q,r)=>{let b='';q.on('data',c=>b+=c);q.on('end',async()=>{const out=[];const log=(...a)=>out.push(a.map(v=>typeof v==='string'?v:JSON.stringify(v)).join(' '));
try{const f=new (Object.getPrototypeOf(async function(){}).constructor)('x','p','log','g',b);await f(x,x.p,log,g)}catch(e){log('ERR',e.message.slice(0,900))}
if(x.errs.length){log('HTTP/PAGE ERRORS:',x.errs.splice(0).join(' | '))}r.end(out.join('\n')+'\n')})}).listen(9333)})()
