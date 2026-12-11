import { useEffect, useRef } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { simulationApi } from '../api/simulation'
import type { SimulationStatus } from '../api/types'
import { solveIdOf } from '../site3d/useDispatchFresh'
import { nk } from '../utils/queryKeys'

/** How often an open Results page re-reads the status while nothing runs (template-e2e 51). */
export const RESULTS_STATUS_IDLE_POLL_MS = 10_000

/**
 * The status names a solve the page has not shown yet: it left `running`, it
 * holds a different fresh solve than the previous read (a solve run through the
 * API or the queue), or it went back to `idle` (a backend restart that dropped an
 * unsaved solve). A first read, the same solve, and an edit that clears the
 * dispatch (the status stays `completed`; the out-of-date paths handle it) are not.
 */
export function solveSeen(prev: SimulationStatus | undefined, next: SimulationStatus | undefined): boolean {
  if (!prev || !next) return false
  if (prev.running && !next.running) return true
  if (prev.status !== 'idle' && next.status === 'idle') return true
  const id = solveIdOf(next)
  return id != null && id !== solveIdOf(prev)
}

/**
 * The Results page's `/simulation/status` read, shared by its key with the other
 * readers. It polls fast while a solve runs and slowly while idle, so the page
 * learns of solves it did not start, and refreshes the results root and the flow
 * (the header's out-of-date count) when the status names a new solve.
 */
export function useResultsStatus(project: string | null) {
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: nk(project, 'simulationStatus'),
    queryFn: simulationApi.getStatus,
    refetchInterval: (q) => (q.state.data?.running ? 1500 : RESULTS_STATUS_IDLE_POLL_MS),
  })
  // The previous read belongs to one project: after a switch it is no "before".
  const prev = useRef<{ project: string | null; data: SimulationStatus } | undefined>(undefined)
  const data = query.data
  useEffect(() => {
    if (data === undefined) return
    const before = prev.current?.project === project ? prev.current.data : undefined
    prev.current = { project, data }
    if (!solveSeen(before, data)) return
    void qc.invalidateQueries({ queryKey: nk(project, 'results') })
    void qc.invalidateQueries({ queryKey: nk(project, 'flow') })
  }, [data, project, qc])
  return query
}
