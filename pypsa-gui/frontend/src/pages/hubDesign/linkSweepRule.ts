// The app's link-outage check changed (coherence issue 15): a study or sweep made before the
// change reads out of date although nobody edited the network. The server says so beside its flag,
// when no edit is known; an edit wins and sends no cause. A record that cannot say whether anything
// else changed sends the second cause.

export const LINK_SWEEP_RULE_CHANGED = 'link_sweep_rule_changed'
export const LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN = 'link_sweep_rule_changed_rest_unknown'

/** Whether a cause names the changed check, whatever is known about other changes. */
export const isLinkSweepRule = (cause: string | null | undefined): boolean =>
  cause === LINK_SWEEP_RULE_CHANGED || cause === LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN

const changed = (run: 'study' | 'sweep') =>
  `The app's link-outage check has changed since this ${run}: it now also covers links sized by the solver, `
  + `and takes both links of one grid connection out together. `
  + `The risks shown may be incomplete. Run the ${run} again to refresh them.`
export const STUDY_RULE_TEXT = changed('study')
export const SWEEP_RULE_TEXT = changed('sweep')

interface StudyFreshness {
  edited_since_study?: boolean | null
  edited_since_study_cause?: string | null
}

/** True when the changed check is the only known reason the study is out of date. */
export function studyRuleChanged(study: StudyFreshness | null | undefined): boolean {
  return study?.edited_since_study === true && isLinkSweepRule(study.edited_since_study_cause)
}

/** `edited_since_study` for a reader that shows no link risks: a changed check is not an edit,
 *  and null when other changes cannot be told. */
export function editedSinceStudy(study: StudyFreshness | null | undefined): boolean | null | undefined {
  if (!studyRuleChanged(study)) return study?.edited_since_study
  return study?.edited_since_study_cause === LINK_SWEEP_RULE_CHANGED ? false : null
}
