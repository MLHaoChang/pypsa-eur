const W=process.env.W, FE=`/tmp/claude-0/s/311573811944/scratchpad/${W}/pypsa-gui/frontend`, OUT=`/tmp/claude-0/s/311573811944/scratchpad/shots_${W}`
const { api, startBackend, stopBackend, openBrowser, tmpdir, ensurePanel, goSection } = await import(FE+'/scripts/template-journeys-lib.mjs')
import fs from 'node:fs/promises'
await fs.mkdir(OUT,{recursive:true})
const P='Hybrid plant'
const { child, base, credentials_file } = await startBackend(await tmpdir('shot2-'))
const browser = await openBrowser()
try {
  const cred = JSON.parse(await fs.readFile(credentials_file,'utf8'))
  const context = await browser.newContext({ viewport:{width:1500,height:1000}, deviceScaleFactor:2 })
  const page = await context.newPage(); page.setDefaultTimeout(30000)
  const ctx={page,context,base}
  await page.goto(base); await page.locator('#email').fill(cred.email); await page.locator('#password').fill(cred.password)
  await page.getByRole('button',{name:'Sign in',exact:true}).click(); await page.waitForURL(/\/projects/)
  const go=async(m,u,d)=>{const r=await api(ctx,m,u,d); console.log(m,u,r.status(), r.ok()?'':(await r.text()).slice(0,600)); return r}
  await go('POST',`/api/projects/from_template/eh_ipp_hybrid?name=${encodeURIComponent(P)}`,{})
  await go('PUT',`/api/projects/${encodeURIComponent(P)}/site-anchor`,{anchor:{lat:52.52,lng:13.4,source:'manual',confirmed:true},expected_revision:0})
  await page.addInitScript(p=>localStorage.setItem('network-diagram:current-project',p),P)
  await page.goto(`${base}/app`); await page.getByRole('button',{name:'Skip tour'}).click({timeout:5000}).catch(()=>{}); await page.waitForTimeout(3000)
  const cfg=await (await api(ctx,'GET','/api/simulation/solver_config')).json(); const com=cfg.commercial
  for(const c of com.contracts){ c.settlement='physical'; c.reference_price=null; delete c.suspend_on_negative_price; c.share=0.3 }
  delete com.value_flows
  if(W==='cy2'){ com.contracts[1].start_year=2033 }
  await go('PUT','/api/simulation/solver_config',{commercial:com})
  await go('PUT','/api/network/storage_units/bess',{p_nom_max:0})
  await go('POST','/api/simulation/run')
  for(;;){const b=await (await api(ctx,'GET','/api/simulation/status')).json(); if(!['running','queued'].includes(b.status)){console.log('solve',b.status,b.message||b.error||'');break} await page.waitForTimeout(3000)}
  await go('POST','/api/results/investment_case',{})
  for(;;){const r=await api(ctx,'GET','/api/results/investment_case'); const b=await r.json(); if(b.status!=='running'){console.log('case',b.status,JSON.stringify(b.error||b.refusal||'').slice(0,500));break} await page.waitForTimeout(3000)}
  await page.reload(); await page.waitForTimeout(3000)
  const dark=async()=>{await page.evaluate(()=>{const e=document.documentElement; e.dataset.theme=e.dataset.theme==='dark'?'light':'dark'}); await page.waitForTimeout(800)}
  await ensurePanel(ctx)
  if(W==='cy2'){
    await goSection(ctx,'Commercial & parties'); await page.waitForTimeout(2500)
    await page.evaluate(()=>document.querySelectorAll('details').forEach(d=>{d.open=true})); await page.waitForTimeout(1000)
    const row=page.getByTestId('ce-row-1').filter({visible:true}).first(); console.log('row',await page.getByTestId('ce-row-1').count())
    await row.scrollIntoViewIfNeeded(); await row.locator('button').first().click(); await page.waitForTimeout(1000)
    await row.screenshot({path:OUT+'/contract-form-light.png'}); console.log((await row.innerText()).slice(0,900))
  }
  await goSection(ctx,'Results & reports'); await page.getByRole('button',{name:/^Investment case ›/}).first().click(); await page.waitForTimeout(4000)
  await page.getByRole('tab',{name:'Investment case',exact:true}).or(page.getByRole('button',{name:'Investment case',exact:true})).last().click(); await page.waitForTimeout(4000)
  await page.evaluate(()=>document.querySelectorAll('details').forEach(d=>{d.open=true})); await page.waitForTimeout(1000)
  await dark(); await page.screenshot({path:OUT+'/case-dark-full.png',fullPage:true})
  for(const [n,re] of [['notes',/is paid from/],['seller',/Market sales leave out/]]){ const t=page.getByText(re).filter({visible:true}); console.log(n,await t.count()); if(await t.count()){ const e=t.first(); await e.scrollIntoViewIfNeeded(); const l=e.locator('xpath=ancestor-or-self::*[self::ul or self::details or self::section][1]'); console.log((await l.innerText()).slice(0,2500)); await l.screenshot({path:`${OUT}/${n}-dark.png`}) } }
} finally { await browser.close(); await stopBackend(child) }
