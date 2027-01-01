// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
type Span = readonly [number, number]
type Limits = { min?: number; max?: number }

export function yearScale([first, last]: Span, [min, max]: Span, [left, right]: Span, [top, bottom]: Span) {
  return {
    toX: (year: number) => first === last ? (left + right) / 2 : left + (year - first) / (last - first) * (right - left),
    toY: (value: number) => max === min ? (top + bottom) / 2 : bottom - (value - min) / (max - min) * (bottom - top),
    fromY: (pixel: number) => min + (bottom - pixel) / (bottom - top) * (max - min),
  }
}

function decimals(value: number) {
  const [digits, exponent = '0'] = String(value).split('e')
  return Math.max(0, (digits.split('.')[1]?.length ?? 0) - Number(exponent))
}

function rounded(value: number, precision: number) {
  return Number(value.toFixed(Math.min(100, precision))) || 0
}

export function snap(value: number, step: number) {
  const increments = value / step
  return rounded(Math.round(increments + Number.EPSILON) * step, decimals(step))
}

export function clampToLimits(value: number, limits?: Limits) {
  return Math.min(limits?.max ?? Infinity, Math.max(limits?.min ?? -Infinity, value))
}

export function nudge(value: number, key: 'ArrowUp' | 'ArrowDown', step: number, shift = false) {
  const delta = step * (shift ? 10 : 1) * (key === 'ArrowUp' ? 1 : -1)
  return rounded(value + delta, Math.max(decimals(value), decimals(step)))
}

/** A hundred edits fit between neighbouring ticks; strip binary subtraction noise. */
export function yearEditStep(ticks: readonly number[]) {
  const distance = ticks[1] - ticks[0]
  if (!Number.isFinite(distance) || distance <= 0) return 1
  return Number((distance / 100).toPrecision(12)) || distance
}
