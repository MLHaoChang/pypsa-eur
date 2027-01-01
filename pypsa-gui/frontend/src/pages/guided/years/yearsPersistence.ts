// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { SolverConfig } from '../../../api/types'
import { loadGrowthEdit, loadGrowthProblem, loadScalerEdit } from '../../modelHorizonModel'
import { changeYears, roundLoadDisplay, type LoadGroup, type YearsLoad } from './yearsLoad'

export type YearsConfig = Partial<Pick<SolverConfig, 'investment_periods' | 'multi_investment_periods'
  | 'load_scalers' | 'load_scalers_by_carrier' | 'load_scalers_derived'
  | 'load_growth_pct_per_year' | 'load_growth_base_year'>>
export type YearLoadSource = LoadGroup & {
  id: string
  solverKey: string | null
  base: number | null
  /** Display only. A null key marks the flat axis, a null value an unavailable peak. */
  hourly?: {
    today: number | null
    peaks?: ReadonlyMap<number | null, number | null>
  }
  active?: boolean
}
export type YearsData = {
  periods: number[]
  config: YearsConfig
  loads: readonly YearLoadSource[]
  yearWeights?: Readonly<Record<number, number>>
}
export type YearsRequest =
  | { kind: 'periods'; body: { periods: number[] } }
  | { kind: 'config'; body: YearsConfig }
  | { kind: 'unchanged' }
  | { kind: 'refused'; reason: 'overrideYears' | 'invalidYear' | 'sharedFactor' | 'lockedFactor' | 'unknownFactor' | 'invalidGrowth' }

function hasYearOverride(config: YearsConfig): boolean {
  return !!(config.multi_investment_periods && config.investment_periods?.length)
}

export function effectiveYears(data: YearsData): number[] {
  const periods = hasYearOverride(data.config) ? data.config.investment_periods ?? [] : data.periods
  return [...new Set(periods)].sort((left, right) => left - right)
}

function finite(value: number | undefined): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

export function effectiveFactor(config: YearsConfig, carrier: string, year: number): number {
  if (!config.multi_investment_periods) return 1
  return finite(config.load_scalers_by_carrier?.[carrier]?.[String(year)])
    ?? finite(config.load_scalers?.[String(year)]) ?? 1
}

export function loadTable(data: YearsData, locks: readonly string[]): YearsLoad {
  return roundLoadDisplay(rawLoadTable(data, locks))
}

export function rawLoadTable(data: YearsData, locks: readonly string[]): YearsLoad {
  const years = effectiveYears(data)
  return {
    years,
    rows: data.loads.map(({ id, energyType, unit, base, solverKey, active, hourly }) => {
      // The solver keeps these delivery carriers verbatim. Use their factors
      // for hourly display without making them eligible for edits here.
      const carrier = solverKey ?? (hourly && (energyType === 'nh3' || energyType === 'concentrate') ? energyType : null)
      return {
        id, energyType, unit, active, hourly: !!hourly, locked: locks.includes(id),
        today: hourly ? hourly.today : base,
        years: Object.fromEntries(years.map(year => {
          // Solver-only years expand a flat snapshot axis. A staged network
          // instead needs the actual values for each requested period.
          const peak = hourly?.peaks?.get(data.periods.length ? year : null)
          const amount = hourly ? peak ?? null : base
          const value = amount === null || carrier === null ? null : amount * effectiveFactor(data.config, carrier, year)
          const key = String(year)
          const assumed = carrier && data.config.multi_investment_periods
            && data.config.load_scalers_by_carrier?.[carrier]?.[key] == null
            && data.config.load_scalers?.[key] == null
            && data.config.load_growth_pct_per_year?.[carrier] == null
          return [year, value !== null && Number.isFinite(value)
            ? { value, ...(assumed ? { assumed: true as const } : {}) } : { value: null }]
        })),
      }
    }),
  }
}

export function planPeriods(data: YearsData, requested: readonly number[]): YearsRequest {
  const result = changeYears({ years: effectiveYears(data), rows: [] }, requested, true)
  if (!result.ok) return { kind: 'refused', reason: 'invalidYear' }
  if (result.table === result.previous) return { kind: 'unchanged' }
  if (hasYearOverride(data.config)) return { kind: 'refused', reason: 'overrideYears' }
  return { kind: 'periods', body: { periods: [...result.table.years] } }
}

export function carrierSources(data: YearsData, group: LoadGroup): YearLoadSource[] {
  const active = data.loads.filter(load => load.active !== false)
  const sources = active.filter(load => load.solverKey === group.energyType)
  if (!group.unit || active.some(load => load.solverKey === null)
    || sources.some(load => load.unit !== group.unit)) return []
  return sources
}

export function planAmount(
  data: YearsData, group: LoadGroup, year: number, amount: number, locks: readonly string[], rowId?: string,
): YearsRequest {
  if (!data.config.multi_investment_periods || !effectiveYears(data).includes(year)) {
    return { kind: 'refused', reason: 'unknownFactor' }
  }
  const sources = carrierSources(data, group)
  if (rowId !== undefined && (sources.length !== 1 || sources[0].id !== rowId)) {
    return { kind: 'refused', reason: 'sharedFactor' }
  }
  const amounts = sources.map(source => source.base)
  if (!sources.length || !amounts.every((value): value is number => value !== null && Number.isFinite(value) && value >= 0)) {
    return { kind: 'refused', reason: 'unknownFactor' }
  }
  const base = amounts.reduce((sum, value) => sum + value, 0)
  if (base === 0 && amount === 0) return { kind: 'unchanged' }
  const factor = amount / base
  if (!Number.isFinite(base) || !Number.isFinite(factor) || factor < 0) {
    return { kind: 'refused', reason: 'unknownFactor' }
  }
  if (factor === effectiveFactor(data.config, group.energyType, year)) return { kind: 'unchanged' }
  if (sources.some(source => locks.includes(source.id) && source.base !== 0)) {
    return { kind: 'refused', reason: 'lockedFactor' }
  }

  const carrier = group.energyType
  const body = loadScalerEdit(data.config, carrier, year, factor)
  const key = String(year)
  // Without an explicit 1, an older global value otherwise takes precedence.
  if (factor === 1 && (finite(data.config.load_scalers?.[key]) ?? 1) !== 1) {
    body.load_scalers_by_carrier[carrier] = { ...body.load_scalers_by_carrier[carrier], [key]: 1 }
  }
  return { kind: 'config', body }
}

export function planGrowth(data: YearsData, carrier: string, rate: number | null): YearsRequest {
  const years = effectiveYears(data)
  if (!data.config.multi_investment_periods || !years.length
    || !data.loads.some(load => load.solverKey === carrier)
    || data.loads.some(load => load.solverKey === null)) return { kind: 'refused', reason: 'unknownFactor' }

  const base = data.config.load_growth_base_year ?? years[0]
  if (rate !== null && (!Number.isSafeInteger(base) || loadGrowthProblem(rate, base, years))) {
    return { kind: 'refused', reason: 'invalidGrowth' }
  }
  if ((data.config.load_growth_pct_per_year?.[carrier] ?? null) === rate) return { kind: 'unchanged' }
  return { kind: 'config', body: loadGrowthEdit(data.config, carrier, rate, years) }
}
