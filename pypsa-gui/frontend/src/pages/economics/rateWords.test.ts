// UX 43 on #2489 (item 5, option A): Guided's key values and Expert's editors show
// each rate under one label, from one constant, with no second copy in any view.
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { RATE_WORDS } from './rateWords'

const SRC = path.resolve(__dirname, '../..')
const READERS = ['pages/economics/RatesForm.tsx', 'pages/results/investment/FinanceInputsEditor.tsx',
                 'pages/commercial/CommercialShell.tsx']

function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(e => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return sources(p)
    return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : []
  })
}

describe('the two rate labels', () => {
  it('are read from RATE_WORDS by the editor and the Guided summary', () => {
    for (const f of READERS) {
      const text = fs.readFileSync(path.join(SRC, f), 'utf8')
      expect(text, f).toMatch(/import \{[^}]*\bRATE_WORDS\b[^}]*\} from '[./]*\/?(economics\/)?rateWords'/)
      expect(text, f).toMatch(/RATE_WORDS\.(lp|wacc)/)
    }
  })

  it('are written nowhere else in the app', () => {
    const own = path.join(SRC, 'pages/economics/rateWords.ts')
    for (const f of sources(SRC).filter(f => f !== own)) {
      const text = fs.readFileSync(f, 'utf8')
      for (const w of Object.values(RATE_WORDS)) expect(text.includes(w), `${path.relative(SRC, f)}: "${w}"`).toBe(false)
    }
  })
})
