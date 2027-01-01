// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { safeMinMax } from '../../../utils/numeric'
import type { SmallCurveProps } from '../../contracts'
import { percentage } from '../frame/chartScale'
import { overview } from './timeViews'

export function SmallCurve({ label, values, form }: SmallCurveProps) {
  const v = values.map(value => Number.isFinite(value) ? value : null)
  const points = overview({ v, t: values.map((_, index) => index) }, 60)
  const observed = v.filter((value): value is number => value !== null)
  const { min, max } = safeMinMax(observed)
  const x = (value: number) => percentage(value, 0, Math.max(1, values.length - 1))
  const y = (value: number) => 100 - percentage(value, min, max)
  let previous = false
  const path = points.map(point => {
    if (!point.band) { previous = false; return '' }
    const px = x(point.x)
    const py = y(point.band[1])
    const segment = previous && !point.gap ? form === 'steps' ? `H${px}V${py}` : `L${px},${py}` : `M${px},${py}`
    previous = !point.gap
    return segment
  }).join('')
  return <svg aria-label={label} role="img" viewBox="0 0 100 100" preserveAspectRatio="none" className="h-ui-row w-full overflow-visible">
    <path d={path} fill="none" stroke="var(--color-chosen)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    {points.filter(point => point.band).map(point => <path key={point.x} data-small-point data-small-peak={point.band![1]}
      d={`M${x(point.x)},${y(point.band![0])}V${y(point.band![1])}`} stroke="var(--color-chosen)"
      strokeWidth="2" strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}
  </svg>
}
