#!/bin/bash
# sec.sh key  -> print section text
cat <<E | /tmp/claude-0/s/285990941961/scratchpad/do.sh
await p.locator('[data-testid=$1]').click();await p.waitForTimeout(${2:-1500});
const t=await p.evaluate(()=>{const c=document.querySelector('[data-testid=hub-rail-section-loads]');let e=c;while(e&&e.innerText.length<400)e=e.parentElement;return e.innerText.replace(/\n+/g,'\n')});log(t.slice(t.indexOf('Guide')+5));
E
