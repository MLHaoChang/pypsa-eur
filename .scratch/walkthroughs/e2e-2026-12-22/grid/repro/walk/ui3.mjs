import {start,shot} from './ui1.mjs'
const {b,p,errs}=await start(); await p.getByRole('button',{name:'Open audit39'}).or(p.getByRole('link',{name:'Open audit39'})).first().click(); await p.waitForTimeout(5000); await shot(p,'b1'); console.log(p.url()); 
const t=async()=>console.log((await p.locator('main, body').first().innerText()).slice(0,6000)); await t()
await b.close(); console.log(errs)
