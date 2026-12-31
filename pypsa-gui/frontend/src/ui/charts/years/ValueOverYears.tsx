// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ValueOverYearsProps } from '../../contracts'
import { ChartFrame } from '../frame/ChartFrame'

export function ValueOverYears({ label, unit, points, empty, error, onRetry, outOfDate }: ValueOverYearsProps) {
  return <ChartFrame title={label} summary={label} x={{ type: 'year', label: '' }} y={{ label: '', unit }}
    series={[{ id: 'used', label, points: points.map(({ year, value }) => ({ x: year, y: value })) }]}
    empty={empty} error={error} onRetry={onRetry} outOfDate={outOfDate} />
}
