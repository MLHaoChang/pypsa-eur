/** E4-03: how long a time step is, and how a step with a shortfall counts. The
 *  server sends `clock` only when a step is not one hour (or the weights say
 *  otherwise), so an hourly study shows nothing. */
export interface StepClock {
  step_hours: number[]
  stores_weight_hours: number[]
  notes: string[]
}

/** Whether a part of a step can count, so that one whole step without supply is
 *  not the smallest shortfall a run can show. */
export const countsPartSteps = (clock: StepClock | null | undefined): boolean =>
  (clock?.step_hours ?? []).some((h) => h !== 1)

export function StepClockNote({ clock, testId }: {
  clock: StepClock | null | undefined
  testId: string
}) {
  if (!clock?.notes?.length) return null
  return <p className="text-[10px] text-muted" data-testid={testId}>{clock.notes.join(' ')}</p>
}
