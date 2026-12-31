// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { chartWords } from '../../../texts/parts/charts'
import { joinFigure } from '../../../utils/format'
import { safeMinMax } from '../../../utils/numeric'
import type { Axis, ChartFrameProps, ShownValue } from '../../contracts'

export function isValue(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value)
}

/** A percent on a linear axis; scale the operands first if their difference overflows. */
export function percentage(value: number, min: number, max: number): number {
  if (max === min) return 50
  const span = max - min
  const fraction = Number.isFinite(span)
    ? (value - min) / span
    : (value / 2 - min / 2) / (max / 2 - min / 2)
  return Math.max(0, Math.min(100, fraction * 100))
}

/** Bars share a domain containing the zero baseline and all their visible marks. */
export function barScale(values: number[]) {
  const { min, max } = safeMinMax([0, ...values])
  return (value: number) => min === max ? 0 : percentage(value, min, max)
}

export function valueText(value: number | null, shown: ShownValue) {
  if (!isValue(value)) return shown.missing === 'notEntered' ? chartWords.notEntered : chartWords.notCalculated
  return joinFigure({ value: value === 0 ? '0' : shown.text ?? String(value), unit: shown.unit })
}

/** Percentage point lengths are data, while the minimum inset is the spacing token. */
export function markInset(position: number) {
  return `clamp(calc(var(--spacing) / 2), ${position}%, calc(100% - var(--spacing)))`
}

export function spanStyle(a: number, b: number) {
  return { left: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }
}

export function axisLabel({ label, unit }: Axis) {
  return unit ? `${label} (${unit})` : label
}

export function xLabel(type: ChartFrameProps['x']['type'], value: number) {
  if (type !== 'time') return String(value)
  const time = new Date(value)
  return Number.isFinite(time.getTime()) ? time.toISOString() : String(value)
}
