// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { effectiveYears, effectiveFactor, loadTable, planAmount, planGrowth, planPeriods, type YearsData } from './yearsPersistence'

import { yearTotals } from './yearsLoad'

const electrical = { energyType: 'electrical', unit: 'MW' }
const data: YearsData = {
  periods: [2030, 2035, 2040],
  config: {
    multi_investment_periods: true, load_scalers: { 2035: 1.25 },
    load_scalers_by_carrier: { electrical: { 2040: 1.5 }, hydrogen: { 2035: 1.2 } },
  },
  loads: [
    { id: 'Example IT', ...electrical, solverKey: 'electrical', base: 6 },
    { id: 'Example cooling', ...electrical, solverKey: 'electrical', base: 4 },
    { id: 'Example hydrogen', energyType: 'hydrogen', unit: 't/h', solverKey: 'hydrogen', base: 2 },
  ],
}

describe('years requests', () => {
  it('sends only normalized requested periods and respects an explicit solver override', () => {
    expect(planPeriods(data, [2035, 2030, 2035])).toEqual({ kind: 'periods', body: { periods: [2030, 2035] } })
    expect(planPeriods(data, data.periods)).toEqual({ kind: 'unchanged' })
    const overridden = { ...data, config: { ...data.config, investment_periods: [2045] } }
    expect(effectiveYears(overridden)).toEqual([2045])
    expect(planPeriods(overridden, [2030])).toEqual({ kind: 'refused', reason: 'overrideYears' })
  })

  it('reads per-carrier, legacy and unchanged factors in precedence order', () => {
    expect(effectiveFactor(data.config, 'hydrogen', 2035)).toBe(1.2)
    expect(effectiveFactor(data.config, 'electrical', 2035)).toBe(1.25)
    expect(effectiveFactor(data.config, 'electrical', 2030)).toBe(1)
    expect(effectiveFactor({ ...data.config, multi_investment_periods: false }, 'electrical', 2040)).toBe(1)
  })

  it('sets a representable whole-carrier total including explicit zero and one', () => {
    for (const [value, factor] of [[0, 0], [10, 1], [15, 1.5]]) {
      expect(planAmount(data, electrical, 2035, value, [])).toEqual({
        kind: 'config', body: {
          load_scalers_by_carrier: { electrical: { 2035: factor, 2040: 1.5 }, hydrogen: { 2035: 1.2 } },
        },
      })
    }
    expect(data.config.load_scalers_by_carrier?.electrical).toEqual({ 2040: 1.5 })
  })

  it('refuses unsafe, locked and independently unrepresentable edits', () => {
    expect(planAmount(data, electrical, 2035, 12, [], 'Example IT')).toEqual({ kind: 'refused', reason: 'sharedFactor' })
    expect(planAmount(data, electrical, 2035, 15, ['Example IT'])).toEqual({ kind: 'refused', reason: 'lockedFactor' })
    expect(planAmount(data, electrical, 2035, 12, [], 'Example typo')).toEqual({ kind: 'refused', reason: 'sharedFactor' })
    const unknown = { ...data, loads: [...data.loads, { ...data.loads[0], id: 'Unknown', solverKey: null }] }
    expect(planAmount(unknown, electrical, 2035, 15, [])).toEqual({ kind: 'refused', reason: 'unknownFactor' })
    const mixed = { ...data, loads: [...data.loads, { ...data.loads[0], id: 'Other unit', unit: 'kW' }] }
    expect(planAmount(mixed, electrical, 2035, 15, [])).toEqual({ kind: 'refused', reason: 'unknownFactor' })
    const noPeak = { ...data, loads: data.loads.map(load => load.id === 'Example IT' ? { ...load, base: null } : load) }
    expect(planAmount(noPeak, electrical, 2035, 15, [])).toEqual({ kind: 'refused', reason: 'unknownFactor' })
  })

  it('supports a single load in its carrier and writes a rate only to its supported carrier', () => {
    const hydrogen = { energyType: 'hydrogen', unit: 't/h' }
    expect(planAmount(data, hydrogen, 2035, 3, [], 'Example hydrogen')).toEqual({
      kind: 'config', body: { load_scalers_by_carrier: { electrical: { 2040: 1.5 }, hydrogen: { 2035: 1.5 } } },
    })
    expect(planGrowth(data, 'electrical', 2)).toEqual({
      kind: 'config', body: { load_growth_pct_per_year: { electrical: 2 }, load_growth_base_year: 2030 },
    })
    expect(planGrowth(data, 'electrical', -100)).toMatchObject({ kind: 'refused', reason: 'invalidGrowth' })
  })
})


it('round-trips a carrier total while its raw load shares stay in the persisted factor', () => {
  const tenLoads: YearsData = { ...data, loads: Array.from({ length: 10 }, (_, index) => ({
    id: `Example load ${index}`, ...electrical, solverKey: 'electrical', base: 1,
  })) }
  const request = planAmount(tenLoads, electrical, 2030, 0.6, [])
  expect(request).toMatchObject({ kind: 'config', body: { load_scalers_by_carrier: { electrical: { 2030: 0.06 } } } })
  if (request.kind !== 'config') throw new Error('Expected a carrier factor')
  const refreshed = loadTable({ ...tenLoads, config: { ...tenLoads.config, ...request.body } }, [])
  expect(refreshed.rows.map(row => row.years[2030].value)).toEqual([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0, 0, 0, 0])
  expect(yearTotals(refreshed, 2030)).toEqual([{ ...electrical, value: 0.6 }])
})
