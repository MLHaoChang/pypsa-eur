#!/bin/bash
# create from UI, set site, run study
S=/tmp/claude-0/s/285990941961/scratchpad
$S/do.sh <<<"await p.goto('http://localhost:5173/projects');await p.waitForTimeout(1800)"
$S/new.sh "$1" | tail -2
$S/do.sh <<'E'
await p.waitForTimeout(2500);await p.getByRole('button',{name:'Guided',exact:true}).first().click();await p.waitForTimeout(800);
const sk=p.getByRole('button',{name:'Skip tour'});if(await sk.count())await sk.click();
await p.getByRole('button',{name:/^Open here/}).first().click();await p.waitForTimeout(1200);
await p.locator('input[type=number]:visible').nth(0).fill('51.95');await p.locator('input[type=number]:visible').nth(1).fill('4.14');
await p.getByRole('button',{name:'Confirm coordinates'}).click();await p.waitForTimeout(1200);await p.locator('[data-testid=field-drawer] button').nth(1).click().catch(()=>{});await p.waitForTimeout(500);log(p.url(),await p.locator('[data-testid=hub-rail]').count());
E
$S/run.sh
