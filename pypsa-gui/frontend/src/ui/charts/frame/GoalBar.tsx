// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { Check } from 'lucide-react'
import { chartWords, goalWords } from '../../../texts/parts/charts'
import { joinFigure } from '../../../utils/format'
import { StatusWord } from '../../StatusWord'
import type { GoalBarProps } from '../../contracts'
import { barScale, isValue, markInset, spanStyle, valueText } from './chartScale'

function contradicts(row: GoalBarProps['after'], goal: number | undefined, better: GoalBarProps['better']) {
  if (!better || !isValue(goal) || !isValue(row.value)) return false
  const meetsGoal = (value: number) => better === 'higher' ? value >= goal : value <= goal
  const figures = [row.value, ...(row.range ?? [])].filter(isValue)
  if (row.verdict === 'reached') return figures.some(value => !meetsGoal(value))
  if (row.verdict === 'notReached') return figures.some(meetsGoal)
  return false
}

export function GoalBar({ label, goal, before, after, better, outOfDate }: GoalBarProps) {
  const id = useId()
  const titleId = `${id}-title`
  const staleId = `${id}-stale`
  const goalValue = goal?.value
  const rows = before ? [before, after] : [after]
  const ranges = rows.map(row => row.range?.every(isValue) ? row.range : undefined)
  const position = barScale([...rows.map(row => row.value), ...ranges.flatMap(range => range ?? []), goalValue].filter(isValue))
  const line = isValue(goalValue) ? position(goalValue) : null
  const zero = position(0)

  return (
    <figure aria-labelledby={outOfDate ? `${titleId} ${staleId}` : titleId} className="grid gap-3 text-ui-small text-text">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span id={titleId} className="text-ui-h3 font-semibold">{label}</span>
        {goal && line !== null && <span className="flex items-center gap-2">
          <span aria-hidden className="h-ui-tag-x border-l-2 border-text" />{chartWords.goal} {goal.text}
        </span>}
      </figcaption>
      {outOfDate && <p id={staleId} className="flex flex-wrap items-baseline gap-2">
        <StatusWord kind="outOfDate" word={chartWords.outOfDate} /> <span>{outOfDate}</span>
      </p>}
      {rows.map((row, index) => {
        const conflict = contradicts(row, goalValue, better)
        const pass = row.verdict === 'reached' && !conflict && !outOfDate && line !== null && isValue(row.value)
        const range = ranges[index]
        const tone = pass ? 'passed' : conflict || outOfDate ? 'neutral' : row.verdict === 'notReached' ? 'failed' : 'neutral'
        return (
          <div key={index} data-conflict={conflict ? '' : undefined} className="grid gap-1">
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
              <span className="font-semibold">{row.label}</span>
              <div className="flex flex-wrap items-center gap-2">
                <span className="tabular-nums">{valueText(row.value, row.shown)}</span>
                {pass && <Check aria-hidden data-goal-tick className="size-4 text-passed" />}
                <StatusWord kind={tone} word={goalWords[row.verdict]} />
              </div>
            </div>
            {conflict && <p className="text-attention">{chartWords.conflict}</p>}
            <div aria-hidden className={`relative h-ui-tag-x rounded-ui ${isValue(row.value) ? 'bg-plain-tint' : ''}`}>
              {isValue(row.value) && (
                <>
                  <span data-goal-value data-goal-pass={pass ? '' : undefined}
                    className={`absolute inset-y-0 ${pass ? 'bg-passed' : 'bg-ink-600'}`}
                    style={spanStyle(zero, position(row.value))} />
                  {range && <span data-goal-range className="absolute inset-y-0 bg-chosen-tint border border-chosen"
                    style={spanStyle(position(range[0]), position(range[1]))} />}
                  <span className="absolute inset-y-0 border-l border-control" style={{ left: `${zero}%` }} />
                </>
              )}
              {line !== null && <span data-goal-line data-position={line}
                className="absolute inset-y-0 border-l-2 border-text" style={{ left: markInset(line) }} />}
            </div>
            {range && <p className="text-right tabular-nums text-ink-600">
              {joinFigure({ value: `${Math.min(...range)}–${Math.max(...range)}`, unit: row.shown.unit })}
            </p>}
          </div>
        )
      })}
    </figure>
  )
}
