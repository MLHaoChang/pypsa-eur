// SPDX-License-Identifier: MIT
import type { YearPoint } from '../../../ui/contracts'
import { parseEnteredNumber } from '../../../utils/parseEnteredNumber'
import { libraryYearsText as w } from '../../../texts/pages/libraryYears'
import type { YearSeries } from './api'

export const ordered = <Point extends YearPoint>(points: readonly Point[]) => [...points].sort((a, b) => a.year - b.year)
export const distinctYears = (years: readonly number[]) => [...new Set(years)].sort((a, b) => a - b)
export const usesCurrency = (series: YearSeries) =>
  series.money_year != null || series.quantity === 'price' || series.quantity === 'investment' ||
  (series.quantity === 'upkeep' && !/^(?:share\b|%)/i.test(series.unit))

export function axisRefusal(main: YearSeries, other: YearSeries): string | undefined {
  if (main.unit !== other.unit) return w.wrongUnit
  if (main.money_year !== other.money_year) return w.wrongBasis
  if ((main.capacity_basis ?? null) !== (other.capacity_basis ?? null)) return w.wrongCapacityBasis
  if (usesCurrency(main) && main.money_year == null) return w.unknownBasis
}

export function heldProjection(points: readonly YearPoint[], years: readonly number[], today: number) {
  const earlier = points.filter(p => p.year < today)
  const last = [...earlier].reverse().find(p => p.value != null)
  if (!last) return undefined
  const held = distinctYears([today, ...years]).filter(year => year > last.year).map(year =>
    ({ year, value: last.value, kind: 'heldConstant' as const }))
  return { last, held, points: [...earlier.filter(p => p.year <= last.year), ...held] }
}

export interface OwnDraft {
  startYear: string
  startValue: string
  rate: string
  changes: Readonly<Record<number, number>>
  fault?: string
}

export function startDraft(source: readonly YearPoint[], stageYears: readonly number[], today: number): OwnDraft {
  const first = source.find(point => stageYears.includes(point.year) && point.value != null)
    ?? source.find(point => point.value != null)
  return {
    startYear: String(first?.year ?? stageYears[0] ?? today),
    startValue: first?.value == null ? '' : String(first.value), rate: '', changes: {},
  }
}

export function ownProjection(source: readonly YearPoint[], years: readonly number[], changes: OwnDraft['changes']): YearPoint[] {
  const initial = new Map(source.map(point => [point.year, point.value]))
  return distinctYears([...years, ...Object.keys(changes).map(Number)]).map(year => ({
    year, value: changes[year] ?? initial.get(year) ?? null, kind: 'yours',
  }))
}

export function applyAnnualRate(draft: OwnDraft, years: readonly number[]): OwnDraft {
  const year = Number(draft.startYear)
  if (!/^\d{1,4}$/.test(draft.startYear.trim()) || year < 1) return { ...draft, fault: w.yearBad }
  const start = parseEnteredNumber(draft.startValue)
  if (start.kind !== 'number') return { ...draft, fault: w.valueBad }
  const rate = parseEnteredNumber(draft.rate)
  if (rate.kind !== 'number' || rate.value <= -100) return { ...draft, fault: w.rateBad }

  const changes = { ...draft.changes, [year]: start.value }
  for (const target of years) {
    if (target <= year) continue
    const value = start.value * (1 + rate.value / 100) ** (target - year)
    if (!Number.isFinite(value)) return { ...draft, fault: w.growthBad }
    // Only local calculations are rounded, to remove floating-point representation noise.
    const clean = Number(value.toPrecision(12))
    changes[target] = Number.isFinite(clean) ? clean : value
  }
  return { ...draft, changes, fault: undefined }
}
