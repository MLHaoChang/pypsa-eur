// One Run (workflow W4, DC coherence 04): the Guided study solves a private
// copy that only the results reads see, while the grid checks draft from the
// saved, solved network and the investment case values the live dispatch.
// So when a study this page watched run finishes, the project's dispatch solve
// follows through the header's own path (`requestDispatchSolve`: the save, the
// queue, the lock and site gates), and the grid checks and the investment case
// can run without a second Run. The solve edits nothing, so the study stays
// current.
import { useEffect, useRef } from 'react'
import type { EhStudyPayload } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'

type StudyRun = Pick<EhStudyPayload, 'status' | 'started_at'> | null | undefined

/** True when the study run seen before as running is now the same run, done.
 *  A run read already finished (a page opened after it), a failed or aborted
 *  run, or another run's record never queues a solve. */
export function studyJustFinished(before: StudyRun, now: StudyRun): boolean {
  return before?.status === 'running' && now?.status === 'done'
    && before.started_at != null && before.started_at === now.started_at
}

/** Queues the dispatch solve once per study run that finishes while it is watched. */
export function useStudyThenDispatch(study: StudyRun, project: string | null) {
  const seen = useRef<{ project: string | null; study: StudyRun }>({ project, study })
  useEffect(() => {
    const before = seen.current
    seen.current = { project, study }
    if (before.project !== project) return
    if (studyJustFinished(before.study, study)) useUIStore.getState().requestDispatchSolve()
  }, [study, project])
}
