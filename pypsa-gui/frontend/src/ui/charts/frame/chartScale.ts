// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { chartWords } from '../../../texts/parts/charts'
import { joinFigure } from '../../../utils/format'
import { safeMinMax } from '../../../utils/numeric'
import type { Axis, ShownValue } from '../../contracts'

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
  return fraction * 100
}

/** Bars share a domain containing the zero baseline and all their visible marks. */
export function barScale(values: number[]) {
  const { min, max } = safeMinMax([0, ...values])
  return (value: number) => min === max ? 0 : percentage(value, min, max)
}

export function valueText(value: number | null, shown: ShownValue) {
  if (shown.text !== null) return joinFigure({ value: shown.text, unit: shown.unit })
  if (isValue(value)) return joinFigure({ value: chartNumber(value), unit: shown.unit })
  return shown.missing === 'notEntered' ? chartWords.notEntered : chartWords.notCalculated
}

export function spanStyle(a: number, b: number) {
  return { left: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }
}

export function axisLabel({ label, unit }: Axis) {
  return unit ? `${label} (${unit})` : label
}

const grouped = new Intl.NumberFormat('en', { maximumSignificantDigits: 6 })
const exact = new Intl.NumberFormat('en', { maximumSignificantDigits: 21 })
const scientific = new Intl.NumberFormat('en', { notation: 'scientific', maximumSignificantDigits: 6 })

export function chartNumber(value: number) {
  const size = Math.abs(value)
  const formatted = size !== 0 && (size < 1e-4 || size >= 1e15) ? scientific.format(value) : grouped.format(value || 0)
  return formatted.replace(/^-/, '−')
}

/** Tabular values retain the precision of their source number. */
export function tableNumber(value: number) {
  return exact.format(value || 0).replace(/^-/, '−')
}
