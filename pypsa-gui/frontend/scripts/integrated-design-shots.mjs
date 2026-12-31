// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * Screenshot harness of the integrated design's answer, as a component-level page (no app chrome, no backend): the
 * real component on the backend's own answers (`src/pages/results/__fixtures__/integratedDesign.json`). Expert
 * adds only the sources of the tables, so each state is taken once in Guided, one in Expert, and some in dark.
 * Writes design-<theme>-<state>.png under outDir; commit only the `.small` copies (scripts/coord/shots.sh). The
 * temporary page and entry are removed in `finally` (UX-RULES-1107).
 *
 * Usage: node scripts/integrated-design-shots.mjs [outDir]      env: PORT (5198)
 */
import fs from 'node:fs/promises'
import path from 'node:path'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(here, '..')
const OUT = path.resolve(process.argv[2] || path.join(root, '..', '..', '.scratch', 'integrated-design', 'shots-answer'))
const PORT = process.env.PORT || '5198'
const HTML = path.join(root, 'src', 'integrated-design-shots.tmp.html')
const TSX = path.join(root, 'src', 'integrated-design-shots.tmp.tsx')

const entry = `
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import examples from './pages/results/__fixtures__/integratedDesign.json'
import { integratedDesignKey } from './api/integratedDesign'
import { IntegratedDesignLine, IntegratedDesignView } from './pages/results/IntegratedDesignTab'
import { PageBody } from './components/PageKit'
import { useUIStore } from './store/uiStore'
const q = new URLSearchParams(location.search), design = examples[q.get('s')]
useUIStore.setState({ currentProject: 'p', uiMode: q.has('expert') ? 'expert' : 'guided' })
document.documentElement.dataset.theme = q.get('theme')
const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
client.setQueryData(integratedDesignKey('p'), design)
createRoot(document.getElementById('root')).render(
  <QueryClientProvider client={client}>
    <div data-testid="harness" style={{ padding: 16, background: 'var(--color-bg)', color: 'var(--color-text)', width: 1100 }}>
      {q.has('line') ? <IntegratedDesignLine open={() => {}} /> : <PageBody><IntegratedDesignView design={design} /></PageBody>}
    </div>
  </QueryClientProvider>)
`
const page = `<!doctype html><html><head><meta charset="utf-8" /><link rel="stylesheet" href="/brand.css" /></head>
<body><div id="root"></div><script type="module" src="/src/integrated-design-shots.tmp.tsx"></script></body></html>`
const url = `http://127.0.0.1:${PORT}/src/integrated-design-shots.tmp.html`

let vite
const problems = []
try {
  const examples = JSON.parse(await fs.readFile(path.join(root, 'src/pages/results/__fixtures__/integratedDesign.json'), 'utf8'))
  const states = Object.keys(examples)
  await fs.writeFile(TSX, entry); await fs.writeFile(HTML, page)
  vite = spawn('npx', ['vite', '--port', PORT, '--strictPort', '--host', '127.0.0.1'], { cwd: root, stdio: 'ignore', detached: true })
  for (let i = 0; i < 60; i++) { try { if ((await fetch(url)).ok) break } catch {} await new Promise(r => setTimeout(r, 500)) }
  await fs.mkdir(OUT, { recursive: true })
  const browser = await chromium.launch()
  const shots = [...states.map(s => ['light', s, '']), ['dark', 'switchgear_decides', ''], ['dark', 'long_name', ''], ['light', 'out_of_date', '&line'], ['light', 'many_inputs', '&open'],
  ['light', 'grid_checks', '&expert'], ['dark', 'grid_checks', ''], ['dark', 'not_judged', ''],
  ['light', 'curve', '&expert'], ['dark', 'curve', '']]
  for (const [theme, st, line] of shots) {
    const ctx = await browser.newContext({ viewport: { width: 1180, height: 900 }, deviceScaleFactor: 2, reducedMotion: 'reduce' })
    const p = await ctx.newPage()
    p.on('pageerror', e => problems.push(`${theme}/${st}: ${e.message}`))
    // The page reads again when it opens.
    await p.route('**/integrated-design', r => r.fulfill({ json: examples[st] }))
    await p.goto(`${url}?theme=${theme}&s=${st}${line}`)
    await p.getByTestId('harness').waitFor(); await p.waitForTimeout(500)
    if (line === '&open') await p.getByRole('button', { name: 'Show values and sources' }).click()
    // The opened list is long: only its first screen, so that the small copy can still be read.
    await (line === '&open' ? p : p.getByTestId('harness')).screenshot({ path: path.join(OUT, `design-${theme}-${st}${line.replace('&', '-')}.png`) })
    await ctx.close()
  }
  await browser.close()
} finally {
  if (vite) process.kill(-vite.pid)
  await fs.rm(TSX, { force: true }); await fs.rm(HTML, { force: true })
}
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
