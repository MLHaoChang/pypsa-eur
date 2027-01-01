// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
export type LoadGroup = { energyType: string; unit: string }
export type LoadCell = { value: number | null; assumed?: true }
export type LoadRow = LoadGroup & {
  id: string
  active?: boolean
  hourly?: boolean
  locked: boolean
  today: number | null
  years: Readonly<Record<number, LoadCell>>
}
export type YearsLoad = { years: readonly number[]; rows: readonly LoadRow[] }
type RemovedLoad = { year: number; rowId: string; value: number | null }
type Refusal = 'invalidYear' | 'lastYear' | 'confirmRemoval' | 'allLocked' | 'belowLocked'
  | 'missingLoad' | 'invalidLoad' | 'lockedRow' | 'unknownRow'

export type YearsLoadEdit =
  | { ok: true; table: YearsLoad; previous: YearsLoad }
  | { ok: false; table: YearsLoad; reason: Refusal; removed?: readonly RemovedLoad[] }

const TENTHS = 10

function inTenths(value: number): number {
  return Math.round(value * TENTHS)
}

function validLoad(value: number): boolean {
  return value >= 0 && Number.isSafeInteger(inTenths(value))
}

function sameGroup(row: LoadGroup, group: LoadGroup): boolean {
  return row.energyType === group.energyType && row.unit === group.unit
}

function success(previous: YearsLoad, table: YearsLoad): YearsLoadEdit {
  return { ok: true, table, previous }
}

function refuse(table: YearsLoad, reason: Refusal): YearsLoadEdit {
  return { ok: false, table, reason }
}

function amount(row: LoadRow, year: number | null): number | null {
  return year === null ? row.today : row.years[year]?.value ?? null
}

export function changeYears(table: YearsLoad, requested: readonly number[], confirmed = false): YearsLoadEdit {
  if (!requested.length) return refuse(table, 'lastYear')
  if (requested.some(year => !Number.isSafeInteger(year)
    || ((year < 1900 || year > 2200) && !table.years.includes(year)))) return refuse(table, 'invalidYear')
  const years = [...new Set(requested)].sort((left, right) => left - right)
  if (years.length === table.years.length && years.every((year, index) => year === table.years[index])) {
    return success(table, table)
  }

  const retained = new Set(years)
  const removed: RemovedLoad[] = []
  for (const year of table.years) {
    if (retained.has(year)) continue
    for (const row of table.rows) {
      if (row.active === false) continue
      const value = amount(row, year)
      if (value !== null || row.hourly) removed.push({ year, rowId: row.id, value })
    }
  }
  if (removed.length && !confirmed) return { ok: false, table, reason: 'confirmRemoval', removed }

  const previousYears = [...table.years].sort((left, right) => right - left)
  const firstYear = previousYears[previousYears.length - 1]
  const sources = new Set(previousYears)
  const rows = table.rows.map(row => ({
    ...row,
    years: Object.fromEntries(years.map(year => {
      if (sources.has(year)) return [year, row.years[year] ?? { value: null }]
      const source = previousYears.find(previous => previous < year) ?? firstYear
      const value = source === undefined ? row.today : amount(row, source)
      return [year, value === null ? { value } : { value, assumed: true as const }]
    })),
  }))
  return success(table, { years, rows })
}

export function yearTotals(table: YearsLoad, year: number | null): (LoadGroup & { value: number | null; hourly?: number })[] {
  const groups = new Map<string, LoadGroup & { tenths: number | null; hourly: number }>()
  for (const { energyType, unit, ...row } of table.rows) {
    if (row.active === false) continue
    const key = JSON.stringify([energyType, unit])
    const prior = groups.get(key)
    const value = year === null ? row.today : row.years[year]?.value ?? null
    const sum = prior?.tenths === null || value === null ? null : (prior?.tenths ?? 0) + inTenths(value)
    groups.set(key, { energyType, unit, tenths: sum !== null && Number.isSafeInteger(sum) ? sum : null,
      hourly: (prior?.hourly ?? 0) + Number(row.hourly === true) })
  }
  return [...groups.values()].map(({ energyType, unit, tenths, hourly }) => ({
    energyType, unit, value: tenths === null ? null : tenths / TENTHS,
    ...(hourly ? { hourly } : {}),
  }))
}

export function editLoad(table: YearsLoad, rowId: string, year: number, value: number | null): YearsLoadEdit {
  if (!table.years.includes(year)) return refuse(table, 'invalidYear')
  if (value !== null && !validLoad(value)) return refuse(table, 'invalidLoad')
  const row = table.rows.find(candidate => candidate.id === rowId)
  if (!row || row.active === false) return refuse(table, 'unknownRow')
  if (row.locked) return refuse(table, 'lockedRow')
  if (row.years[year]?.value === value && !row.years[year].assumed) return success(table, table)
  const rows = table.rows.map(candidate => candidate === row
    ? { ...row, years: { ...row.years, [year]: { value } } }
    : candidate)
  return success(table, { ...table, rows })
}

