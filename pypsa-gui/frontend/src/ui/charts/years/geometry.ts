// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ChartSeries, YearPoint } from '../../contracts'
import type { yearScale } from './scale'

type Sample = ChartSeries['points'][number]
type Scale = ReturnType<typeof yearScale>
type Form = 'line' | 'steps'

export function hasValue(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value)
}

/** SVG commands trace the supplied samples. A null starts a new subpath. */
export function curvePath(points: readonly Sample[], scale: Scale, form?: Form) {
  let previous = false
  return points.map(({ x, y }) => {
    if (!hasValue(y)) {
      previous = false
      return ''
    }
    const xAt = scale.toX(x)
    const yAt = scale.toY(y)
    const command = !previous ? `M${xAt} ${yAt}` : form === 'steps' ? `H${xAt}V${yAt}` : `L${xAt} ${yAt}`
    previous = true
    return command
  }).join('')
}

export function yearLines(points: readonly YearPoint[], scale: Scale, form?: Form) {
  const paths: { held: boolean; points: Sample[] }[] = []
  for (let i = 1; i < points.length; i++) {
    const previous = points[i - 1]
    const point = points[i]
    if (!hasValue(previous.value) || !hasValue(point.value)) continue
    const held = point.kind === 'heldConstant'
    const path = paths.at(-1)
    if (path?.held === held && path.points.at(-1)?.x === previous.year) {
      path.points.push({ x: point.year, y: point.value })
    } else {
      paths.push({ held, points: [{ x: previous.year, y: previous.value }, { x: point.year, y: point.value }] })
    }
  }
  return paths.map(({ held, points }) => ({ held, d: curvePath(points, scale, form) }))
}

export function rangeBand(points: readonly YearPoint[], scale: Scale, form?: Form) {
  let low: Sample[] = []
  let high: { x: number; y: number }[] = []
  const paths: string[] = []
  function close() {
    if (low.length > 1) {
      // Reversing a step edge must change Y before X to trace the same intervals.
      const upper = high.reverse().map(({ x, y }, index) => {
        if (!index) return `L${scale.toX(x)} ${scale.toY(y)}`
        return form === 'steps' ? `V${scale.toY(y)}H${scale.toX(x)}` : `L${scale.toX(x)} ${scale.toY(y)}`
      }).join('')
      paths.push(curvePath(low, scale, form) + upper + 'Z')
    }
    low = []
    high = []
  }
  for (const { year, low: lower, high: upper } of points) {
    if (hasValue(lower) && hasValue(upper)) {
      low.push({ x: year, y: lower })
      high.push({ x: year, y: upper })
    } else close()
  }
  close()
  return paths.join('')
}
