// A sizing loop that the goal or the site keeps from starting (E4-13): the reason stands
// where the loop's verdict would, and no earlier verdict stands beside it.
import { blockerMessage } from '../../utils/blockerMessage'

/** `services/adequacy/site_shortfall.py`'s refusal; any other one is a blocked start. */
const OUT_OF_REACH = 'goal_out_of_reach'

export function notStartedReason(err: unknown): string | null {
  const detail = (err as { response?: { data?: { detail?: { error_kind?: string } } } })?.response?.data?.detail
  return detail?.error_kind === OUT_OF_REACH ? blockerMessage(err) : null
}

export function LoopNotStarted({ reason, testId }: { reason: string; testId: string }) {
  return (
    <div className="flex flex-col items-start gap-1" role="status" data-testid={testId}>
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-warn/10 text-warn">not started</span>
      <p className="text-[11px] text-text">{reason}</p>
    </div>
  )
}
