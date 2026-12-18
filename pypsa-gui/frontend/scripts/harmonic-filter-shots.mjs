// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC review 08 PR3 screenshot harness: the harmonic impedance scan section with the filter design block, as a
 * component-level page (no app chrome, no backend): the real component with mocked state. Guided and Expert,
 * light and dark. States: `pass` (scan passes, no filter needed), `tdd` (IEEE 519 fails, chosen set),
 * `resonance` (a resonance flags, chosen set shifts it), `indicative`, `error`.
 * Writes harmonic-filter-<mode>-<theme>-<state>.png under outDir; commit only the `.small` copies
 * (scripts/coord/shots.sh). The temporary page and entry are removed in `finally` (UX-RULES-1107).
 *
 * Usage: node scripts/harmonic-filter-shots.mjs [outDir]      env: PORT (5199)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(here, '..')
const OUT = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'dc-template-review-2026-11-24', 'shots', '08'))
const PORT = process.env.PORT || '5199'
const HTML = path.join(root, 'src', 'harmonic-filter-shots.tmp.html')
const TSX = path.join(root, 'src', 'harmonic-filter-shots.tmp.tsx')

const entry = `
import { createRoot } from 'react-dom/client'
import './index.css'
import { useUIStore } from './store/uiStore'
import CampusHarmonicScanSection from './pages/CampusHarmonicScanSection'
const q = new URLSearchParams(location.search)
const mode = q.get('mode') === 'guided' ? 'guided' : 'expert'
useUIStore.setState({ uiMode: mode })
document.documentElement.dataset.theme = q.get('theme') === 'dark' ? 'dark' : 'light'
const bump = (h, c, w, a) => a * Math.exp(-((h - c) ** 2) / (2 * w * w))
const env = (peak) => Array.from({ length: 50 }, (_, i) => { const h = i + 1
  return { h, z_max_ohm: 2 + 0.5 * h + (peak ? bump(h, peak.c, peak.w, peak.a) : 0), x_min_ohm: 1, x_max_ohm: 2 } })
const res = (over) => ({ kind: 'parallel', case: 'max', cap_state: 'MV_CAP=1/2', h_r: 4.8, f_hz: 240, z_peak_ohm: 38, prominence: 3,
  nearest_order: 5, order_set: '6k±1', margin_h: 0.2, limit_h: 0.5, verdict: 'flag', assumed: false, note: null, ...over })
const scan = (resonance, peak) => ({ limit_h: 0.5, limit_source: 'code', clause: 'Grid code §4.2', notes: [], basis: ['the grid is an equivalent source'],
  label: 'screening', resonance, envelope: env(peak) })
const row = (o) => ({ candidate: 1, kind: 'single-tuned + single-tuned', bus: 'MV bus', vn_kv: 33, q_mvar: 6, branches: 2, tdd_before_pct: 8.2,
  tdd_pct: 3.1, tdd_limit_pct: 5, worst_order: 5, resonance_verdict: 'clear', duty_verdict: 'pass', verdict: 'chosen', assumed: true, spectrum: 'demo spectrum', ...o })
const rows = [row({}), row({ candidate: 2, q_mvar: 9, branches: 2, tdd_pct: 2.4, verdict: 'pass' }),
  row({ candidate: 3, kind: 'c-type + single-tuned', q_mvar: 4.5, tdd_pct: 5.6, verdict: 'fail', duty_verdict: 'fail' }),
  row({ candidate: 4, kind: 'single-tuned', q_mvar: 3, branches: 1, tdd_pct: 6.4, resonance_verdict: 'flag', verdict: 'fail' })]
const branches = [
  { candidate: 1, branch: 1, kind: 'single-tuned', target_order: 5, h_n: 4.7, quality: 40, q_mvar: 3, c_uf: 28.4, l_mh: 15.2, v_rms_ratio: 0.93, v_peak_ratio: 0.88, i_rms_ratio: 0.71, kvar_ratio: 0.9, duty_verdict: 'pass' },
  { candidate: 1, branch: 2, kind: 'single-tuned', target_order: 7, h_n: 6.7, quality: 40, q_mvar: 3, c_uf: 28.4, l_mh: 7.4, v_rms_ratio: 0.9, v_peak_ratio: 0.85, i_rms_ratio: 0.52, kvar_ratio: 0.88, duty_verdict: 'pass' }]
const rescan = [
  { candidate: 1, case: 'max', kind: 'parallel', h_r: 3.9, f_hz: 195, z_peak_ohm: 14.2, nearest_order: 5, margin_h: 1.1, limit_h: 0.5, verdict: 'clear' },
  { candidate: 1, case: 'max', kind: 'series', h_r: 4.7, f_hz: 235, z_peak_ohm: 0.4, nearest_order: 5, margin_h: 0.3, limit_h: 0.5, verdict: 'filter notch' }]
const base = { rows, branches, scan: rescan, envelope: env(null).map(p => ({ ...p, z_max_ohm: p.z_max_ohm * 0.6 })), freshness: 'fresh', record_sha256: 'abcdef0123456789abcdef' }
const S = {
  pass: { scan: scan([], null), filter: { state: 'no filter needed', rows: [{ verdict: 'no filter needed', note: 'IEEE 519 passes and no resonance flags', assumed: true }], branches: [], scan: [], envelope: [], freshness: 'fresh' } },
  tdd: { scan: scan([res({ verdict: 'clear', h_r: 8.6, nearest_order: 7, margin_h: 1.6 })], { c: 8.6, w: 0.5, a: 6 }), filter: { state: 'chosen', ...base } },
  resonance: { scan: scan([res({}), res({ case: 'min', cap_state: 'none', h_r: 11.3, nearest_order: 11, margin_h: 0.3, f_hz: 565 })], { c: 4.8, w: 0.4, a: 30 }),
    filter: { state: 'chosen', ...base, freshness: 'stale', changed: ['inputs'] } },
  indicative: { scan: scan([res({})], { c: 4.8, w: 0.4, a: 30 }), filter: { state: 'indicative', rows: [row({ verdict: 'unknown', tdd_pct: null, tdd_verdict: 'unknown' })], branches: [], scan: [], envelope: [], freshness: 'fresh' } },
  error: { scan: scan([res({})], { c: 4.8, w: 0.4, a: 30 }), filter: { state: 'error', error: 'ValueError: boom', rows: [], branches: [], scan: [], envelope: [] } },
}
const s = S[q.get('s') ?? 'tdd']
createRoot(document.getElementById('root')).render(
  <div data-testid="harness" style={{ padding: 16, background: 'var(--color-bg)', color: 'var(--color-text)', width: 1100 }}>
    <CampusHarmonicScanSection scan={s.scan} filter={s.filter} />
  </div>)
`
const page = `<!doctype html><html><head><meta charset="utf-8" /><link rel="stylesheet" href="/brand.css" /></head>
<body><div id="root"></div><script type="module" src="/src/harmonic-filter-shots.tmp.tsx"></script></body></html>`

