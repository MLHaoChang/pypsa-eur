// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import type { EhStage } from '../api/simulation'

const WORDS: Record<string, string> = {
  pass: 'goal reached', fail: 'goal missed', miss: 'goal missed',
  inconclusive: 'not decided', not_confident: 'not decided',
}

/** A computed zero says so; a small value never rounds to one (UX (68)). */
const hours = (v: number): string =>
  v === 0 ? '0 h/yr' : v < 0.01 ? 'under 0.01 h/yr' : `${v.toFixed(2)} h/yr`

/** Every period of a staged plan against the goal, the worst one marked (E4-11). Nothing for a plan with one period. */
export function StageGoalList({ stages, worst, goal }: {
  stages: EhStage[] | null | undefined; worst: string | null | undefined; goal: boolean
}) {
  if (!stages?.length) return null
  return (
    <ul data-testid="stage-goal-list" aria-label="Expected shortfall in each period"
      className="basis-full text-[11px] text-muted">
      {stages.map(s => (
        <li key={s.period} className={s.period === worst ? 'font-semibold' : undefined}>
          <span className="text-text">{s.period}</span>
          {` (${Number(s.years.toPrecision(3))} ${s.years === 1 ? 'year' : 'years'}): `}
          <span className="text-text">{hours(s.lole_h_per_year)}</span>
          {` [${s.lole_ci_h_per_year.map(v => v.toFixed(2)).join('–')}]`}
          {goal ? `, ${WORDS[s.verdict ?? ''] ?? 'not checked'}` : ''}
          {s.period === worst ? ' (worst)' : ''}
        </li>
      ))}
    </ul>
  )
}
