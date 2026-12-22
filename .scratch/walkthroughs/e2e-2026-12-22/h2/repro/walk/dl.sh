#!/bin/bash
cat <<E | T=200 /tmp/claude-0/s/285990941961/scratchpad/do.sh
const radios=p.locator('input[type=radio]:visible');const n=await radios.count();
for(let i=0;i<n;i++){const r=radios.nth(i);const lab=(await r.evaluate(e=>e.closest('label')?.innerText||'')).split('\n')[0];
if(!/bundle|NetCDF|Excel|workbook|CSV|MATPOWER/i.test(lab))continue;await r.check();
try{const [d]=await Promise.all([p.waitForEvent('download',{timeout:25000}),p.getByRole('button',{name:'Download File'}).click()]);
const f=x.dlDir||'';const path='/tmp/claude-0/s/285990941961/scratchpad/dl/$1__'+i+'__'+d.suggestedFilename();await d.saveAs(path);log(lab,'->',d.suggestedFilename());}catch(e){log(lab,'FAILED',e.message.slice(0,100),(await p.evaluate(()=>[...document.querySelectorAll('[role=alert],[role=status]')].map(e=>e.innerText).join(' / '))).slice(0,400))}}
E
