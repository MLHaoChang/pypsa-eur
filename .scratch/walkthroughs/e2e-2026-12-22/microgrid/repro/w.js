const T=id=>page.getByTestId(id); const N=process.env.PROJ, ID=process.env.PID_; const st=Date.now()
const txt=async s=>(await page.locator(s).first().innerText()).replace(/\n\s*\n+/g,'\n')
await page.goto('http://127.0.0.1:5173/app?project='+ID,{waitUntil:'commit'}); await T('header-settings').waitFor({timeout:40000}); await page.getByText(N).first().waitFor(); await sleep(2500)
await click('Skip tour').catch(()=>{}); await T('ui-mode-guided').click(); await sleep(600); if(!await T('hub-rail').count()) await T('sidebar-hub-design').click().catch(()=>{})
await T('hub-rail-step-start').click(); await sleep(900); const op=T('section-item-open').first(); if(await op.count()&&await op.isVisible()){ await op.click(); await sleep(600)
 if(await T('site-anchor-lat').isVisible().catch(()=>false)){await T('site-anchor-lat').fill('-8.65'); await T('site-anchor-lng').fill('115.2'); await T('site-anchor-confirm').click(); await sleep(900); await T('field-drawer-close').click()}}
await T('hub-rail-section-readiness').click(); await sleep(1200); let t=await txt('[data-testid=hub-design-panel]'); console.log(t.slice(t.indexOf('Readiness and run',60)).slice(0,420)); await shot(N+'-ready')
await page.getByRole('button',{name:'Run study',exact:true}).first().click(); await sleep(1500); t=await txt('[data-testid=hub-design-panel]'); console.log((t.match(/Running study[^\n]*/)||[''])[0],Date.now()-st)
