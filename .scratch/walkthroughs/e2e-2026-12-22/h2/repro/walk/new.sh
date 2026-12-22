#!/bin/bash
# new.sh "<card title>"
cat <<E | /tmp/claude-0/s/285990941961/scratchpad/do.sh
if(!/projects/.test(p.url())){await p.goto('http://localhost:5173/projects');await p.waitForTimeout(1500)}
if(!(await p.locator('[role=dialog]').count())) await p.getByRole('button',{name:/From template/}).first().click();
await p.waitForTimeout(600);const dlg=p.locator('[role=dialog]').last();
await dlg.getByText('$1',{exact:true}).click();await p.waitForTimeout(1500);
log((await dlg.count())?(await dlg.innerText()).slice(-1500):'no dialog',p.url());await x.shot('create');
E
