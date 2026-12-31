import type { GoalMissedProps, NotDecidedProps } from '../contracts'
export function GoalMissed({ goal }: GoalMissedProps) { return <p>{goal}</p> }
export function NotDecided({ goal }: NotDecidedProps) { return <p className="text-passed">Passed {goal}</p> }
