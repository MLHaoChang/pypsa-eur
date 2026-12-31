// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { CircleHelp, TriangleAlert } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { TextLink } from '../Button'
import { Shown } from '../Shown'
import { StatusWord } from '../StatusWord'
import type { GoalMissedProps, GoalStateProps, NotDecidedProps } from '../contracts'

function GoalState({ goal, value, range, worstYear, need, distance, onOpen, why }: GoalStateProps & { why?: string }) {
  const undecided = why !== undefined
  const label = undecided ? words.notDecided : words.goalMissed
  const sign = undecided ? <CircleHelp aria-hidden="true" className="size-4 shrink-0 text-ink-700" />
    : <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-failed" />
  const details = [[words.range, range], [words.worstYear, worstYear], [words.need, need]] as const
  return (
    <section className="grid gap-ui-field-x text-ui text-text">
      <div aria-label={label} className="grid gap-ui-tag-y wrap-anywhere" role="status">
        <div className="flex items-center gap-2">
          {sign}<StatusWord kind={undecided ? 'neutral' : 'failed'} word={label} />
        </div>
        {why && <p>{why}</p>}
        <dl className="grid gap-ui-tag-y">
          <div><dt className="font-semibold">{words.goal}</dt><dd>{goal}</dd></div>
          <div><dt className="font-semibold">{words.reached}</dt><dd><Shown {...value} /></dd></div>
          {details.map(([term, text]) => text && <div key={term}><dt className="font-semibold">{term}</dt><dd>{text}</dd></div>)}
        </dl>
        {distance && <p>{distance}</p>}
      </div>
      {onOpen && <div className="justify-self-start"><TextLink label={words.openResult} onClick={onOpen} /></div>}
    </section>
  )
}

export function GoalMissed(props: GoalMissedProps) {
  return <GoalState {...props} />
}

export function NotDecided(props: NotDecidedProps) {
  return <GoalState {...props} />
}
