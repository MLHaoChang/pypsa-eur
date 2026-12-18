// GR17 shots: the CFE score line (light/dark). Temporary harness page under frontend/src, removed in finally.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const OUT = path.dirname(fileURLToPath(import.meta.url))
const FE = path.resolve(OUT, '../../pypsa-gui/frontend')
const html = path.join(FE, 'src/h17.tmp.html'), tsx = path.join(FE, 'src/h17.tmp.tsx')
fs.writeFileSync(html, `<!doctype html><html lang="en"><head><meta charset="UTF-8"/><title>h</title><link rel="stylesheet" href="/brand.css" /></head><body><div id="root"></div><script type="module" src="/src/h17.tmp.tsx"></script></body></html>`)
fs.writeFileSync(tsx, `import { createRoot } from 'react-dom/client'
import './index.css'
import './App'
import { CfeScoreLine } from './pages/results/ContractsRevenueTab'
document.documentElement.dataset.theme = new URLSearchParams(location.search).get('theme') ?? 'light'
createRoot(document.getElementById('root')!).render(<div id="frame" style={{ width: 520 }} className="bg-bg text-text p-3"><CfeScoreLine cfe={{ per_period: { _: { score: 0.625 } }, flags: [], notes: [], clean_carriers: [] } as never} /></div>)`)
const b = await chromium.launch()
try {
  for (const theme of ['light', 'dark']) {
    const p = await b.newPage({ deviceScaleFactor: 2 })
    p.on('pageerror', e => console.log('ERR', e.message.slice(0,300))); p.on('console', m => m.type()==='error' && console.log('C', m.text().slice(0,300)))
    await p.goto(`http://127.0.0.1:5299/src/h17.tmp.html?theme=${theme}`)
    await p.waitForSelector('[data-testid=cfe-score]', { timeout: 8000 })
    await p.locator('#frame').screenshot({ path: path.join(OUT, `shots/cfe-${theme}.png`) })
  }
} finally { await b.close(); fs.rmSync(html, { force: true }); fs.rmSync(tsx, { force: true }) }
