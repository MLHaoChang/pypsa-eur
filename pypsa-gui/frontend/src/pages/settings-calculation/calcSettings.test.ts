// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import {
  calculationSettingsPatch,
  planningWayChoices,
  planningWayValues,
  readPlanningWay,
  validateCalculationSettings,
  windowStrategies,
  type CalculationSettings,
} from './calcSettings'

const example: CalculationSettings = {
  solve_strategy: 'full',
  lf_aggregate_future: false,
  rolling_horizon: 144,
  rolling_overlap: 12,
  lf_k_periods: 4,
  mip_gap: 0.02,
  solver_name: 'highs',
}

describe('planning several years', () => {
  it.each([
    ['allYears', { solve_strategy: 'full', lf_aggregate_future: false }],
    ['stageByStage', { solve_strategy: 'myopic', lf_aggregate_future: false }],
    ['lookAhead', { solve_strategy: 'myopic', lf_aggregate_future: true }],
  ] as const)('round trips %s through the partial save body', (way, values) => {
    const draft = { ...example, ...planningWayValues(way) }
    expect(planningWayValues(way)).toEqual(values)
    expect(readPlanningWay(draft)).toEqual({ way })
    const patch = calculationSettingsPatch(example, draft)
    expect({ ...example, ...patch }).toEqual({ ...example, ...values })
    expect(calculationSettingsPatch(draft, draft)).toBeNull()
  })

  it('changes only the look-ahead flag when moving between stage-by-stage ways', () => {
    const baseline = { ...example, ...planningWayValues('stageByStage') }
    expect(calculationSettingsPatch(baseline, { ...baseline, ...planningWayValues('lookAhead') }))
      .toEqual({ lf_aggregate_future: true })
  })

  it.each([
    { solve_strategy: 'rolling', lf_aggregate_future: false },
    { solve_strategy: 'rolling', lf_aggregate_future: true },
    { solve_strategy: 'full', lf_aggregate_future: true },
    { solve_strategy: 'full', lf_aggregate_future: false, lf_time_base: 'monthly_linked', lf_linkage: true },
    { solve_strategy: 'myopic', lf_aggregate_future: true, lf_time_base: 'monthly_linked', lf_linkage: false },
    { solve_strategy: 'myopic', lf_aggregate_future: false, lf_time_base: 'monthly_linked' },
    { solve_strategy: 'example-old-strategy' },
  ])('keeps a stored combination when opening and saving an unrelated setting %j', legacy => {
    const baseline = Object.freeze({ ...example, ...legacy }) as CalculationSettings
    expect(readPlanningWay(baseline)).toEqual({
      way: 'asStored',
      strategy: baseline.solve_strategy,
      lookAhead: baseline.lf_aggregate_future,
      timeBase: baseline.lf_time_base,
      linked: baseline.lf_linkage,
    })
    expect(baseline).toEqual({ ...example, ...legacy })
    expect(calculationSettingsPatch(baseline, baseline)).toBeNull()
    const patch = calculationSettingsPatch(baseline, { ...baseline, transmission_losses: true })
    expect(patch).toEqual({ transmission_losses: true })
    expect({ ...baseline, ...patch }).toEqual({ ...example, ...legacy, transmission_losses: true })
  })

  it('offers years choices only across stages and hours in windows only with one year', () => {
    expect(planningWayChoices(0)).toEqual([])
    expect(planningWayChoices(1)).toEqual([])
    expect(planningWayChoices(2)).toEqual(['allYears', 'stageByStage', 'lookAhead'])
    expect(windowStrategies(0)).toEqual([])
    expect(windowStrategies(1)).toEqual(['full', 'rolling'])
    expect(windowStrategies(2)).toEqual([])
  })
})

it('only emits changed owned values and never writes own code, solver options or other screens', () => {
  const baseline = {
    ...example,
    extra_functionality_code: '# Example',
    solver_options: { threads: 2 },
    discount_rate: 0.05,
  }
  const draft = {
    ...baseline,
    mip_gap: 0,
    solver_options: {},
    extra_functionality_code: '',
    discount_rate: 0.04,
  }
  const patch = calculationSettingsPatch(baseline, draft)
  expect(patch).toEqual({ mip_gap: 0 })
  expect({ ...baseline, ...patch }).toEqual({ ...baseline, mip_gap: 0 })
  expect(calculationSettingsPatch(null, draft)).toBeNull()
  expect(calculationSettingsPatch(baseline, { solver_name: undefined })).toBeNull()
})

describe('field limits', () => {
  it.each([
    ['rolling_horizon', -1, 'positiveInteger'],
    ['rolling_overlap', -1, 'nonnegativeInteger'],
    ['rolling_horizon', 1.2, 'positiveInteger'],
    ['lf_k_periods', 0, 'positiveInteger'],
    ['lf_period_length_h', 0.5, 'positiveInteger'],
    ['mip_gap', -0.1, 'fraction'],
    ['mip_gap', 1.1, 'fraction'],
    ['mip_time_limit_s', -0.1, 'nonnegative'],
    ['user_objective_scale', 0, 'positive'],
    ['ac_pf_x_tol', Infinity, 'positive'],
    ['mip_gap', NaN, 'fraction'],
  ] as const)('refuses %s = %s at the field', (field, value, fault) => {
    const baseline = { ...example, solve_strategy: 'rolling' } as const
    expect(validateCalculationSettings(baseline, { ...baseline, [field]: value })[field]).toBe(fault)
    expect(calculationSettingsPatch(baseline, { ...baseline, [field]: value })).toBeNull()
  })

  it('tests overlap against the edited horizon and accepts zero overlap and gap', () => {
    const baseline = { ...example, solve_strategy: 'rolling' } as const
    expect(validateCalculationSettings(baseline, { ...baseline, rolling_horizon: 12 }))
      .toEqual({ rolling_horizon: 'longerThanOverlap' })
    expect(validateCalculationSettings(baseline, { ...baseline, rolling_overlap: 144 }))
      .toEqual({ rolling_overlap: 'shorterThanHorizon' })
    expect(validateCalculationSettings(baseline, { ...baseline, rolling_horizon: 1, rolling_overlap: 0, mip_gap: 0 }))
      .toEqual({})
  })

  it('lets a legacy invalid window survive an unrelated edit or turning off windows', () => {
    const baseline = { ...example, solve_strategy: 'rolling', rolling_horizon: 3 } as const
    expect(validateCalculationSettings(baseline, { ...baseline, transmission_losses: true })).toEqual({})
    expect(validateCalculationSettings(baseline, { ...baseline, solve_strategy: 'full' })).toEqual({})
    expect(validateCalculationSettings({ ...baseline, solve_strategy: 'full' }, baseline))
      .toEqual({ rolling_overlap: 'shorterThanHorizon' })
  })
})
