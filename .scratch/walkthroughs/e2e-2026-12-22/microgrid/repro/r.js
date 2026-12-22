const T=id=>page.getByTestId(id); const N=process.env.PROJ
const txt=async s=>(await page.locator(s).first().innerText()).replace(/\n\s*\n+/g,'\n')
for(let i=0;i<50;i++){const r=await page.evaluate(async()=>{const r=await fetch('/api/results/eh_study');return r.status==200?(await r.json()).status:'none'}); if(r!=='running'){console.log('study',r);break} await sleep(1000)}
await T('hub-rail-step-results').click(); await sleep(3500); let t=await txt('[data-testid=hub-design-panel]'); let i=t.indexOf('VERDICT'); console.log('G:',t.slice(i,i+170)); 
for(const k of ['Yearly cost','Yearly energy cost','Sized design','Biggest risks','GRID PLAN','CONTROL\n','OPERATION']){i=t.indexOf(k); if(i>0) console.log('--',t.slice(i,i+(k=='Sized design'?700:230)).replace(/\n/g,' / '))}
await shot(N+'-g-results')
await T('ui-mode-expert').click(); await sleep(1000); await T('flow-section-results').getByText('Results',{exact:true}).first().click(); await sleep(3000); const P=T('panel-container').first(); t=await txt('[data-testid=panel-container]')
console.log('\nE:',t.slice(t.indexOf('Summary'),t.indexOf('Summary')+2300).replace(/\n/g,' / ')); await shot(N+'-e-results')
