// A switch refused because a study runs on the current project (template-e2e
// 59 item 3, #2604): the refusal names the study first, and the same line
// offers the one way through, "Abort and switch". One helper for every entry
// point that meets 'busy-study': a toast (`toastBusyStudy`) or, where the
// caller shows the refusal inline, the button alone (`AbortAndSwitchButton`).
import toast from 'react-hot-toast'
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

/**
 * Toast a 'busy-study' switch result. With a label (the study is known) the
 * toast carries "Abort and switch"; without one it is the plain sentence.
 */
export function toastBusyStudy(r: { message: string; label?: string }, retry: () => unknown,
                               id?: string): void {
  const label = r.label
  if (!label) {
    toast.error(r.message, id ? { id } : undefined)
    return
  }
  toast.error(t => (
    <span className="flex items-center gap-2" data-testid="study-switch-refusal">
      <span>{r.message}</span>
      <button type="button" data-testid="study-switch-abort"
        className="shrink-0 font-medium underline"
        onClick={() => { toast.dismiss(t.id); void abortAndSwitch(retry, label) }}>
        Abort and switch
      </button>
    </span>
  ), { id, duration: 10_000 })
}
