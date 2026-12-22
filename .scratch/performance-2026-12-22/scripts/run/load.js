// usage: node load.js PORT DIST [gz] -- cold/warm load of /projects and /app, unthrottled and 20Mbit/40ms
const L = require('./lib'); const PROJECT = 'bench'
async function measure(context, base, path, ready, net) {
  const page = await context.newPage(); const cdp = await context.newCDPSession(page); await cdp.send('Network.enable')
  if (net) await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 40, downloadThroughput: 20e6 / 8, uploadThroughput: 5e6 / 8 })
  let bytes = 0, n = 0, cached = 0; const types = {}; const t = new Map()
  cdp.on('Network.requestWillBeSent', e => { n++; t.set(e.requestId, e.request.url) })
  cdp.on('Network.loadingFinished', e => { bytes += e.encodedDataLength; const u = (t.get(e.requestId) || '').replace(base, ''); const k = u.startsWith('/api') ? 'api' : u.split('.').pop(); types[k] = (types[k] || 0) + e.encodedDataLength })
  cdp.on('Network.requestServedFromCache', () => cached++)
  const s = Date.now(); await page.goto(base + path, { waitUntil: 'domcontentloaded', timeout: 90000 }); await ready(page)
  const usable = Date.now() - s
  const nav = await page.evaluate(() => { const e = performance.getEntriesByType('navigation')[0]; const f = performance.getEntriesByName('first-contentful-paint')[0]; return { dcl: e.domContentLoadedEventEnd, fcp: f && f.startTime } })
  await page.waitForTimeout(1500)
  const r = { usable, dcl: Math.round(nav.dcl), fcp: Math.round(nav.fcp || 0), reqs: n, KB: Math.round(bytes / 1024), cached, types: Object.fromEntries(Object.entries(types).map(([k, v]) => [k, Math.round(v / 1024)])) }
  await page.close(); return r
}
const med = a => a.slice().sort((x, y) => x - y)[1]
;(async () => {
  const [port, dist, mode] = process.argv.slice(2)
  const srv = await L.start(port, dist, mode); const browser = await L.chromium.launch()
  try {
    const a = await L.signIn(browser, srv.base, srv.cred)
    const r0 = await L.api(a.context, srv.base, 'POST', `/api/projects/from_template/eh_datacenter?name=${PROJECT}`, { dc_load: {} }); console.log('template', r0.status())
    const state = await a.context.storageState(); await a.context.close()
    const pages = {
      projects: ['/projects', p => p.getByRole('button', { name: 'New project' }).first().waitFor({ timeout: 90000 })],
      app: ['/app', p => p.getByRole('navigation', { name: 'Project flow sections' }).or(p.getByRole('group', { name: 'Interface mode' })).first().waitFor({ timeout: 90000 })],
    }
    for (const net of [false, true]) for (const [name, [path, ready]] of Object.entries(pages)) {
      const cold = [], warm = []
      for (let i = 0; i < 3; i++) {
        const c = await browser.newContext({ storageState: state, viewport: { width: 1600, height: 1000 } })
        await c.addInitScript(p => localStorage.setItem('network-diagram:current-project', p), PROJECT)
        cold.push(await measure(c, srv.base, path, ready, net)); warm.push(await measure(c, srv.base, path, ready, net)); await c.close()
      }
      for (const [k, runs] of [['cold', cold], ['warm', warm]]) {
        console.log(JSON.stringify({ mode: mode || 'as-is', net: net ? '20Mbit/40ms' : 'loopback', page: name, k, usable: med(runs.map(r => r.usable)), dcl: med(runs.map(r => r.dcl)), fcp: med(runs.map(r => r.fcp)), reqs: med(runs.map(r => r.reqs)), KB: med(runs.map(r => r.KB)), types: runs[1].types }))
      }
    }
    const h = await fetch(srv.base + '/spa.html'); const js = (await (await fetch(srv.base + '/favicon.ico')).text(), null)
    const asset = require('fs').readdirSync(dist + '/assets').find(f => /^spa-.*\.js$/.test(f))
    const r = await fetch(`${srv.base}/assets/${asset}`, { headers: { 'Accept-Encoding': 'gzip' } }); console.log('asset headers', JSON.stringify([...r.headers])); await r.arrayBuffer()
  } finally { await browser.close(); await L.stop(srv.p) }
})()
