// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { EnergyRow, EnergyYear } from './shape'

function sum(values: readonly (number | null | undefined)[]): number | null {
  let total = 0
  for (const value of values) {
    if (value == null || !Number.isFinite(value)) return null
    total += value
  }
  return Number.isFinite(total) ? total : null
}

export function energyFigures(energy: EnergyYear) {
  const flows = [...energy.sources, ...energy.uses]
  // The two lists specify direction. A negative magnitude or no readings is not a balance.
  if (flows.length === 0 || flows.some(flow => !Number.isFinite(flow.gwh) || flow.gwh < 0)) return null

  const sources = sum(energy.sources.map(flow => flow.gwh))
  const uses = sum(energy.uses.map(flow => flow.gwh))
  const clean = sum(energy.sources.filter(flow => flow.carbonFree).map(flow => flow.gwh))
  if (sources == null || uses == null || clean == null) return null

  const difference = sources - uses
  const share = sources > 0 ? clean / sources : null
  // Compare the difference against supply, allowing for arithmetic roundoff at the boundary.
  const tolerance = Math.abs(sources) * 0.005 + Number.EPSILON * Math.max(Math.abs(sources), Math.abs(uses))
  return { uses, share, difference, unaccounted: Math.abs(difference) > tolerance }
}

export function electricityTotal(loads: readonly EnergyRow[], years: readonly number[]): EnergyRow | null {
  const unit = loads[0]?.unit
  if (!unit || !/^(?:[kMG])?W$/.test(unit) || !loads.every(row => row.unit === unit)) return null
  return {
    id: 'electricity-total',
    label: '',
    unit,
    isNew: false,
    today: sum(loads.map(row => row.today)),
    byYear: Object.fromEntries(years.map(year => [year, sum(loads.map(row => row.byYear[year]))])),
    source: 'calculated',
  }
}
