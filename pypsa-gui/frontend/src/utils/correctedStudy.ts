/** Why an energy-hub study reads out of date although nobody edited the network: an app update
 *  corrected the Monte Carlo after it ran (E4-02, E4-03). A cause of its own beside
 *  `edited_since_study`, which stays about edits; where both hold, this one is shown, and the Results
 *  card names both (`correctedBannerText`). The cause is the
 *  backend's `engine_revision.CORRECTED_TEXT` (parity test in test_reliability_engine_revision.py). */
type StudyMarks = { edited_since_study?: boolean | null; corrected_since_study?: boolean } | null | undefined

export const studyCorrected = (s: StudyMarks): boolean => s?.corrected_since_study === true

/** Known to be out of date, by an edit or by a correction. Null (cannot tell) is not. */
export const studyOutOfDate = (s: StudyMarks): boolean => s?.edited_since_study === true || studyCorrected(s)

const CAUSE = 'An app update corrected the reliability calculation after the study ran.'
export const CORRECTED_REASON = `${CAUSE} Run the study again to refresh.`
export const CORRECTED_EXPORT_TEXT =
  `Out of date: ${CAUSE.replace(/^A/, 'a')} Run the study again for a current export. The JSON file notes this too.`
export const CORRECTED_TEXT = `Out of date: ${CORRECTED_REASON.replace(/^A/, 'a')}`
/** On the Results card, which names the figures it covers. */
export const CORRECTED_BANNER_TEXT =
  'An app update corrected the reliability calculation after this study ran, so its verdict and expected shortfall may be wrong. Run the study again to refresh.'
/** The same with an edit since, which puts the cost and the risks out of date too. */
export const CORRECTED_AND_EDITED_BANNER_TEXT =
  'An app update corrected the reliability calculation after this study ran, and the network has been edited since. Its verdict, expected shortfall, design cost and risks may be wrong. Run the study again to refresh.'
/** The card's one banner for a corrected study; null or missing means the server could not compare. */
export const correctedBannerText = (edited: boolean | null | undefined): string =>
  edited === true ? CORRECTED_AND_EDITED_BANNER_TEXT
    : edited === false ? CORRECTED_BANNER_TEXT
      : `${CORRECTED_BANNER_TEXT} The app can't tell whether the network changed since.`
export const CORRECTED_GREETING =
  'An app update corrected the reliability calculation after the last study ran. Run the study again in Hub design.'

/** Why a study's generator outage rows are out of date (E4-01), or null. The cause is the backend's
 *  `engine_revision.OUTAGE_ROWS_TEXT`, sent only when it holds; with the study's own mark set as well,
 *  one line names both. */
export function outageRowsReason(
  s: { outage_rows_corrected_text?: string | null; corrected_since_study?: boolean } | null | undefined,
): string | null {
  if (!s?.outage_rows_corrected_text) return null
  return s.corrected_since_study === true
    ? 'An app update corrected the reliability calculation and the generator outage figures after the study ran. Run the study again to refresh.'
    : `${s.outage_rows_corrected_text} The verdict and the expected shortfall are not affected. Run the study again to refresh.`
}
