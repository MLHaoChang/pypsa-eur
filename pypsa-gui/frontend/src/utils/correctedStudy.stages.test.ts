// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { CORRECTED_BANNER_TEXT, CORRECTED_REASON, correctedBannerText, correctedReason } from './correctedStudy'

// The backend's `engine_revision.CORRECTED_TEXT`, and the same with `STAGES_TEXT`.
const CAUSE = 'An app update corrected the reliability calculation after the study ran.'
const STAGED = `${CAUSE} The goal now has to be met in every period.`

describe('the cause of a corrected study', () => {
  it('names the rule for staged plans where it is the cause (E4-11)', () => {
    expect(correctedReason({ corrected_since_text: STAGED })).toBe(`${STAGED} Run the study again to refresh.`)
    for (const edited of [true, false, null]) {
      expect(correctedBannerText(edited, STAGED))
        .toContain('may be wrong. The goal now has to be met in every period. Run the study again to refresh.')
    }
  })

  it('adds nothing otherwise', () => {
    for (const text of [CAUSE, undefined, 'Some other words.']) {
      expect(correctedReason({ corrected_since_text: text })).toBe(CORRECTED_REASON)
      expect(correctedBannerText(false, text)).toBe(CORRECTED_BANNER_TEXT)
    }
  })
})
