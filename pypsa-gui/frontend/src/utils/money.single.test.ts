import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { money } from './money'

const SRC = join(__dirname, '..')
const files = (d: string): string[] =>
  readdirSync(d).flatMap(n => {
    const p = join(d, n)
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(n) && !/\.test\./.test(n) ? [p] : []
  })

// Money-named helpers that predate this guard (wrappers, predicates, other formats). A new
// money formatter must call money(); do not add to this list, and never add `kpiMoney`.
const KNOWN = new Set([
  'DocumentValuesPicker.tsx: moneyPicked', 'DocumentValuesPicker.tsx: money',
  'ParameterMemory.tsx: isMoneyUnit', 'ParameterMemory.tsx: moneyStamp', 'workbookWords.ts: isMoney',
  'AssetFields.tsx: money', 'AssetFields.tsx: moneyYear', 'Verdict.tsx: money', 'decisionModel.ts: isMoneyUnit',
  'decisionModel.ts: formatMoney', 'decisionModel.ts: money', 'AssetCostsTable.tsx: money',
  'GridRiskTab.tsx: moneyForGridRisk', 'SummaryTab.tsx: lineMoney', 'TornadoChart.tsx: signedMoney',
  'TornadoChart.tsx: deltaMoney', 'LibraryBrowser.tsx: money', 'ReferenceApplyDrawer.tsx: money',
  'ValueFlowsView.tsx: Money', 'financeModel.ts: money', 'referenceWords.ts: money',
])

describe('one money notation (UX-RULES-1107, issue 06)', () => {
  it('writes thousands and millions the one way', () => {
    expect(money(657_000, 'EUR')).toBe('€ 657 k')
    expect(money(7_890_000, 'EUR')).toBe('€ 7.9 m')
  })

  it('no new money formatter appears in src/ (kpiMoney is gone)', () => {
    const offenders = files(SRC).filter(f => !f.endsWith(join('utils', 'money.ts'))).flatMap(f =>
      [...readFileSync(f, 'utf8').matchAll(/(?:function|const)\s+(\w*[Mm]oney\w*)\s*(?:=|\()/g)]
        .map(m => `${f.split('/').pop()}: ${m[1]}`))
      .filter(o => !KNOWN.has(o))
    expect(offenders).toEqual([])
  })
})
