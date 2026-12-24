import { describe, expect, it } from 'vitest'
import {
  CORRECTED_AND_EDITED_BANNER_TEXT, CORRECTED_BANNER_TEXT, CORRECTED_EXPORT_TEXT, CORRECTED_GREETING, CORRECTED_REASON,
  CORRECTED_TEXT, forStudy,
} from './correctedStudy'

const ALL = [CORRECTED_AND_EDITED_BANNER_TEXT, CORRECTED_BANNER_TEXT, CORRECTED_EXPORT_TEXT, CORRECTED_GREETING,
  CORRECTED_REASON, CORRECTED_TEXT]

describe('the cause a study is out of date for', () => {
  it('keeps the corrected calculation for every other study', () => {
    for (const s of [null, {}, { corrected_since_text: 'An app update corrected the reliability calculation after the study ran.' }]) {
      expect(ALL.map(t => forStudy(s, t))).toEqual(ALL)
    }
  })

  it('names the changed assumed failure data in each sentence', () => {
    const s = { corrected_since_study: true, corrected_since_text: 'An app update changed the assumed failure data that this study used.' }
    expect(forStudy(s, CORRECTED_REASON))
      .toBe('An app update changed the assumed failure data that this study used. Run the study again to refresh.')
    expect(forStudy(s, CORRECTED_BANNER_TEXT)).toBe('An app update changed the assumed failure data that this study used, so its '
      + 'verdict and expected shortfall may be wrong. Run the study again to refresh.')
    expect(forStudy(s, CORRECTED_GREETING))
      .toBe('An app update changed the assumed failure data that the last study used. Run the study again in Hub design.')
    for (const t of ALL) {
      expect(forStudy(s, t)).not.toContain('corrected')
      expect(forStudy(s, t)).not.toContain('off-grid')
    }
  })
})
