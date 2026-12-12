// A switch refused because a study runs on the current project (template-e2e
// 59 item 3, #2604): the refusal names the study first, and the same toast
// line offers the one way through, "Abort and switch". One helper for every
// entry point that toasts 'busy-study'.
import toast from 'react-hot-toast'
import { stopRunningStudy } from './projectActions'

/** Stop the running study, then run the caller's switch again; on a timeout, say so and stay put. */
export async function abortAndSwitch(retry: () => unknown): Promise<void> {
  const stopped = await stopRunningStudy('switching')
  if (!stopped.ok) {
    toast.error(stopped.message)
    return
  }
  await retry()
}

/**
 * Toast a 'busy-study' switch result. With a label (the switch's own probe
 * found the study) the toast carries "Abort and switch"; without one (the
 * backend's 409 sentence) it is the plain sentence, as before.
 */
export function toastBusyStudy(r: { message: string; label?: string }, retry: () => unknown,
                               id?: string): void {
  if (!r.label) {
    toast.error(r.message, id ? { id } : undefined)
    return
  }
  toast.error(t => (
    <span className="flex items-center gap-2" data-testid="study-switch-refusal">
      <span>{r.message}</span>
      <button type="button" data-testid="study-switch-abort"
        className="shrink-0 font-medium underline"
        onClick={() => { toast.dismiss(t.id); void abortAndSwitch(retry) }}>
        Abort and switch
      </button>
    </span>
  ), { id, duration: 10_000 })
}
