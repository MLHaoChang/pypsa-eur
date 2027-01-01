// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { guidedCo2 as words } from '../../../texts/pages/guidedCo2'
import { Chips } from '../../../ui/Choice'
import { GuidedField, GuidedSettings, numberEntered } from '../limits/GuidedFields'
import type { Value } from '../limits/shape'
import type { GuidedCo2Data, GuidedCo2Props } from './shape'

const goalOptions = [
  { id: 'none', label: words.noGoal },
  { id: 'share80', label: words.share80 },
  { id: 'share100', label: words.share100 },
  { id: 'tonnes', label: words.tonnes },
] as const

type GoalChoice = typeof goalOptions[number]['id']

function selectedGoal(data: GuidedCo2Data): GoalChoice | null {
  if (data.goal !== 'share') return data.goal
  const values = data.years.map(year => numberEntered(data.byYear[year] ?? ''))
  if (!values.length) return null
  if (values.every(value => value === 80)) return 'share80'
  if (values.every(value => value === 100)) return 'share100'
  return null
}

function checkMain(setting: Value, next: string | null) {
  if (next === null) return
  const number = numberEntered(next)
  if (setting.id === 'gridIntensity' && (!Number.isFinite(number) || number < 0)) return words.gridRange
  if (setting.id === 'gridCarbonFreeShare' && (!Number.isFinite(number) || number < 0 || number > 100)) return words.shareRange
}

export function GuidedCo2({ data, onGoal, onYear, ...actions }: GuidedCo2Props) {
  const share = data.goal === 'share'
  const title = share ? words.shareTitle : words.tonnesTitle
  const unit = share ? words.shareUnit : words.tonnesUnit
  const years = data.years.length ? data.years : [null]

  function chooseGoal(choice: GoalChoice) {
    if (data.viewOnly) return
    if (choice === 'share80' || choice === 'share100') onGoal('share', choice === 'share80' ? 80 : 100)
    else onGoal(choice)
  }

  function checkYear(_: Value, next: string | null) {
    if (next === null) return
    const number = numberEntered(next)
    if (!Number.isFinite(number) || number < 0 || (share && number > 100)) {
      return share ? words.shareRange : words.tonnesRange
    }
  }

  const goals = (
    <div className="space-y-3">
      <Chips<GoalChoice> label={words.goal} options={goalOptions} value={selectedGoal(data)} disabled={data.viewOnly} onChange={chooseGoal} />
      {data.goal !== 'none' && (
        <div role="group" aria-label={title} className="space-y-2">
          <p className="text-ui text-ink-600">{title}</p>
          <div className="grid gap-x-4 sm:grid-cols-2 xl:grid-cols-3">
            {years.map(year => (
              <GuidedField
                key={`${data.goal}-${year}`}
                setting={{
                  id: String(year),
                  label: year === null ? words.annual : String(year),
                  value: year === null ? null : data.byYear[year] ?? null,
                  input: { type: 'number' },
                  source: 'source',
                  unit,
                }}
                viewOnly={data.viewOnly}
                checkValue={checkYear}
                onChange={value => onYear(year, value)}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  )

  return (
    <GuidedSettings
      {...actions}
      title={words.title}
      label={words.settings}
      next={words.next}
      questions={words.questions}
      data={data}
      beforeFields={goals}
      checkValue={checkMain}
    />
  )
}
