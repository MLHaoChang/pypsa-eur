import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { simulationApi } from '../api/simulation'
import type { SimulationStatus } from '../api/types'
import { runWhen } from '../pages/results/runWhen'
import { solveIdOf } from '../site3d/useDispatchFresh'
import { useSimulationStore } from '../store/simulationStore'
import { nk } from '../utils/queryKeys'

/** How often an open Results page re-reads the status while nothing runs (template-e2e 51). */
export const RESULTS_STATUS_IDLE_POLL_MS = 10_000
/** How long the "Updated from …" cue stays when the reader does nothing. */
export const REFRESH_CUE_MS = 10_000

/**
 * The status names a solve the page has not shown yet: it left `running`, it
 * holds a different fresh solve than the previous read (a solve run through the
 * API or the queue), or it moved to `idle` or `failed` (a backend restart that
 * dropped an unsaved solve, a solve that failed). A first read, a solve still
 * running (it refreshes when it ends), the same solve, and a parameter edit (the status stays `completed`) are not. A topology edit
 * also moves the status to `idle`; refreshing then matches the status bar's
 * "Results cleared" path.
 */
export function solveSeen(prev: SimulationStatus | undefined, next: SimulationStatus | undefined): boolean {
  if (!prev || !next || next.running) return false
  if (prev.running) return true
  if (prev.status !== next.status && (next.status === 'idle' || next.status === 'failed')) return true
  const id = solveIdOf(next)
  return id != null && id !== solveIdOf(prev)
}

/** The cue beside the solve pill after a refresh this page did not ask for. */
export function refreshCue(next: SimulationStatus): string {
  if (solveIdOf(next) == null) return 'Updated: the server no longer holds a solve for this project.'
  const when = runWhen(next.solved_at)
  return when ? `Updated from the solve that finished ${when}.` : 'Updated from the latest solve.'
}

/**
 * The Results page's `/simulation/status` read, shared by its key with the other
 * readers. It polls fast while a solve runs and slowly while idle, so the page
 * learns of solves it did not start. When the status names a new solve it
 * refreshes, in place, the caches a finished queue job refreshes
 * (`useJobTerminalInvalidation`) plus the flow (the header's out-of-date count).
 * `refreshed` is the cue for a solve this page did not run; it clears after
 * `REFRESH_CUE_MS` or on the next pointer or key press.
 */
export function useResultsStatus(project: string | null) {
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: nk(project, 'simulationStatus'),
    queryFn: simulationApi.getStatus,
    refetchInterval: (q) => (q.state.data?.running ? 1500 : RESULTS_STATUS_IDLE_POLL_MS),
  })
  const [refreshed, setRefreshed] = useState<string | null>(null)
  // The previous read belongs to one project: after a switch it is no "before".
  const prev = useRef<{ project: string | null; data: SimulationStatus } | undefined>(undefined)
  const data = query.data
  useEffect(() => {
    if (data === undefined) return
    const before = prev.current?.project === project ? prev.current.data : undefined
    prev.current = { project, data }
    if (!solveSeen(before, data)) return
    for (const key of ['results', 'flow', 'meta', 'resultsBundle']) {
      void qc.invalidateQueries({ queryKey: nk(project, key) })
    }
    // This page's own run (the header set the store to running) needs no cue.
    setRefreshed(useSimulationStore.getState().status === 'running' ? null : refreshCue(data))
  }, [data, project, qc])
  useEffect(() => { setRefreshed(null) }, [project])
  useEffect(() => {
    if (refreshed == null) return
    const clear = () => setRefreshed(null)
    const timer = window.setTimeout(clear, REFRESH_CUE_MS)
    window.addEventListener('pointerdown', clear)
    window.addEventListener('keydown', clear)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('pointerdown', clear)
      window.removeEventListener('keydown', clear)
    }
  }, [refreshed])
  return { ...query, refreshed }
}
