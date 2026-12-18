// Usage: node shoot.mjs <guided|expert> <light|dark> ; full-size PNG goes to $OUT (default cwd)
import { chromium } from '/opt/node22/lib/node_modules/playwright/index.mjs'
const MODE = process.argv[2] || 'guided', THEME = process.argv[3] || 'light'
const OUT = process.env.OUT || '.'
const SNAPS = Array.from({ length: 4 }, (_, i) => new Date(Date.UTC(2026, 0, 1, i)).toISOString().slice(0, 19))
const b = await chromium.launch({ executablePath: '/opt/pw-browsers/chromium' })
const p = await (await b.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 2, colorScheme: THEME })).newPage()
const proj = { id: 'p1', name: 'Demo', created_at: '2026-01-01T00:00:00', has_solver_config: true, bus_count: 0, snapshot_count: 4, objective: 1 }
const tgt = { section: 'readiness', panel: null, component: null, entity: null, field: null }
const item = (code, severity, message) => ({ code, severity, message, title: null, source: 'study_chain', target: tgt,
  blocking: false, acknowledged: false, card: null, in_scope: true })
const labels = ['Inputs and assumptions', 'Load and load-side BESS']
const readinessItems = [
  item('study_chain_unreadable', 'warning', 'Study chain: part of the stored study cannot be read. Run the affected steps again.'),
  item('study_chain_inputs', 'info', `Study step 1, ${labels[0]}: done.`),
  item('study_chain_load', 'warning', `Study step 2, ${labels[1]}: out of date: an input it used has changed. Its results are kept. Run it again.`),
]
const ids = ['project','carriers','connection','loads','assets','profiles','commercial','scenarios','readiness','results']
const names = ['Project','Carriers & processes','Connection & grid','Loads','Assets','Time series','Commercial','Scenarios','Readiness','Results']
const flow = {
  sections: ids.map((s, i) => ({ section: s, label: names[i], state: ['readiness','results'].includes(s) ? null : 'complete',
    required: true, items: s === 'readiness' ? readinessItems : [], summary: null })),
  run_ready: true, run_blocker: null, run_request: { optimisation: true, study: false },
  verdicts: { optimisation: { ready: true, blocker: null }, study: null }, notes: [],
  scope: { version: 1, groups: [], options: {}, source: 'preset', preset_id: 'x' }, deferred: false, deferred_reason: null,
}
const R = {
  '/api/health': { auth_enabled: false }, '/api/projects/': [proj],
  '/api/network/snapshots': { snapshots: SNAPS, count: 4 },
  '/api/network/meta': { name: 'Demo', bus_count: 0, snapshot_count: 4 },
  '/api/projects/Demo/flow': flow,
  '/api/simulation/preflight': { errors: 0, warnings: 2, issues: [] },
}
p.on('pageerror', e => console.log('PAGEERR', e.message.slice(0, 300)))
p.on('console', m => { if (m.type()==='error' && !m.text().includes('404')) console.log('CONSOLE', m.text().slice(0,600)) })
await p.route(u => new URL(u).pathname.startsWith('/api/'), r => {
  const path = new URL(r.request().url()).pathname
  if (process.env.LOG) console.log(path)
  if (R[path]) return r.fulfill({ json: R[path] })
  if (r.request().method() !== 'GET') return r.fulfill({ json: {} })
  if (path.startsWith('/api/network/')) return r.fulfill({ json: [] })
  r.fulfill({ status: 404, json: { detail: 'mock' } })
})
await p.goto('http://127.0.0.1:5173/projects'); await p.waitForTimeout(1500)
await p.goto('http://127.0.0.1:5173/app?project=p1'); await p.waitForTimeout(2500)
await p.evaluate(async ([mode, issues]) => {
  const { useUIStore } = await import('/src/store/uiStore.ts')
  const s = useUIStore.getState()
  s.setUiMode?.(mode, { explicit: true })
  useUIStore.setState({ currentProject: 'Demo', canvasView: 'blank', ...(mode === 'expert' ? { activeSlidePanel: 'issues' } : { activeSection: 'readiness' }) })
}, [MODE])
await p.waitForTimeout(2500)
await p.addStyleTag({ content: '[role=status]{display:none!important}' })
console.log(p.url(), (await p.evaluate(() => document.body.innerText)).slice(0,300), (await p.evaluate(() => document.body.innerHTML)).length)
await p.addStyleTag({ content: '[role=status],[role=alert]{display:none!important}' })
const list = p.locator('ul:has([data-testid=section-item])').first()
const note = p.getByText(/^Study step 1,/).first()
const a = await list.boundingBox(), n = await note.boundingBox()
const x = Math.min(a.x, n.x) - 4, y = a.y - 4
await p.screenshot({ path: `${OUT}/${MODE}-${THEME}.png`, clip: { x, y, width: Math.max(a.x + a.width, n.x + n.width) - x + 4, height: n.y + n.height - y + 4 } }); await b.close()
