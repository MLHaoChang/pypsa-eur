import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'

/** The canvas's series (`[results, project, series, source, …]`) and the solved sizes; the study's own record,
 *  report and worksheets have their pages' own refresh. */
const drawnOnCanvas = ({ queryKey: [, , name, source] }: { queryKey: readonly unknown[] }) =>
  name === 'vintage_results' || source === 'lopf' || source === 'ac_pf'

/**
 * Re-read `/simulation/status` and the canvas's results when a study the caller is polling leaves
 * `running` (bug 2, guided-mode spec §2.2).
 *
 * A live-network study (FMEA sweep, frontier, coupling / margin loop) ends
 * with a closing base re-solve that leaves fresh dispatch on the network.
 * Every reader of `simulationStatus` — the dock greeting, the status bar,
 * SnapshotPicker — kept its cached "not solved" until something else
 * invalidated it. Each panel that already polls its study calls this with the
 * polled status; only a transition out of `running` seen while mounted fires
 * (a mount on a finished study does not, and `undefined` — the query still
 * loading — is not treated as a status). The canvas stays mounted behind the
 * full-screen pages, so without them it keeps the previous study's.
 */
export function useStudyFinishedInvalidation(status: string | null | undefined): void {
  const qc = useQueryClient()
  const project = useUIStore(s => s.currentProject)
  // The previous sample belongs to ONE project (A5, deferred spec §2.2): after
  // a switch, project A's last `running` followed by project B's `done` is not
  // a transition, so a sample from another project is no "before".
  const prev = useRef<{ project: string | null; status: string | null } | undefined>(undefined)
  useEffect(() => {
    if (status === undefined) return
    const before = prev.current
    prev.current = { project, status }
    if (!before || before.project !== project) return
    if (before.status === 'running' && status !== 'running') {
      void qc.invalidateQueries({ queryKey: nk(project, 'simulationStatus') })
      void qc.invalidateQueries({ queryKey: nk(project, 'results'), predicate: drawnOnCanvas })
    }
  }, [status, project, qc])
}
