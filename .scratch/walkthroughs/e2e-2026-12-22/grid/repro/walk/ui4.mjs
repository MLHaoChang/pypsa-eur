import {start,shot} from './ui1.mjs'
const {b,p,errs}=await start(); await p.getByRole('button',{name:'Open audit39'}).or(p.getByRole('link',{name:'Open audit39'})).first().click(); await p.waitForTimeout(4000)
await p.getByLabel('PowerFactory bus CSV for hour 19 ',{exact:false}).first().setInputFiles('rb/bus.csv'); await p.getByLabel(/PowerFactory branch CSV for hour 19 /).setInputFiles('rb/branch.csv')
const row=p.getByRole('list',{name:'Read-back per hour'}).locator('li').filter({hasText:'h19'}); await row.getByRole('button',{name:'Upload'}).click(); await p.waitForTimeout(3000); console.log('RB',await row.innerText()); await row.scrollIntoViewIfNeeded(); await shot(p,'b2')
const cap=p.getByLabel('Capacity hour'); await cap.selectOption({label:'2'}).catch(e=>console.log('cap',e.message.slice(0,80))); await p.waitForTimeout(800)
console.log('CAP',await p.locator('tr',{hasText:'BUS_16'}).first().innerText()); await cap.scrollIntoViewIfNeeded(); await shot(p,'b3')
await p.getByRole('button',{name:'Assess a facility at BUS_16'}).click(); await p.waitForTimeout(500)
const h=p.getByLabel('Assessment hour'); if(await h.count()) console.log('ASSESS hours',await h.innerText()); const sec=p.getByText('Connection-point assessment').first().locator('xpath=ancestor::section[1]'); console.log((await sec.innerText().catch(()=>'' )).slice(0,2500)); await sec.scrollIntoViewIfNeeded().catch(()=>{}); await shot(p,'b4')
// stale: change k, save
const k=p.getByLabel('k (hours per criterion)'); await k.fill('3'); await p.getByRole('button',{name:'Save',exact:true}).first().click(); await p.waitForTimeout(2500); const body=await p.locator('body').innerText(); const i=body.indexOf('Run study'); console.log('AFTER K',body.slice(i-200,i+600)); await p.getByText('status:').first().scrollIntoViewIfNeeded().catch(()=>{}); await shot(p,'b5')
await k.fill('4'); await p.getByRole('button',{name:'Save',exact:true}).first().click(); await p.waitForTimeout(1500)
await b.close(); console.log(errs)