let vite
const problems = []
try {
  await fs.writeFile(TSX, entry); await fs.writeFile(HTML, page)
  vite = spawn('npx', ['vite', '--port', PORT, '--strictPort', '--host', '127.0.0.1'], { cwd: root, stdio: 'ignore' })
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/src/harmonic-filter-shots.tmp.html`)).ok) break } catch {} await new Promise(r => setTimeout(r, 500)) }
  await fs.mkdir(OUT, { recursive: true })
  const browser = await chromium.launch()
  for (const mode of ['guided', 'expert']) for (const theme of ['light', 'dark']) for (const st of ['pass', 'tdd', 'resonance', 'indicative', 'error']) {
    const ctx = await browser.newContext({ viewport: { width: 1180, height: 900 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    const p = await ctx.newPage()
    p.on('pageerror', e => problems.push(`${mode}/${theme}/${st}: ${e.message}`))
    await p.goto(`http://127.0.0.1:${PORT}/src/harmonic-filter-shots.tmp.html?mode=${mode}&theme=${theme}&s=${st}`)
    await p.getByTestId('harness').waitFor(); await p.waitForTimeout(700)
    await p.getByTestId('harness').screenshot({ path: path.join(OUT, `harmonic-filter-${mode}-${theme}-${st}.png`) })
    await ctx.close()
  }
  await browser.close()
} finally {
  vite?.kill()
  await fs.rm(TSX, { force: true }); await fs.rm(HTML, { force: true })
}
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
console.log(`shots in ${OUT}`)
