// The reference design study's verdict in one line, for the Summary's Reliability
// row and the top of the Adequacy page: the two show the same words.
import type { EhReview, EhStudyPayload } from '../../api/simulation'
import { studyOutOfDate } from '../../utils/correctedStudy'
import { figureName } from '../../utils/figureWords'
import { inPeriod, judgedLole } from '../../utils/stageGoal'
import { FROM_EARLIER_SOLVE, studyFromEarlierSolve, studyHasResults } from '../hubDesign/flow'
import { verdictWord } from '../hubDesign/verdictWords'

/** The study's expected shortfall and where it is from; null when the study states none. */
export function studyShortfall(
  review: EhReview | null | undefined, study: EhStudyPayload | null | undefined,
): { figure: string; origin: string } | null {
  const summary = review?.status === 'ok' ? review.summary : null
  const worst = summary?.worst_stage
  const lole = judgedLole(worst, summary?.mc_lole_h_per_year)
  if (lole == null) return null
  // DC-02 (owner): a dispatch solve clears the adequacy payload but not the study; its figure stays, labelled.
  const origin = studyFromEarlierSolve(review, study) ? FROM_EARLIER_SOLVE : 'from the study'
    + ((review?.status === 'ok' && review.stale === true) || studyOutOfDate(study) ? ' (out of date)' : '')
  const assumed = summary?.assumed_ranges
  const figure = assumed ? `${figureName('expected_shortfall')}: ${assumed.figure}, on assumed failure data`
    : `${figureName('expected_shortfall')} ${lole.toFixed(1)} h/yr${inPeriod(worst)}`
  return { figure, origin }
}

export type StudyVerdictLine =
  | { state: 'reading' | 'failed'; text: string }
  | { state: 'verdict'; verdict: 'pass' | 'fail' | 'inconclusive'; text: string }

/** The line itself; null without a study that has results, or when it gave no verdict. */
export function studyVerdictLine({ review, study, reading, failed }: {
  review: EhReview | null | undefined
  study: EhStudyPayload | null | undefined
  reading: boolean
  failed: boolean
}): StudyVerdictLine | null {
  // A study whose verdict is not in hand is said so: the figures beside it alone read as a pass.
  if (studyHasResults(study) && failed) return { state: 'failed', text: 'The study\'s verdict could not be read' }
  if (studyHasResults(study) && reading) return { state: 'reading', text: 'Reading the study\'s verdict…' }
  const shortfall = studyShortfall(review, study)
  const summary = review?.status === 'ok' ? review.summary : null
  const verdict = summary?.verdict
  if (!shortfall || (verdict !== 'pass' && verdict !== 'fail' && verdict !== 'inconclusive')) return null
  const { figure, origin } = shortfall
  const goal = summary?.target_lole_h
  return {
    state: 'verdict', verdict,
    text: `${verdictWord(verdict)}: ${figure.charAt(0).toLowerCase()}${figure.slice(1)}`
      + `${goal != null ? `, goal ${goal} h/yr` : ''}, ${origin}`,
  }
}
