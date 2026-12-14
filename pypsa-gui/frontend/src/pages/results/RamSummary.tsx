// DC chain 18 (Step 4, "Where it can fail"): the shortfall against the goal and the
// single-point-of-failure count, shown in Guided and Expert alike so Expert never
// shows less. Nothing is computed here: the figures are the hub headline's own.
import { studyHasResults } from '../hubDesign/flow'
import { ReliabilityBullet } from '../hubDesign/cards/ResultsHeadline'
import { loleCi } from '../hubDesign/cards/ResultsCard'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

export function RamSummary({ spofCount }: { spofCount: number | null }) {
  const { study, running } = useHubStudy()
  const { review } = useHubReview(studyHasResults(study))
  const report = useHubReport(study, running)
  const lole = review?.summary?.mc_lole_h_per_year ?? report?.mc_lole_h ?? null
  const target = review?.summary?.target_lole_h ?? null
  const stale = review?.stale === true || study?.edited_since_study === true

  return (
    <div data-testid="ram-summary" className="mb-2 flex flex-col gap-1">
      {lole != null ? (
        <ReliabilityBullet lole={lole} target={target} ci={loleCi(report)} stale={stale} />
      ) : (
        <p data-testid="ram-summary-no-study" className="text-[11px] text-muted">
          {running ? 'The reliability study is running.'
            : 'Expected shortfall (h/yr) is not shown yet: run the reliability study to compare it with the goal.'}
        </p>
      )}
      {spofCount != null && (
        <p data-testid="ram-summary-spof" className="text-[11px] text-text">
          {spofCount === 0 ? 'No single point of failure.'
            : `${spofCount} single point${spofCount === 1 ? '' : 's'} of failure.`}
        </p>
      )}
    </div>
  )
}
