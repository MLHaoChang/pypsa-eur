/** Why an energy-hub study reads out of date although nobody edited the network: an app update
 *  corrected the Monte Carlo after it ran (E4-02, E4-03). A cause of its own beside
 *  `edited_since_study`, which stays about edits; where both hold, this one is shown, and the Results
 *  card names both (`correctedBannerText`). The cause is the
 *  backend's `engine_revision.CORRECTED_TEXT` (parity test in test_reliability_engine_revision.py). */
type StudyMarks = { edited_since_study?: boolean | null; corrected_since_study?: boolean; corrected_since_text?: string }
  | null | undefined

export const studyCorrected = (s: StudyMarks): boolean => s?.corrected_since_study === true

/** Known to be out of date, by an edit or by a correction. Null (cannot tell) is not. */
export const studyOutOfDate = (s: StudyMarks): boolean => s?.edited_since_study === true || studyCorrected(s)

const CAUSE = 'An app update corrected the reliability calculation after the study ran.'
/** What the backend adds to the cause for this study, e.g. that the goal now holds in every period (E4-11). */
const added = (text: string | null | undefined): string =>
  text?.startsWith(`${CAUSE} `) ? text.slice(CAUSE.length) : ''
const withAdded = (sentence: string, text: string | null | undefined): string =>
  sentence.replace(' Run the study again', `${added(text)} Run the study again`)
export const CORRECTED_REASON = `${CAUSE} Run the study again to refresh.`
export const CORRECTED_EXPORT_TEXT =
  `Out of date: ${CAUSE.replace(/^A/, 'a')} Run the study again for a current export. The JSON file notes this too.`
export const CORRECTED_TEXT = `Out of date: ${CORRECTED_REASON.replace(/^A/, 'a')}`

/** The server's cause when an update changed only the assumed failure data (`engine_revision.RANGE_TEXT`). */
const RANGE_CAUSE = 'An app update changed the assumed failure data that this study used.'
/** `text`, one of the sentences here, with the cause that holds for study `s`. */
export const forStudy = (s: StudyMarks, text: string): string =>
  s?.corrected_since_text !== RANGE_CAUSE ? withAdded(text, s?.corrected_since_text)
    : text.replace(/corrected the reliability calculation after (the last|the|this) study ran/,
      (_, which: string) => `changed the assumed failure data that ${which === 'the last' ? which : 'this'} study used`)
      // the off-grid stress and sizing use no failure data
      .replace(', expected shortfall and off-grid results', ' and expected shortfall').replace(', off-grid results', '')

/** On the Results card, which names the figures it covers. */
export const CORRECTED_BANNER_TEXT =
  'An app update corrected the reliability calculation after this study ran, so its verdict, expected shortfall and off-grid results may be wrong. Run the study again to refresh.'
/** The same with an edit since, which puts the cost and the risks out of date too. */
export const CORRECTED_AND_EDITED_BANNER_TEXT =
  'An app update corrected the reliability calculation after this study ran, and the network has been edited since. Its verdict, expected shortfall, off-grid results, design cost and risks may be wrong. Run the study again to refresh.'
/** The card's one banner for a corrected study; null or missing means the server could not compare. */
export const correctedBannerText = (edited: boolean | null | undefined): string =>
  edited === true ? CORRECTED_AND_EDITED_BANNER_TEXT
    : edited === false ? CORRECTED_BANNER_TEXT
      : `${CORRECTED_BANNER_TEXT} The app can't tell whether the network changed since.`
export const CORRECTED_GREETING =
  'An app update corrected the reliability calculation after the last study ran. Run the study again in Hub design.'
