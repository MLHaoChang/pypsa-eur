// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07b: the Grid connection card and the scorecard read one word map.
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { CHECK_LABEL, CONNECTION_WORDS, VERDICT_WORDS } from './gridConnectionWords'
import { VerdictChip } from './GridReadinessScorecard'
import { OpenScorecardLink } from './GridConnectionCard'

describe('one word map for the card and the scorecard', () => {
  it('every verdict chip shows the map word', () => {
    for (const v of Object.keys(VERDICT_WORDS) as (keyof typeof VERDICT_WORDS)[]) {
      expect(renderToStaticMarkup(<VerdictChip verdict={v} />)).toContain(VERDICT_WORDS[v])
    }
  })
  it('the scorecard link reads the same wherever the count is shown', () => {
    expect(renderToStaticMarkup(<OpenScorecardLink testId="x" />)).toContain(CONNECTION_WORDS.openScorecard)
  })
  it('the after-the-run rows use the campus results labels', () => {
    expect(CHECK_LABEL.pcc_voltage).toBe('PCC voltage')
    expect(CONNECTION_WORDS.complianceTab).toBe('Grid compliance (TRGC)')
  })
})

describe('the count reaches section 10 and the Summary through the same link', () => {
  it('both echoes carry the one scorecard link text', async () => {
    const { readFileSync } = await import('node:fs')
    for (const f of ['../../pages/results/SummaryTab.tsx', '../../pages/hubDesign/ChaptersSection.tsx']) {
      const src = readFileSync(new URL(f, import.meta.url), 'utf8')
      expect(src).toMatch(/CONNECTION_WORDS\.openScorecard|OpenScorecardLink/)
    }
  })
})

describe('every campus check has a label', () => {
  it('names each check the API can return', () => {
    const checks = ['pcc_reactive', 'pcc_voltage', 'campus_voltage', 'transformer_loading', 'switchgear', 'cable_loading',
      'switch_loading', 'switch_fault_level', 'switch_over', 'pcc_q_band', 'pcc_power_factor'] as const
    for (const c of checks) expect(CHECK_LABEL[c]).toBeTruthy()
    expect(Object.keys(CHECK_LABEL).sort()).toEqual([...checks].sort())
  })
})
