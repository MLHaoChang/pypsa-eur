// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import { readStages, STAGES_UNREADABLE } from '../utils/stageGoal'

const WORDS: Record<string, string> = {
  pass: 'goal reached', fail: 'goal not reached', miss: 'goal not reached',
  inconclusive: 'not decided', not_confident: 'not decided',
}

/** A computed zero says so; a small value never rounds to one (UX (68)). */
const small = (v: number): boolean => v > 0 && v < 0.01
const hours = (v: number): string =>
  v === 0 ? '0 h/yr' : small(v) ? 'under 0.01 h/yr' : `${v.toFixed(2)} h/yr`
const bound = (v: number): string => small(v) ? 'under 0.01' : v.toFixed(2)
const range = ([low, high]: [number, number | null]): string =>
  high === null ? ` (above ${small(low) ? Number(low.toPrecision(2)) : low.toFixed(2)})` : ` [${bound(low)}–${bound(high)}]`

/** Every period of a staged plan against the goal, the worst one marked (E4-11). Nothing for a plan with one period. */
export function StageGoalList({ stages, worst, goal, note }: {
  /** As stored: a study from an imported project can hold anything. */
  stages: unknown; worst: unknown; goal: boolean
  /** Whose hours these are, on assumed failure data (`stagesNote`). */
  note?: string | null
}) {
  const read = readStages(stages, worst)
  if (!read) return <p data-testid="stage-goal-unreadable" className="basis-full text-[11px] text-warn">{STAGES_UNREADABLE}</p>
  if (!read.stages.length) return null
  return (
    <div className="basis-full">
    <ul data-testid="stage-goal-list" aria-label="Expected shortfall in each period"
      className="text-[11px] text-muted">
      {read.stages.map(s => (
        <li key={s.period} className={s === read.worst ? 'font-semibold' : undefined}>
          <span className="text-text">{s.period}</span>
          {` (${Number(s.years.toPrecision(3))} ${s.years === 1 ? 'year' : 'years'}): `}
          <span className="text-text">{hours(s.lole_h_per_year)}</span>
          {range(s.lole_ci_h_per_year)}
          {goal ? `, ${WORDS[s.verdict ?? ''] ?? 'not checked'}` : ''}
          {s === read.worst ? ' (worst)' : ''}
        </li>
      ))}
    </ul>
    {note && <p data-testid="stage-goal-note" className="text-[11px] text-muted">{note}</p>}
    </div>
  )
}
