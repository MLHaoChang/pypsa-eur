import { describe, expect, it } from 'vitest'
import { editedSinceStudy, LINK_SWEEP_RULE_CHANGED, LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN, STUDY_RULE_TEXT, studyRuleChanged, SWEEP_RULE_TEXT } from './linkSweepRule'

describe('a study made before the link-outage check changed (coherence issue 15)', () => {
  it('uses the reviewed sentences', () => {
    expect(STUDY_RULE_TEXT).toBe("The app's link-outage check has changed since this study: it now also covers links sized by the solver, and takes both links of one grid connection out together. The risks shown may be incomplete. Run the study again to refresh them.")
    expect(SWEEP_RULE_TEXT).toBe("The app's link-outage check has changed since this sweep: it now also covers links sized by the solver, and takes both links of one grid connection out together. The risks shown may be incomplete. Run the sweep again to refresh them.")
  })

  it('names the check but stays unknown when other changes cannot be told', () => {
    const rest = { edited_since_study: true, edited_since_study_cause: LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN }
    expect([studyRuleChanged(rest), editedSinceStudy(rest)]).toEqual([true, null])
  })

  it('is not an edit; anything else passes through', () => {
    const rule = { edited_since_study: true, edited_since_study_cause: LINK_SWEEP_RULE_CHANGED }
    expect([studyRuleChanged(rule), editedSinceStudy(rule)]).toEqual([true, false])
    // A cause this app does not know is still out of date.
    expect(editedSinceStudy({ edited_since_study: true, edited_since_study_cause: 'other' })).toBe(true)
    for (const v of [true, false, null, undefined]) {
      expect(editedSinceStudy({ edited_since_study: v })).toBe(v)
      expect(studyRuleChanged({ edited_since_study: v })).toBe(false)
    }
    expect(editedSinceStudy(null)).toBeUndefined()
  })
})
