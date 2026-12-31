// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { SolverConfig } from '../../api/types'

export type PlanningWay = 'allYears' | 'stageByStage' | 'lookAhead'
type Strategy = SolverConfig['solve_strategy']

// Only these keys belong to the page. A partial PUT preserves everything else,
// including power-user solver options and scripts, on the server.
const editableKeys = [
  'solve_strategy', 'lf_aggregate_future', 'solver_name', 'transmission_losses',
  'rolling_horizon', 'rolling_overlap', 'lf_k_periods', 'lf_period_length_h',
  'lf_cluster_method', 'lf_include_extreme', 'mip_gap', 'mip_time_limit_s',
  'user_objective_scale', 'auto_objective_scale', 'presolve_enabled', 'ac_pf_x_tol',
  'ac_pf_slack_bus',
] as const satisfies readonly (keyof SolverConfig)[]
export type CalculationField = (typeof editableKeys)[number]
export type CalculationSettingsChange = Partial<Pick<SolverConfig, CalculationField>>

export type CalculationSettings = Omit<CalculationSettingsChange, 'solve_strategy'> & {
  solve_strategy?: string
  // Stored fields from SolverConfigSchema that the current frontend type omits.
  lf_time_base?: string
  lf_linkage?: boolean
}

type StoredWay = {
  way: 'asStored'
  strategy: string | undefined
  lookAhead: boolean | undefined
  timeBase: string | undefined
  linked: boolean | undefined
}

type NumberLimit = 'positiveInteger' | 'nonnegativeInteger' | 'positive' | 'nonnegative' | 'fraction'
type FieldFault = NumberLimit | 'shorterThanHorizon' | 'longerThanOverlap'

export function readPlanningWay(config: CalculationSettings): { way: PlanningWay } | StoredWay {
  const { solve_strategy: strategy, lf_aggregate_future: lookAhead, lf_time_base: timeBase, lf_linkage: linked } = config
  if (timeBase === undefined || timeBase === 'clustered') {
    if (strategy === 'full' && !lookAhead) return { way: 'allYears' }
    if (strategy === 'myopic') return { way: lookAhead ? 'lookAhead' : 'stageByStage' }
  }
  return { way: 'asStored', strategy, lookAhead, timeBase, linked }
}

export function planningWayValues(way: PlanningWay) {
  return {
    solve_strategy: way === 'allYears' ? 'full' : 'myopic',
    lf_aggregate_future: way === 'lookAhead',
  } satisfies Pick<SolverConfig, 'solve_strategy' | 'lf_aggregate_future'>
}

export function planningWayChoices(stageCount: number): readonly PlanningWay[] {
  return stageCount > 1 ? ['allYears', 'stageByStage', 'lookAhead'] : []
}

export function windowStrategies(stageCount: number): readonly Extract<Strategy, 'full' | 'rolling'>[] {
  return stageCount === 1 ? ['full', 'rolling'] : []
}

export function calculationSettingsPatch(
  baseline: CalculationSettings | null, draft: CalculationSettings,
): CalculationSettingsChange | null {
  if (!baseline || Object.keys(validateCalculationSettings(baseline, draft)).length) return null
  const entries = editableKeys.flatMap(key => {
    const value = draft[key]
    if (value === undefined || value === baseline[key]) return []
    // The server's read type admits old strategies. Only explicit choices
    // offered by this page may become a strategy change.
    if (key === 'solve_strategy' && value !== 'full' && value !== 'myopic' && value !== 'rolling') return []
    return [[key, value] as const]
  })
  return entries.length ? Object.fromEntries(entries) as CalculationSettingsChange : null
}

// Integer/float inputs mirror SolverConfigSchema's types. The rolling bounds
// are enforced by the PUT's rolling_window_problems. The remaining bounds
// preserve the existing solver controls' supported domain.
const numberLimits = [
  ['rolling_horizon', 'positiveInteger'],
  ['rolling_overlap', 'nonnegativeInteger'],
  ['lf_k_periods', 'positiveInteger'],
  ['lf_period_length_h', 'positiveInteger'],
  ['mip_gap', 'fraction'],
  ['mip_time_limit_s', 'nonnegative'],
  ['user_objective_scale', 'positive'],
  ['ac_pf_x_tol', 'positive'],
] as const

const withinLimit: Record<NumberLimit, (value: number) => boolean> = {
  positiveInteger: value => Number.isSafeInteger(value) && value >= 1,
  nonnegativeInteger: value => Number.isSafeInteger(value) && value >= 0,
  positive: value => value > 0,
  nonnegative: value => value >= 0,
  fraction: value => value >= 0 && value <= 1,
}

export function validateCalculationSettings(
  baseline: CalculationSettings, draft: CalculationSettings,
): Partial<Record<CalculationField, FieldFault>> {
  const faults: Partial<Record<CalculationField, FieldFault>> = {}
  for (const [key, limit] of numberLimits) {
    const value = draft[key]
    if (value !== undefined && value !== baseline[key] && (!Number.isFinite(value) || !withinLimit[limit](value))) {
      faults[key] = limit
    }
  }
  const { solve_strategy: strategy, rolling_horizon: horizon, rolling_overlap: overlap } = draft
  const horizonChanged = horizon !== baseline.rolling_horizon
  const overlapChanged = overlap !== baseline.rolling_overlap
  if (strategy === 'rolling' && (strategy !== baseline.solve_strategy || horizonChanged || overlapChanged)) {
    if (horizon !== undefined && !withinLimit.positiveInteger(horizon)) faults.rolling_horizon = 'positiveInteger'
    if (overlap !== undefined && !withinLimit.nonnegativeInteger(overlap)) faults.rolling_overlap = 'nonnegativeInteger'
    if (!faults.rolling_horizon && !faults.rolling_overlap && horizon !== undefined && overlap !== undefined && overlap >= horizon) {
      if (horizonChanged && !overlapChanged) faults.rolling_horizon = 'longerThanOverlap'
      else faults.rolling_overlap = 'shorterThanHorizon'
    }
  }
  return faults
}
