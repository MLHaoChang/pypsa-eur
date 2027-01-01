// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { guidedLimits as words } from '../../../texts/pages/guidedLimits'
import { GuidedSettings, numberEntered } from './GuidedFields'
import type { GuidedLimitsData, StepActions, Value } from './shape'

type Props = StepActions & { data: GuidedLimitsData }

function validPowerFactor(text: string): boolean {
  const parts = text.split(/\s+to\s+/i).map(numberEntered)
  if (parts.length !== 2) return false
  const [low, high] = parts
  return low >= 0 && high <= 1 && low <= high
}

export function GuidedLimits({ data, ...actions }: Props) {
  const settings = [...data.main, ...data.more.flatMap(group => group.values)]

  function checkValue(setting: Value, next: string | null) {
    if (next === null) return
    if (setting.id === 'powerFactor' && !validPowerFactor(next)) return words.powerFactorRange
    if (setting.id !== 'lowestVoltage' && setting.id !== 'highestVoltage') return
    const editingLow = setting.id === 'lowestVoltage'
    const other = settings.find(value => value.id === (editingLow ? 'highestVoltage' : 'lowestVoltage'))?.value
    if (other == null) return
    const left = numberEntered(editingLow ? next : other)
    const right = numberEntered(editingLow ? other : next)
    if (Number.isFinite(left) && Number.isFinite(right) && left >= right) return words.voltageOrder
  }

  return (
    <GuidedSettings
      {...actions}
      title={words.title}
      subtitle={words.subtitle}
      label={words.settings}
      next={words.next}
      questions={words.questions}
      data={data}
      checkValue={checkValue}
    />
  )
}
