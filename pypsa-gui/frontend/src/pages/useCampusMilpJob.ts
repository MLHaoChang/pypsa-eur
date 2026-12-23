// The campus joint optimisation (MILP) job, as the panel sees it (plan C12).
//
// The same shape as `pages/reports/useReportJob.ts`: `GET …/milp` is polled
// every 1.5 s while the record says `queued` or `running` and not otherwise, and `start` /
// `cancel` are mutations over the job routes that re-read the status on
// success so polling begins on the next tick.
//
// The transition is what matters: on the poll where the record is no longer
// open (→ `done` / `cancelled` / `failed` / `out_of_date`) `onFinished` is called once, so
// the panel re-reads its state and shows the results. A record already
// terminal at first read (the last job of an earlier visit) is a baseline.
//
// A start that gets no answer (a timeout, a dropped connection) may have
// started the job all the same: the backend makes the campus run first, in
// the request. The record is then re-read, and `onStarted` called so the panel
// re-reads its state, rather than taking the job as never started.
import { useCallback, useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, isNoAnswer, type CampusSettings, type MilpJobRecord } from '../api/campusElectrical'

export const CAMPUS_MILP_KEY = (project: string) => ['campusElectrical', 'milp', project] as const
export const CAMPUS_MILP_POLL_MS = 1500

const OPEN = new Set<string>(['queued', 'running'])
const isOpen = (r: MilpJobRecord | null | undefined) => OPEN.has(r?.state ?? '')

export interface CampusMilpJobApi {
  record: MilpJobRecord | null
  /** Waiting for its turn, or running. */
  isRunning: boolean
  isStarting: boolean
  /** A cancel was asked and the record has not left `running` yet. */
  cancelling: boolean
  start: (settings: CampusSettings) => Promise<MilpJobRecord>
  cancel: () => Promise<void>
  /** Read the record again: a finished campus run may have started one. */
  refresh: () => void
}

export function useCampusMilpJob(
  project: string, options: { onStarted?: () => void; onFinished?: (r: MilpJobRecord) => void } = {},
): CampusMilpJobApi {
  const qc = useQueryClient()
  const status = useQuery({
    queryKey: CAMPUS_MILP_KEY(project),
    queryFn: () => campusApi.milpStatus(project),
    retry: false,
    refetchInterval: (q) => (isOpen(q.state.data) ? CAMPUS_MILP_POLL_MS : false),
  })
  const record = status.data ?? null
  const isRunning = isOpen(record)

  const prev = useRef<MilpJobRecord['state'] | null | undefined>(undefined)
  const onFinishedRef = useRef(options.onFinished)
  onFinishedRef.current = options.onFinished
  useEffect(() => {
    const now = record?.state ?? null
    const before = prev.current
    prev.current = now
    if (!OPEN.has(before ?? '') || isOpen(record) || !record) return
    onFinishedRef.current?.(record)
  }, [record])

  const refresh = useCallback(() => qc.invalidateQueries({ queryKey: CAMPUS_MILP_KEY(project) }), [project, qc])

  const cancelMutation = useMutation({
    mutationFn: () => campusApi.cancelMilp(project),
    onSuccess: () => { void refresh() },
  })
  const startMutation = useMutation({
    mutationFn: (settings: CampusSettings) => campusApi.startMilp(project, settings),
    onSuccess: (rec) => {
      cancelMutation.reset()
      if (!rec.run_job) qc.setQueryData(CAMPUS_MILP_KEY(project), rec)      // else the campus run starts it later
      options.onStarted?.()
      void refresh()
    },
    onError: (e) => {
      if (!isNoAnswer(e)) return
      options.onStarted?.()
      void refresh()
    },
  })

  return {
    record,
    isRunning,
    isStarting: startMutation.isPending,
    cancelling: isRunning && cancelMutation.isSuccess && cancelMutation.data?.cancelling === true,
    start: useCallback((s: CampusSettings) => startMutation.mutateAsync(s), [startMutation]),
    refresh: useCallback(() => { void refresh() }, [refresh]),
    cancel: useCallback(async () => { await cancelMutation.mutateAsync() }, [cancelMutation]),
  }
}
