// The app's link-outage check changed (coherence issue 15): a study or sweep made before the
// change reads out of date although nobody edited the network. The server says so beside its flag,
// and only when that is the whole reason; an edit wins and sends no cause.

export const LINK_SWEEP_RULE_CHANGED = 'link_sweep_rule_changed'

const changed = (run: 'study' | 'sweep') =>
  `The app's link-outage check has changed since this ${run}: it now also covers links sized by the solver. `
  + `The risks shown may be incomplete. Run the ${run} again to refresh them.`
export const STUDY_RULE_TEXT = changed('study')
export const SWEEP_RULE_TEXT = changed('sweep')

interface StudyFreshness {
  edited_since_study?: boolean | null
  edited_since_study_cause?: string | null
}

/** True when the changed check is the only reason the study is out of date. */
export function studyRuleChanged(study: StudyFreshness | null | undefined): boolean {
  return study?.edited_since_study === true && study.edited_since_study_cause === LINK_SWEEP_RULE_CHANGED
}

/** `edited_since_study` for a reader that shows no link risks: a changed check is not an edit. */
export function editedSinceStudy(study: StudyFreshness | null | undefined): boolean | null | undefined {
  return studyRuleChanged(study) ? false : study?.edited_since_study
}
