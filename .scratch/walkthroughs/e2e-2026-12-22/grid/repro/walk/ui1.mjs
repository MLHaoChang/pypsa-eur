import {createRequire} from 'node:module'; import fs from 'node:fs'; import os from 'node:os'
const {chromium}=createRequire('/home/user/pypsa-eur/pypsa-gui/frontend/x.js')('playwright')
export const OUT='/tmp/claude-0/s/013575320718/scratchpad/w/shots'; fs.mkdirSync(OUT,{recursive:true})
export async function start(){const b=await chromium.launch(); const c=await b.newContext({viewport:{width:1440,height:900},acceptDownloads:true}); const p=await c.newPage(); const errs=[]
 p.on('console',m=>{if(m.type()==='error')errs.push(m.text().slice(0,200))}); p.on('response',r=>{if(r.status()>=400)errs.push(r.status()+' '+r.url().slice(21))})
 await p.goto('http://127.0.0.1:5173'); await p.locator('#email').fill('admin@example.com'); await p.locator('#password').fill(fs.readFileSync(os.homedir()+'/.local/share/PyPSA Studio/dev-admin-password','utf8').trim()); await p.getByRole('button',{name:'Sign in',exact:true}).click(); await p.waitForURL(/projects/); await p.waitForTimeout(2500); return {b,c,p,errs}}
export const shot=(p,n)=>p.screenshot({path:`${OUT}/${n}.png`})
