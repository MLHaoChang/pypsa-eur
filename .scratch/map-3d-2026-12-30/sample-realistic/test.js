const {chromium}=require('playwright');(async()=>{const b=await chromium.launch({args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const open=async(w,h,s)=>{const p=await b.newPage({viewport:{width:w,height:h},deviceScaleFactor:s});p.on('pageerror',e=>console.log('ERR',e.message));await p.goto('file://'+__dirname+'/index.html');await p.waitForTimeout(3000);return p};
const at=(p,...a)=>p.evaluate(a=>demo.at(...a),a),un=(p,i)=>p.evaluate(i=>{const u=demo.U.find(u=>u.id==i);return [u.x,u.z,u.r,u.ht]},i),T=(p,q)=>p.textContent(q);
const drag=async(p,a,b)=>{await p.mouse.move(...a);await p.mouse.down();for(let k=1;k<=4;k++)await p.mouse.move(a[0]+(b[0]-a[0])*k/4,a[1]+(b[1]-a[1])*k/4);await p.mouse.up();await p.waitForTimeout(300)};
const J=[async()=>{const p=await open(1400,900,2);await p.screenshot({path:__dirname+'/real.png'});await p.click('#block');await p.waitForTimeout(1000);await p.screenshot({path:__dirname+'/blocks.png'})},
async()=>{const p=await open(1400,900,1);console.log('start',await T(p,'#site'),await T(p,'#cab'),'warn:',await T(p,'#warn'));
 let u=await un(p,'tank');await drag(p,await at(p,46,7,20),await at(p,46-8,7,20));console.log('tank',u,'->',await un(p,'tank'),await T(p,'#card h2'),'warn:',await T(p,'#warn'));
 u=await un(p,'bat2');await drag(p,await at(p,9,2,-6),await at(p,9,2,60));console.log('bat2 into water',u,'->',await un(p,'bat2'));
 await p.click('#undo');await p.click('#undo');console.log('undo',await un(p,'tank'),await un(p,'bat2'));
 await p.click('#edit');await p.waitForTimeout(300);const s0=await T(p,'#site');await drag(p,await at(p,65,.5,-39.5),await at(p,85,.5,-39.5));console.log('corner',s0,await T(p,'#site'),JSON.stringify(await p.evaluate(()=>demo.site())));
 await drag(p,await at(p,75,.5,-8),await at(p,95,.5,0));console.log('new corner',await T(p,'#site'),(await p.evaluate(()=>demo.site())).length);await p.screenshot({path:__dirname+'/edit.png'});
 await drag(p,await at(p,65,.5,23.6),await at(p,40,.5,10));console.log('shrink',await T(p,'#site'),'warn:',await T(p,'#warn'));await p.screenshot({path:__dirname+'/warn.png'})},
async()=>{const p=await open(1400,900,1);const c=await p.evaluate(()=>demo.cam.position.x);await drag(p,[250,800],[400,800]);console.log('view turned',c!=await p.evaluate(()=>demo.cam.position.x),'moved nothing',await p.isDisabled('#undo'));
 await p.click('text=New batteries');console.log('label',await T(p,'#card h2'));const u=await un(p,'bat2');await p.keyboard.press('ArrowRight');await p.click('#rot');console.log('key+rotate',u,await un(p,'bat2'),'warn:',await T(p,'#warn'));
 await p.click('text=Cranes and terminal');const t=await un(p,'terminal');await p.keyboard.press('ArrowRight');console.log('terminal fixed',''+t==''+await un(p,'terminal'));
 await p.click('#today');await p.waitForTimeout(500);await p.screenshot({path:__dirname+'/today.png'});console.log('today',await T(p,'#cab'),'warn:',await T(p,'#warn'))},
async()=>{const p=await open(390,780,1);console.log('phone wide',await p.evaluate(()=>document.documentElement.scrollWidth));await p.screenshot({path:__dirname+'/phone.png'})}];
await Promise.all(J.map(j=>j().catch(e=>console.log('FAIL',e.message.slice(0,300)))));await b.close()})()
