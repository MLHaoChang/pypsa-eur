// SPDX-License-Identifier: MIT
import type { Entry, Figure } from '../api'
import type { YearSeries } from '../years/api'

export type ComparisonState = 'same' | 'different' | 'not comparable' | 'incomplete'

export interface ComparisonRow {
  label: string
  figures: readonly (Figure | null)[]
  state: ComparisonState
}

const packPart = (key?: string | null, technology?: string | null) =>
  (technology && key?.startsWith(`${technology}.`)
    ? key.slice(technology.length + 1)
    : key?.split('.').slice(1).join('.')) || undefined

const packLabels: Record<string, string> = {
  'investment.lifetime': 'Lifetime',
  'investment.overnight': 'Overnight cost',
  'investment.fom_share': 'Fixed operation and maintenance',
  'investment.vom': 'Variable operation and maintenance',
  'investment.efficiency': 'Efficiency',
  'stack.lifetime': 'Stack lifetime',
  'stack.overnight': 'Stack overnight cost',
  'bop.lifetime': 'Balance of plant lifetime',
  'bop.overnight': 'Balance of plant overnight cost',
  'power.lifetime': 'Power part lifetime',
  'power.overnight': 'Power part overnight cost',
  'energy.lifetime': 'Energy part lifetime',
  'energy.overnight': 'Energy part overnight cost',
}

export function hasSplitInvestment(entry?: Entry | null) {
  const parts = new Set(entry?.figures.map(figure => packPart(figure.pack_key, entry.pack_technology))
    .filter(part => part?.endsWith('.overnight')))
  return parts.size > 1 || [...parts].some(part => part !== 'investment.overnight')
}
const currencies = new Set((Intl as { supportedValuesOf?: (key: 'currency') => string[] })
  .supportedValuesOf?.('currency') ?? ['EUR', 'GBP', 'USD', 'CAD'])
const isMoneyUnit = (unit: string) => /[€£$]/.test(unit) || currencies.has(unit.split(/[\/\s]/, 1)[0])
const hasValue = (figure: Figure | null): figure is Figure & { value: number | string } =>
  !!figure && (typeof figure.value === 'string' || Number.isFinite(figure.value))
const knownYear = (year: unknown): year is number =>
  typeof year === 'number' && Number.isSafeInteger(year) && year > 0

function rowState(figures: readonly (Figure | null)[]): ComparisonState {
  const known = figures.filter(hasValue)
  if (!known.length || known.length !== figures.length) return 'incomplete'
  const [first] = known
  const year = first.money_year ?? null
  const money = isMoneyUnit(first.unit) || year != null
  if (known.some(figure => figure.unit !== first.unit || (figure.money_year ?? null) !== year)
    || (money && !knownYear(year))) return 'not comparable'

  const values = known.map(figure => figure.value)
  if (values.every((value): value is number => typeof value === 'number')) {
    const low = Math.min(...values)
    const high = Math.max(...values)
    const scale = Math.max(Math.abs(low), Math.abs(high))
    return scale === 0 || high / scale - low / scale <= 1e-9 ? 'same' : 'different'
  }
  return values.every(value => value === first.value) ? 'same' : 'different'
}

export function compareRows(entries: readonly (Entry | null | undefined)[]): ComparisonRow[] {
  const groups: { label: string; normal: string; part?: string; figures: (Figure | null)[] }[] = []
  entries.forEach((entry, index) => {
    if (!entry || entry.unreadable) return
    for (const figure of entry.figures) {
      const normal = figure.label.toLowerCase()
      const part = packPart(figure.pack_key, entry.pack_technology)
      const group = groups.find(candidate => candidate.figures[index] === null
        && (part && candidate.part ? candidate.part === part : candidate.normal === normal))
      if (group) {
        group.part ??= part
        group.figures[index] = figure
      } else {
        const figures: (Figure | null)[] = Array(entries.length).fill(null)
        figures[index] = figure
        groups.push({ label: (part && packLabels[part]) || figure.label, normal, part, figures })
      }
    }
  })
  return groups.map(({ label, figures }) => ({ label, figures, state: rowState(figures) }))
}

type Sample = { year: number; value: number }

function runs(series: YearSeries): Sample[][] {
  const points = new Map<number, number | null>()
  for (const { year, value } of series.points) {
    if (!Number.isSafeInteger(year)) continue
    const finite = value !== null && Number.isFinite(value) ? value : null
    // An ambiguous observation cannot serve as an interpolation anchor.
    points.set(year, points.has(year) && points.get(year) !== finite ? null : finite)
  }
  const segments: Sample[][] = []
  let segment: Sample[] = []
  for (const [year, value] of [...points].sort(([a], [b]) => a - b)) {
    if (value === null) {
      if (segment.length) segments.push(segment)
      segment = []
    } else {
      segment.push({ year, value })
    }
  }
  if (segment.length) segments.push(segment)
  return segments
}

export function comparableYears(a: YearSeries, b: YearSeries) {
  const key = (series: YearSeries) => series.id.startsWith('pack:') && series.id.split('.').length >= 3
    ? series.id.split('.').slice(-2).join('.') : undefined
  const aKey = key(a)
  const bKey = key(b)
  return (!aKey || !bKey || aKey === bKey)
    && a.quantity === b.quantity && a.unit === b.unit
    && knownYear(a.money_year) && a.money_year === b.money_year
    && (a.capacity_basis ?? null) === (b.capacity_basis ?? null)
}

function at(points: readonly Sample[], year: number) {
  const index = points.findIndex(point => point.year >= year)
  const right = points[index]
  if (right.year === year) return right.value
  const left = points[index - 1]
  const weight = (year - left.year) / (right.year - left.year)
  return left.value * (1 - weight) + right.value * weight
}

/** A strict crossing in the final continuous interval where both series are known. */
export function crossover(a: YearSeries, b: YearSeries): number | null {
  if (!comparableYears(a, b)) return null
  const secondRuns = runs(b)
  let overlap: { a: Sample[]; b: Sample[]; start: number; end: number } | undefined
  for (const first of runs(a)) {
    for (const second of secondRuns) {
      const start = Math.max(first[0].year, second[0].year)
      const end = Math.min(first[first.length - 1].year, second[second.length - 1].year)
      if (start <= end && (!overlap || end > overlap.end)) overlap = { a: first, b: second, start, end }
    }
  }
  if (!overlap || overlap.start === overlap.end) return null
  const { a: first, b: second, start, end } = overlap
  const difference = (year: number) => at(second, year) - at(first, year)
  if (difference(end) >= 0) return null

  const knots = [...new Set([start, end, ...[...first, ...second].map(point => point.year)
    .filter(year => year > start && year < end)])].sort((a, b) => a - b)
  const signs = knots.map(difference)
  if (!signs.some(value => value > 0)) return null
  const lastNonCheaper = signs.reduce((last, value, index) => value >= 0 ? index : last, -1)
  let left = knots[lastNonCheaper]
  let right = knots[lastNonCheaper + 1]
  // Between adjacent knots the difference is linear, so search for its first
  // strictly negative integer directly. An exact whole-year tie never counts.
  while (right - left > 1) {
    const year = left + Math.floor((right - left) / 2)
    if (difference(year) < 0) right = year
    else left = year
  }
  return right
}
