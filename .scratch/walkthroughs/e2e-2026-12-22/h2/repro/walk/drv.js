const {chromium}=require('playwright');const fs=require('fs');const S='/tmp/claude-0/s/285990941961/scratchpad';
exports.S=S;
exports.open=async()=>{const b=await chromium.launch();const st=S+'/state.json';
 const c=await b.newContext({viewport:{width:1440,height:900},acceptDownloads:true,...(fs.existsSync(st)?{storageState:st}:{})});
 const p=await c.newPage();const errs=[];p.on('pageerror',e=>errs.push('PAGEERR '+e.message.slice(0,200)));
 p.on('response',r=>{if(r.status()>=400)errs.push(r.status()+' '+r.request().method()+' '+r.url().replace('http://localhost:5173',''))});
 await p.goto('http://localhost:5173/',{waitUntil:'domcontentloaded'});await p.waitForTimeout(2500);
 if(/login/.test(p.url())){await p.fill('input[autocomplete=username],input[type=email],input[name=email]','admin@example.com');await p.fill('input[type=password]',fs.readFileSync(S+'/pw','utf8').trim());await p.keyboard.press('Enter');await p.waitForTimeout(3000);}
 await c.storageState({path:st});
 const shot=async n=>p.screenshot({path:`${S}/shots/${n}.png`});
 const text=async(sel='body')=>(await p.locator(sel).first().innerText()).replace(/\n+/g,'\n');
 return {b,c,p,errs,shot,text,done:async()=>{await c.storageState({path:st});await b.close()}}};
