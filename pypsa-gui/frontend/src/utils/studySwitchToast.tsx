// A switch refused because a study runs on the current project (template-e2e
// 59 item 3, #2604): the refusal names the study first, and the same line
// offers the one way through, "Abort and switch". One helper for every entry
// point that meets 'busy-study': a toast (`toastBusyStudy`) or, where the
// caller shows the refusal inline, the button alone (`AbortAndSwitchButton`).
import { useEffect } from 'react'
import toast from 'react-hot-toast'
import { resultsApi } from '../api/simulation'
import { stopRunningStudy } from './projectActions'
import { capitalised } from './studyAbortTable'

/**
 * Stop the running study, then run the caller's switch again. A stop that
 * times out says so and stays put; a switch that throws after the stop says
 * so with the study's label, never raw transport text.
 */
export async function abortAndSwitch(retry: () => unknown, label: string): Promise<void> {
  const stopped = await stopRunningStudy('switching')
  if (!stopped.ok) {
    toast.error(stopped.message)
    return
  }
  try {
    await retry()
  } catch {
    toast.error(`${capitalised(label)} was stopped, but the switch did not finish. Try again in a moment.`)
  }
}

/** The "Abort and switch" button, for a refusal the caller shows inline. */
export function AbortAndSwitchButton({ retry, label, className }: {
  retry: () => unknown; label: string; className?: string
}) {
  return (
    <button type="button" data-testid="study-switch-abort"
      className={className ?? 'shrink-0 font-medium underline'}
      onClick={() => { void abortAndSwitch(retry, label) }}>
      Abort and switch
    </button>
  )
}

// The refusal stays until the user dismisses it or the study stops (UX on
// #2674): while it shows, the same route the stop uses is polled, bounded.
const WATCH_POLL_MS = 2_000
const WATCH_MAX_POLLS = 300

function StudyRefusalToast({ id, message, label, retry }: {
  id: string; message: string; label: string; retry: () => unknown
}) {
  useEffect(() => {
    let stopped = false
    let polls = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (stopped || polls >= WATCH_MAX_POLLS) return
      polls += 1
      try {
        const probe = await resultsApi.getRunningStudy()
        if (stopped) return
        if (!probe?.study) { toast.dismiss(id); return }
      } catch { /* a failed probe proves nothing: keep the refusal up */ }
      if (!stopped) timer = setTimeout(() => { void tick() }, WATCH_POLL_MS)
    }
    timer = setTimeout(() => { void tick() }, WATCH_POLL_MS)
    return () => { stopped = true; clearTimeout(timer) }
  }, [id])
  return (
    <span className="flex items-center gap-2" data-testid="study-switch-refusal">
      <span>{message}</span>
      <button type="button" data-testid="study-switch-abort"
        className="shrink-0 font-medium underline"
        onClick={() => { toast.dismiss(id); void abortAndSwitch(retry, label) }}>
        Abort and switch
      </button>
      <button type="button" aria-label="Dismiss" className="shrink-0 px-1 text-muted"
        onClick={() => toast.dismiss(id)}>×</button>
    </span>
  )
}

/**
 * Toast a 'busy-study' switch result. With a label (the study is known) the
 * toast carries "Abort and switch" and stays until dismissed or the study
 * stops; without one it is the plain sentence.
 */
export function toastBusyStudy(r: { message: string; label?: string }, retry: () => unknown,
                               id?: string): void {
  const label = r.label
  if (!label) {
    toast.error(r.message, id ? { id } : undefined)
    return
  }
  toast.error(t => <StudyRefusalToast id={t.id} message={r.message} label={label} retry={retry} />,
    { id, duration: Infinity })
}
