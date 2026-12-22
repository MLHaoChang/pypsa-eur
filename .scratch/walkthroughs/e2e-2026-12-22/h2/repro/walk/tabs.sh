#!/bin/bash
# tabs.sh prefix group
cat <<E | T=170 /tmp/claude-0/s/285990941961/scratchpad/do.sh
const main=async()=>{const t=await x.text();const i=t.indexOf('Horizon filter');const k=t.indexOf('Hand-off');const j=t.lastIndexOf('Set up the assistant');return t.slice(i<0?k:i+14,j>0?j:undefined)};
await p.locator('[data-testid=results-group-$2]').click();await p.waitForTimeout(1300);
const sub=await p.evaluate(()=>[...document.querySelectorAll('[data-testid=results-subtabs] button')].map(b=>[b.dataset.testid,b.innerText.trim(),b.disabled,b.title]));
log('SUB',sub.map(s=>s[1]+(s[2]?' [off '+s[3]+']':'')));
if(!sub.length){await p.waitForTimeout(1500);const t=await x.text();log(t.slice(t.indexOf('Asset Detail'),t.lastIndexOf('Set up the assistant')));await x.shot('$1-$2')}
for(const s of sub){if(s[2])continue;await p.locator('[data-testid='+s[0]+']').click();await p.waitForTimeout(1500);log('######## $2 > '+s[1]+'\n'+await main());await x.shot('$1-'+s[0].replace('results-cardtab-',''))}
E
