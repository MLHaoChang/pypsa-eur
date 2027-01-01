import { useCallback, useEffect, useRef, useState } from 'react'
import { useUIStore } from '../store/uiStore'
import { useSolveQueue } from './useSolveQueue'
import { useHubStudy } from '../pages/hubDesign/useHubData'
import { isActive } from '../api/solveQueue'
import { outcomeFromJob, outcomeFromStudy, studyKey, type RunOutcome } from '../utils/runStatus'

// The queue and study APIs emit epoch seconds. Also accept serialized date-times.
function finishMs(value: unknown): number | null {
  const ms = typeof value === 'number' ? value * 1000 : typeof value === 'string' ? Date.parse(value) : NaN
  return Number.isFinite(ms) ? ms : null
}

interface FinishedRun {
  outcome: RunOutcome
  finish: number | null
  study: boolean
  dismissed?: boolean
}

function lastFinished(previous: FinishedRun | null, next: FinishedRun | null): FinishedRun | null {
  if (!next) return previous
  if (!previous) return next
  if (previous.finish !== null && next.finish !== null && previous.finish !== next.finish) {
    return next.finish > previous.finish ? next : previous
  }
  // The original traversal considers the study after the queue.
  return previous.study && !next.study ? previous : next
}

/**
 * How the last run of the project on screen ended, kept until the user
 * dismisses it, a new run starts or the project changes (run progress slice
 * 2b; audit #25: the 6 s toast was the only way to reach the results).
 *
 * Only runs this tab saw going on count: a run that ended before the page
 * loaded is the "missed while away" summary's (slice 3), not this line's. A
 * finished run never jumps anywhere by itself (UX plan GO 1).
 */
export function useRunOutcome(): { outcome: RunOutcome | null; dismiss: () => void } {
  const project = useUIStore(s => s.currentProject)
  const { data: queue } = useSolveQueue()
  const { study } = useHubStudy()
  const seen = useRef(new Set<string>())
  const latest = useRef<FinishedRun | null>(null)
  const [outcome, setOutcome] = useState<RunOutcome | null>(null)

  useEffect(() => {
    seen.current = new Set()
    latest.current = null
    setOutcome(null)
  }, [project])

  useEffect(() => {
    if (!project) return
    let ended: FinishedRun | null = null
    let running = false
    let started = false
    for (const job of queue?.jobs ?? []) {
      if (job.project_id !== project) continue
      if (isActive(job)) {
        if (!seen.current.has(job.id)) started = true
        seen.current.add(job.id)
        running = true
        continue
      }
      if (!seen.current.has(job.id)) continue
      seen.current.delete(job.id)
      const o = outcomeFromJob(job)
      if (o) ended = lastFinished(ended, { outcome: o, finish: finishMs(job.finished_at), study: false })
    }
    const sKey = studyKey(study)
    if (sKey && study?.status === 'running') {
      if (!seen.current.has(sKey)) started = true
      seen.current.add(sKey)
      running = true
    } else if (sKey && seen.current.has(sKey)) {
      const o = outcomeFromStudy(study)
      if (o) {
        seen.current.delete(sKey)
        ended = lastFinished(ended, { outcome: o, finish: finishMs(study?.finished_at), study: true })
      }
    }
    // Queue and study can deliver already-finished runs in separate responses.
    const last = lastFinished(started ? null : latest.current, ended)
    latest.current = last
    if (running) setOutcome(null)
    // A running item disappearing does not count as observing a completion.
    else if (ended && last && !last.dismissed) setOutcome(last.outcome)
  }, [queue, study, project])

  const dismiss = useCallback(() => {
    if (latest.current) latest.current.dismissed = true
    setOutcome(null)
  }, [])
  return { outcome, dismiss }
}