function shares(rows: readonly LoadRow[], years: readonly number[], year: number): number[] {
  const closest = [...years].sort((left, right) => Math.abs(left - year) - Math.abs(right - year) || left - right)
  for (const source of closest) {
    const values = rows.map(row => amount(row, source))
    if (values.every((value): value is number => value !== null && validLoad(value)) && values.some(value => value > 0)) {
      return values
    }
  }
  return rows.map(() => 1)
}

function decimalShares(weights: readonly number[]) {
  // Use one decimal scale for exact totals and fractional remainders.
  const decimals = weights.map(weight => {
    const [coefficient, exponent = '0'] = weight.toString().split('e')
    const [whole, fraction = ''] = coefficient.split('.')
    return { digits: BigInt(whole + fraction), power: Number(exponent) - fraction.length }
  })
  const scale = decimals.reduce((least, decimal) => Math.min(least, decimal.power), 0)
  const shares = decimals.map(({ digits, power }) => digits * 10n ** BigInt(power - scale))
  return { shares, sum: shares.reduce((acc, share) => acc + share, 0n), scale }
}

function splitTenths(total: number, weights: readonly number[], { shares, sum } = decimalShares(weights)): number[] {
  // Independent rounding can overspend the total and make a small row negative.
  const allocations = shares.map((share, index) => {
    const scaled = BigInt(total) * share
    return { index, value: Number(scaled / sum), remainder: scaled % sum }
  })
  const remaining = total - allocations.reduce((used, allocation) => used + allocation.value, 0)
  allocations.sort((left, right) => {
    if (left.remainder !== right.remainder) return left.remainder > right.remainder ? -1 : 1
    return weights[right.index] - weights[left.index] || left.index - right.index
  })
  const quantities = Array<number>(weights.length)
  allocations.forEach(({ index, value }, rank) => {
    quantities[index] = (value + Number(rank < remaining)) / TENTHS
  })
  return quantities
}

/** Project a carrier's known quantities to display precision without writing
 * those rounded rows back as independent solver inputs. */
export function roundLoadDisplay(table: YearsLoad): YearsLoad {
  const rows = table.rows.map(row => ({ ...row, years: { ...row.years } }))
  const groups = new Map<string, typeof rows>()
  for (const row of rows) {
    if (row.active === false) continue
    const key = JSON.stringify([row.energyType, row.unit])
    const group = groups.get(key)
    if (group) group.push(row)
    else groups.set(key, [row])
  }
  for (const group of groups.values()) {
    for (const year of [null, ...table.years]) {
      const values = group.map(row => amount(row, year))
      if (!values.every((value): value is number => value !== null && validLoad(value))) continue
      const exact = decimalShares(values)
      const divisor = 10n ** BigInt(-exact.scale)
      const doubled = 2n * exact.sum * BigInt(TENTHS)
      const tenths = Number((doubled + divisor) / (2n * divisor))
      if (!Number.isSafeInteger(tenths)) continue
      const rounded = tenths === 0 ? values.map(() => 0) : splitTenths(tenths, values, exact)
      group.forEach((row, index) => {
        const value = rounded[index]
        if (year === null) row.today = value
        else row.years[year] = { ...row.years[year], value }
      })
    }
  }
  return { ...table, rows }
}

export function editTotal(table: YearsLoad, group: LoadGroup, year: number, total: number): YearsLoadEdit {
  if (!table.years.includes(year)) return refuse(table, 'invalidYear')
  if (!validLoad(total)) return refuse(table, 'invalidLoad')
  const selected = table.rows.filter(row => row.active !== false && sameGroup(row, group))
  if (!selected.length) return refuse(table, 'unknownRow')
  const editable = selected.filter(row => !row.locked)
  if (!editable.length) return refuse(table, 'allLocked')
  const values = selected.map(row => amount(row, year))
  if (!values.every((value): value is number => value !== null && validLoad(value))) {
    return refuse(table, 'missingLoad')
  }
  const locked = selected.reduce((tenths, row, index) => tenths + (row.locked ? inTenths(values[index]) : 0), 0)
  const remaining = inTenths(total) - locked
  if (remaining < 0) return refuse(table, 'belowLocked')
  if (values.reduce((sum, value) => sum + inTenths(value), 0) === inTenths(total)) {
    return success(table, table)
  }

  const split = splitTenths(remaining, shares(editable, table.years, year))
  const updated = new Map(editable.map((row, index) => [row, split[index]]))
  const rows = table.rows.map(row => {
    const value = updated.get(row)
    return value === undefined ? row : { ...row, years: { ...row.years, [year]: { value } } }
  })
  return success(table, { ...table, rows })
}

export function undoYearsLoadEdit(edit: YearsLoadEdit): YearsLoad {
  return edit.ok ? edit.previous : edit.table
}
