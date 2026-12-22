// all group tabs with sub-tabs as buttons/tabs
const pr=await page.evaluate(()=>localStorage.getItem('network-diagram:current-project')); const k=pr.includes('staged')?'s':'d'
const P=page.getByTestId('panel-container').first()
const plan={capacity:['Build','Operation','Curtailment','Costs & prices'],grid:['Load flow','Grid code & connection','Electrical design'],control:['Island & ride-through','Grid-forming'],reliability:['Adequacy','Stress & FMEA'],commercial:['Bill','Contracts & revenue','Investment case'],handoff:['Reports','Exports','Equipment schedule','Specialist packet']}
const out=[]
for(const g of GROUPS){ await page.getByTestId('results-group-'+g).click(); await page.waitForTimeout(500)
 for(const t of plan[g]){ log.length=0; try{ await P.getByText(t,{exact:true}).locator('visible=true').first().click(); await page.waitForTimeout(2200)
  const tx=await h.text('[data-testid=panel-container]',30000); const f=`tab-${k}-${g}-${t.replace(/\W+/g,'_')}`; fs.writeFileSync(`/tmp/claude-0/s/557824004393/scratchpad/logs/${f}.txt`,tx.replaceAll(' | ','\n')); await h.shot(f)
  out.push(f+' '+tx.length+' '+log.slice(0,5).join(';')) }catch(e){out.push(g+t+' ERR '+e.message.slice(0,150))} } }
log.length=0; return out
