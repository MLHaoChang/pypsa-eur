import { useResultsOutOfDateFlag } from '../store/resultsOutOfDate'
import { useUIStore } from '../store/uiStore'
import { useStaleRunKinds } from './useStaleRunKinds'

/** Whether the open project's results are out of date because its inputs changed after the last run: its
 *  figures withheld, or served from the last run (`useOutOfDateFiguresServed`). */
export function useResultsOutOfDate(): boolean {
  const project = useUIStore(s => s.currentProject)
  const flagged = useResultsOutOfDateFlag(s => s.project)
  const stale = useStaleRunKinds().includes('Optimisation')
  return !!project && flagged === project && stale
}

/** Whether the figures on screen are the last run's, served although its inputs have changed since
 *  (provenance-graph 14): the Results page then shows the "Out of date" band above them. */
export function useOutOfDateFiguresServed(): boolean {
  const served = useResultsOutOfDateFlag(s => s.served)
  return useResultsOutOfDate() && served
}
