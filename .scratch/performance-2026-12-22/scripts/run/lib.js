const { spawn } = require('child_process'); const fs = require('fs')
const { chromium } = require('playwright')
const S = '/tmp/perf', PY = '/home/user/pypsa-eur/.pixi/envs/test/bin/python'
async function start(port, dist, mode = '') {
  const storage = S + '/run/store'
  const p = spawn(PY, [S + '/run/serve.py', storage, String(port), dist, mode], { stdio: ['ignore', fs.openSync(S + `/out/server-${port}.log`, 'w'), fs.openSync(S + `/out/server-${port}.err`, 'w')] })
  const base = `http://127.0.0.1:${port}`
  for (let i = 0; i < 1200; i++) {
    if (p.exitCode !== null) throw new Error('server exited')
    try { if ((await fetch(base + '/api/health')).ok) return { p, base, cred: JSON.parse(fs.readFileSync(storage + '/credentials.json')) } } catch {}
    await new Promise(r => setTimeout(r, 100))
  }
  throw new Error('startup timeout')
}
async function stop(p) { if (p.exitCode !== null) return; const x = new Promise(r => p.once('exit', r)); p.kill('SIGTERM'); const t = setTimeout(() => p.kill('SIGKILL'), 12000); await x; clearTimeout(t) }
async function signIn(browser, base, cred) {
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } }); const page = await context.newPage()
  await page.goto(base); await page.locator('#email').fill(cred.email); await page.locator('#password').fill(cred.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await page.waitForURL(/\/projects/)
  return { context, page }
}
async function api(context, base, method, url, data) {
  const csrf = (await context.cookies()).find(c => c.name === 'pypsa_gui_csrf')?.value
  return context.request.fetch(base + url, { method, timeout: 300000, headers: { 'X-CSRF-Token': csrf }, ...(data === undefined ? {} : { data }) })
}
module.exports = { chromium, start, stop, signIn, api, S }
