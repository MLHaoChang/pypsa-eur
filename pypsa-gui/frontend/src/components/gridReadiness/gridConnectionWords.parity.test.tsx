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
