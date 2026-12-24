import { useEffect } from 'react'
import { csvExportMark, useResultsOutOfDateFlag } from '../store/resultsOutOfDate'
import { useUIStore } from '../store/uiStore'
import { useOnlyRulesChanged } from './useOnlyRulesChanged'
import { useStaleRunKinds } from './useStaleRunKinds'

/** Whether the open project's results are out of date because its inputs changed after the last run: its
 *  figures withheld, or served from the last run (`useOutOfDateFiguresServed`). */
export function useResultsOutOfDate(): boolean {
  const project = useUIStore(s => s.currentProject)
  const flagged = useResultsOutOfDateFlag(s => s.project)
  const stale = useStaleRunKinds().includes('Optimisation')
  const served = useResultsOutOfDateFlag(s => s.served)
  const outOfDate = !!project && flagged === project && stale
  // Every surface that reads this keeps the CSV export mark in step with what it shows.
  const rulesOnly = useOnlyRulesChanged()
  useEffect(() => {
    csvExportMark.rulesOnly = rulesOnly
    csvExportMark.outOfDate = rulesOnly || (outOfDate && served)
  }, [rulesOnly, outOfDate, served])
  return outOfDate
}

/** Whether the figures on screen are the last run's, served although its inputs have changed since
 *  (provenance-graph 14), or kept although the app now solves the project otherwise: the Results page then
 *  shows the "Out of date" band above them. Without an edit the readers send no header, so the flow alone says it. */
export function useOutOfDateFiguresServed(): boolean {
  const outOfDate = useResultsOutOfDate()
  const served = useResultsOutOfDateFlag(s => s.served)
  const rulesOnly = useOnlyRulesChanged()
  return outOfDate ? served : rulesOnly
}
