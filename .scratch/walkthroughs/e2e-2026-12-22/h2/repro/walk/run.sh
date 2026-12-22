#!/bin/bash
cat <<'E' | T=600 /tmp/claude-0/s/285990941961/scratchpad/do.sh
await p.locator('[data-testid=hub-rail-section-readiness]').click();await p.waitForTimeout(1500);
const t0=Date.now();await p.getByRole('button',{name:/^Run( study)?( again)?$/}).first().click();const toasts=new Set();
let seen=false;for(let i=0;i<560;i++){await p.waitForTimeout(1000);for(const s of await p.evaluate(()=>[...document.querySelectorAll('[role=status],[role=alert]')].map(e=>e.innerText).filter(s=>s&&s.length<260)))toasts.add(s.replace(/\n/g,' '));
const st=await p.evaluate(()=>/Run study|Run again/.test(document.body.innerText)&&!/Running|Solving|Cancel run|Stop/.test(document.querySelector('header')?.innerText||''));if(i>4&&st){break}}
log('secs',(Date.now()-t0)/1000);log([...toasts].join('\n').slice(0,2500));
E
