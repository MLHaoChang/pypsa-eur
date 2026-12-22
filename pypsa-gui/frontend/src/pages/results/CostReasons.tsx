/** Why some rows of a study table show no cost: each reason once, in the
 *  backend's own words (`services/adequacy/solve_basis.py` REASON_TEXT). */
export function CostReasons({ rows, testId }: {
  rows: readonly { cost_reason?: string | null }[]
  testId: string
}) {
  const reasons = [...new Set(rows.map(r => r.cost_reason).filter((r): r is string => !!r))]
  if (reasons.length === 0) return null
  return (
    <p className="text-[10px] text-warn" data-testid={testId}>
      {reasons.map(r => `Cost not established: ${r}.`).join(' ')}
    </p>
  )
}
