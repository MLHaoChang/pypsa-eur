// DC chain 18 (Step 4, "Where it can fail"): the shortfall against the goal and the
// single-point-of-failure count, shown in Guided and Expert alike so Expert never
// shows less. Nothing is computed here: the figures are the hub headline's own.
import ResultState from '../../components/ResultState'
import { studyHasResults } from '../hubDesign/flow'
import { ReliabilityBullet } from '../hubDesign/cards/ResultsHeadline'
import { loleCi } from '../hubDesign/cards/ResultsCard'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

export const spofCountWords = (n: number) =>
  n === 0 ? 'No single points of failure' : n === 1 ? '1 single point of failure' : `${n} single points of failure`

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
        <>
          {stale && <ResultState state="stale" reason="The network changed since the reliability study ran, so this shortfall may no longer hold." />}
          <ReliabilityBullet lole={lole} target={target} ci={loleCi(report)} stale={stale} />
        </>
      ) : running ? (
        <ResultState state="running" reason="The reliability study is running." />
      ) : (
        <ResultState state="not_run" reason="The reliability study has not run. Run it to compare the expected shortfall (h/yr) with the goal." />
      )}
      {spofCount != null && (
        <p data-testid="ram-summary-spof" className="text-[11px] text-text">
          {spofCountWords(spofCount)}
        </p>
      )}
    </div>
  )
}
