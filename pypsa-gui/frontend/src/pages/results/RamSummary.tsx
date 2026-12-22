// DC chain 18 (Step 4, "Where it can fail"): the shortfall against the goal and the
// single-point-of-failure count, shown in Guided and Expert alike so Expert never
// shows less. Nothing is computed here: the figures are the hub headline's own.
import ResultState from '../../components/ResultState'
import { FROM_EARLIER_SOLVE, studyFromEarlierSolve, studyHasResults } from '../hubDesign/flow'
import { ReliabilityBullet } from '../hubDesign/cards/ResultsHeadline'
import { loleCi } from '../hubDesign/cards/ResultsCard'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

export const spofCountWords = (n: number) =>
  n === 0 ? 'No single points of failure' : n === 1 ? '1 single point of failure' : `${n} single points of failure`

/** ``period``: the investment period the count is of, on a project that has them. ``capped``: the search was cut
 *  short, so a count of 0 does not mean there are none. */
export function RamSummary({ spofCount, period, capped }: { spofCount: number | null; period?: number; capped?: boolean }) {
  const { study, running } = useHubStudy()
  const { review } = useHubReview(studyHasResults(study))
  const report = useHubReport(study, running)
  const lole = review?.summary?.mc_lole_h_per_year ?? report?.mc_lole_h ?? null
  const target = review?.summary?.target_lole_h ?? null
  // DC-02 (owner): a dispatch solve with no edit since does not make the study out of date.
  const earlierSolve = studyFromEarlierSolve(review, study)
  const stale = (review?.stale === true && !earlierSolve) || study?.edited_since_study === true

  return (
    <div data-testid="ram-summary" className="mb-2 flex flex-col gap-1">
      {lole != null ? (
        <ReliabilityBullet lole={lole} target={target} ci={loleCi(report)} stale={stale} />
      ) : running ? (
        <ResultState state="running" reason="The reliability study is running." />
      ) : (
        <ResultState state="not_run" reason="The reliability study has not run. Run it to compare the expected shortfall (h/yr) with the goal." />
      )}
      {lole != null && earlierSolve && (
        <p data-testid="ram-summary-earlier-solve" className="text-[11px] text-muted">
          {FROM_EARLIER_SOLVE.charAt(0).toUpperCase() + FROM_EARLIER_SOLVE.slice(1)}
        </p>
      )}
      {spofCount != null && (
        <p data-testid="ram-summary-spof" className="text-[11px] text-text">
          {capped && spofCount === 0 ? 'Single points of failure not established' : spofCountWords(spofCount)}{period != null && ` in ${period}`}
        </p>
      )}
    </div>
  )
}
