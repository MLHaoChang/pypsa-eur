// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { SmallCurveProps } from '../../contracts'
import { curvePath, hasValue } from './geometry'
import { yearScale } from './scale'

export function MiniCurve({ label, values, form }: SmallCurveProps) {
  const finite = values.filter(hasValue)
  // ViewBox units describe the drawing. The rendered size uses the frame's control token.
  const scale = yearScale([0, values.length - 1], [Math.min(...finite), Math.max(...finite)], [3, 97], [3, 29])
  const points = values.map((y, x) => ({ x, y }))
  return (
    <svg role="img" aria-label={label} viewBox="0 0 100 32" className="h-ui-control max-w-full text-chosen">
      <path d={curvePath(points, scale, form)} fill="none" stroke="currentColor" strokeWidth={2} />
      {points.map(({ x, y }) => hasValue(y) && !hasValue(values[x - 1]) && !hasValue(values[x + 1])
        ? <circle key={x} cx={scale.toX(x)} cy={scale.toY(y)} r={2} fill="currentColor" /> : null)}
    </svg>
  )
}
