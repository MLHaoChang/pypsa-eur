// DC COH 03: the front's reliability lever (reserve margin or ENS target) is a
// design setting, not the goal. The line names the goal each point is read
// against, in the Goal's own words, and links to the one place it is set.
import { openReliabilityGoalFrom } from '../../../layout/flowNavigation'
import { ASSUMED_GOAL_SOURCE, assumedLole, goalWords, useReliabilityGoal } from '../../../hooks/useReliabilityGoal'
import { AssumedChip } from '../../../components/AssumedChip'

export function FrontGoalHint({ testId, backLabel }: {
  testId: string
  /** What the Back pill names after the jump (the front's own title). */
  backLabel: string
}) {
  const { goal, isError } = useReliabilityGoal()
  // A goal nobody set reads the site type's, marked as the tab's goal summary
  // marks it (UX 46: one form for both lines).
  const assumed = goal && goal.target_lole_h.value == null ? assumedLole(goal) : null
  const words = assumed != null ? `${assumed} h/yr`
    : goal ? goalWords(goal, 'target_lole_h') : isError ? 'could not be read' : '…'
  return (
    <p data-testid={testId} className="text-[10px] text-muted">
      Judged against the goal: allowed shortfall <span data-testid={`${testId}-value`}>{words}</span>
      {assumed != null && <>{' '}<AssumedChip source={ASSUMED_GOAL_SOURCE} testId={`${testId}-assumed`} /></>}
      {' · '}
      <button type="button" data-testid={`${testId}-change`} className="text-link underline underline-offset-2"
        onClick={() => openReliabilityGoalFrom(backLabel)}>Change it ›</button>
    </p>
  )
}
