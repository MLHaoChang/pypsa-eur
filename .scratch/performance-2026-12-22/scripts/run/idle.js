// usage: node idle.js PORT DIST(unminified) -- request counts and React commit/render counts
const L = require('./lib'); const fs = require('fs'); const P = 'prof' + Date.now() % 100000
const HOOK = () => {
  const st = window.__rc = { commits: 0, renders: {} }
  const comp = f => f.tag === 0 || f.tag === 1 || f.tag === 11 || f.tag === 15
  const name = f => { const t = f.type; const n = t && (t.displayName || t.name || (t.render && t.render.name) || (t.type && t.type.name)); return n || 'anon' }
  const hit = f => { if (comp(f)) st.renders[name(f)] = (st.renders[name(f)] || 0) + 1 }
  const mount = f => { hit(f); for (let c = f.child; c; c = c.sibling) mount(c) }
  const update = (n, p) => { if (n.flags & 1) hit(n); if (n.child === p.child) return; for (let c = n.child; c; c = c.sibling) c.alternate ? update(c, c.alternate) : mount(c) }
  window.__REACT_DEVTOOLS_GLOBAL_HOOK__ = { supportsFiber: true, renderers: new Map(), inject(r) { this.renderers.set(1, r); return 1 }, checkDCE() {}, onScheduleFiberRoot() {}, onCommitFiberUnmount() {}, onPostCommitFiberRoot() {},
    onCommitFiberRoot(_, root) { st.commits++; const n = root.current; n.alternate ? update(n, n.alternate) : mount(n) } }
}
;(async () => {
  const [port, dist] = process.argv.slice(2)
  const srv = await L.start(port, dist); const browser = await L.chromium.launch()
  try {
    const { context, page: first } = await L.signIn(browser, srv.base, srv.cred); await first.close()
    const api = (m, u, d) => L.api(context, srv.base, m, u, d)
    let r = await api('POST', `/api/projects/from_template/eh_datacenter?name=${P}`, { dc_load: {} }); console.log('template', r.status())
    r = await api('PUT', `/api/projects/${P}/site-anchor`, { anchor: { lat: 52.52, lng: 13.4, source: 'manual', confirmed: true }, expected_revision: 0 }); console.log('anchor', r.status())
    let s = Date.now(); r = await api('POST', '/api/simulation/run'); console.log('run', r.status(), (await r.text()).slice(0, 200))
    for (;;) { await new Promise(x => setTimeout(x, 3000)); const q = await api('GET', '/api/simulation/status').catch(() => null); if (!q) continue; const j = await q.json(); if (!j.running && j.status !== 'running') { console.log('solve status', JSON.stringify(j).slice(0, 300), (Date.now() - s) / 1000 + 's'); break } if (Date.now() - s > 240000) { console.log('solve timeout'); break } }
    await context.addInitScript(HOOK)
    await context.addInitScript(p => { localStorage.setItem('network-diagram:current-project', p); localStorage.setItem('network-diagram:ui-mode', 'expert'); localStorage.setItem('network-diagram:ui-mode-explicit', '1') }, P)
    const page = await context.newPage(); let reqs = []
    page.on('request', q => { const u = new URL(q.url()); if (u.hostname === '127.0.0.1') reqs.push(q.method() + ' ' + u.pathname.replace(P, '{p}')) })
    const reset = async () => { reqs = []; await page.evaluate(() => { window.__rc.commits = 0; window.__rc.renders = {} }) }
    const dump = async (label, full = true) => {
      const rc = await page.evaluate(() => window.__rc); const top = Object.entries(rc.renders).sort((a, b) => b[1] - a[1])
      const by = {}; for (const q of reqs) by[q] = (by[q] || 0) + 1
      console.log(`## ${label}: requests=${reqs.length} commits=${rc.commits} renders=${top.reduce((a, b) => a + b[1], 0)}`)
      console.log('   top', top.slice(0, 10).map(x => x.join(':')).join(', '))
      if (full) console.log('   req', Object.entries(by).sort((a, b) => b[1] - a[1]).map(x => x[1] + 'x ' + x[0]).join(' ; '))
    }
    const idle = async label => { await page.waitForTimeout(20000); await reset(); await page.waitForTimeout(60000); await dump(label + ' idle 60s') }
    const hidden = async (on) => page.evaluate(h => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => h ? 'hidden' : 'visible' }); Object.defineProperty(document, 'hidden', { configurable: true, get: () => h }); document.dispatchEvent(new Event('visibilitychange')) }, on)
    await page.goto(srv.base + '/app'); await page.getByRole('group', { name: 'Interface mode' }).waitFor({ timeout: 90000 })
    await page.getByRole('button', { name: 'Skip tour' }).click({ timeout: 4000 }).catch(() => {})
    await page.waitForTimeout(3000); await dump('app initial mount')
    await idle('open project')
    await hidden(true); await reset(); await page.waitForTimeout(60000); await dump('open project HIDDEN 60s'); await hidden(false)
    await reset()
    await page.screenshot({ path: L.S + '/out/app.png' }); await page.getByRole('button', { name: /^\s*(\d+\s*)?Results/ }).first().click({ timeout: 10000 })
    await page.waitForTimeout(5000); await dump('open results')
    await page.screenshot({ path: L.S + '/out/results.png' })
    const names = ['Overview', 'Capacity expansion', 'Dispatch', 'Load Flow', 'Prices', 'Asset economics', 'Emissions', 'Energy flow', 'Load shape', 'Adequacy', 'Summary']
    const groups = await page.locator('button').allInnerTexts(); console.log('buttons', JSON.stringify(groups.map(x => x.trim()).filter(Boolean)).slice(0, 2500))
    for (const n of names) {
      await reset(); const t = Date.now()
      const b = page.getByRole('button', { name: n, exact: true }).or(page.getByRole('tab', { name: n, exact: true })).last()
      try { await b.click({ timeout: 2500 }) } catch { console.log('## no tab button', n); continue }
      await page.waitForTimeout(3500); await dump('tab ' + n, false)
    }
    await page.getByRole('button', { name: 'Dispatch', exact: true }).last().click({ timeout: 3000 }).catch(() => {})
    await idle('results (Dispatch)')
  } finally { await browser.close(); await L.stop(srv.p) }
})()
