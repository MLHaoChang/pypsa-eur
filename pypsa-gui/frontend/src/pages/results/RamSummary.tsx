// DC chain 18 (Step 4, "Where it can fail"): the shortfall against the goal and the
// single-point-of-failure count, shown in Guided and Expert alike so Expert never
// shows less. Nothing is computed here: the figures are the hub headline's own.
import ResultState from '../../components/ResultState'
import { FROM_EARLIER_SOLVE, studyFromEarlierSolve, studyHasResults } from '../hubDesign/flow'
import { averageLole, judgedLole } from '../../utils/stageGoal'
import { StageGoalList } from '../../components/StageGoalList'
import { CORRECTED_REASON, forStudy, studyCorrected, studyOutOfDate } from '../../utils/correctedStudy'
import { assumedCases, stagesNote } from './assumedData'
import { ReliabilityBullet } from '../hubDesign/cards/ResultsHeadline'
import { loleCi } from '../hubDesign/cards/ResultsCard'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

export const spofCountWords = (n: number) =>
  n === 0 ? 'No single points of failure' : n === 1 ? '1 single point of failure' : `${n} single points of failure`

export function RamSummary({ spofCount, spofStage }: { spofCount: number | null; spofStage?: number | string }) {
  const { study, running } = useHubStudy()
  const { review } = useHubReview(studyHasResults(study))
  const report = useHubReport(study, running)
  const lole = judgedLole(review?.summary?.worst_stage, review?.summary?.mc_lole_h_per_year ?? averageLole(report))
  const target = review?.summary?.target_lole_h ?? null
  // DC-02 (owner): a dispatch solve with no edit since does not make the study out of date.
  const earlierSolve = studyFromEarlierSolve(review, study)
  const corrected = studyCorrected(study)
  const stale = (review?.stale === true && !earlierSolve) || studyOutOfDate(study)

  return (
    <div data-testid="ram-summary" className="mb-2 flex flex-col gap-1">
      {lole != null ? (
        <ReliabilityBullet lole={lole} target={target} ci={loleCi(report)} stale={stale}
          feederBound={review?.summary?.verdict === 'inconclusive'}
          noFailureData={review?.summary?.no_failure_data_holds === true}
          assumed={assumedCases(review?.summary?.assumed_ranges, review?.summary?.verdict)} period={review?.summary?.worst_stage?.period} />
      ) : running ? (
        <ResultState state="running" reason="The reliability study is running." />
      ) : studyHasResults(study) ? (
        <p data-testid="ram-summary-no-shortfall" className="text-[11px] text-muted">The last study has no expected shortfall figure.</p>
      ) : (
        <ResultState state="not_run" reason="The reliability study has not run. Run it to compare the expected shortfall (h/yr) with the goal." />
      )}
      <StageGoalList stages={report?.sections?.certification?.payload?.stages}
        worst={report?.sections?.certification?.payload?.worst_stage} goal={target != null}
        note={stagesNote(report?.sections?.certification?.payload)} />
      {lole != null && corrected && (
        <p data-testid="ram-summary-corrected" className="text-[11px] text-warn">{forStudy(study, CORRECTED_REASON)}</p>
      )}
      {lole != null && earlierSolve && (
        <p data-testid="ram-summary-earlier-solve" className="text-[11px] text-muted">
          {FROM_EARLIER_SOLVE.charAt(0).toUpperCase() + FROM_EARLIER_SOLVE.slice(1)}
        </p>
      )}
      {spofCount != null && (
        <p data-testid="ram-summary-spof" className="text-[11px] text-text">
          {spofCountWords(spofCount)}{spofStage != null && ` in ${spofStage}`}
        </p>
      )}
    </div>
  )
}
