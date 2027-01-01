// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import {
  changeYears, editLoad, editTotal, roundLoadDisplay, undoYearsLoadEdit, yearTotals,
  type LoadRow, type YearsLoad, type YearsLoadEdit,
} from './yearsLoad'

const electrical = { energyType: 'electrical', unit: 'MW' }

function row(id: string, value: number | null, overrides: Partial<LoadRow> = {}): LoadRow {
  return { id, ...electrical, locked: false, today: value, years: { 2030: { value } }, ...overrides }
}

function applied(result: YearsLoadEdit): YearsLoad {
  expect(result.ok).toBe(true)
  if (!result.ok) throw new Error(result.reason)
  return result.table
}

describe('planned years', () => {
  const table: YearsLoad = { years: [2030, 2040], rows: [
    row('Example plant', 0, { years: { 2030: { value: 0 }, 2040: { value: 18 } } }),
    row('Example unmeasured load', null),
  ] }

  it('sorts and deduplicates years, retaining exact existing values and marking suggestions', () => {
    const next = applied(changeYears(table, [2040, 2030, 2035, 2035]))
    expect(next.years).toEqual([2030, 2035, 2040])
    expect(next.rows[0].years).toEqual({ 2030: { value: 0 }, 2035: { value: 0, assumed: true }, 2040: { value: 18 } })
    expect(next.rows[1].years[2035]).toEqual({ value: null })
  })

  it.each([2030.5, NaN, Infinity, 1899, 2201])('refuses a non-calendar year %s', year => {
    expect(changeYears(table, [2030, year])).toMatchObject({ ok: false, reason: 'invalidYear', table })
  })

  it('preserves a year an older saved project already has outside the entry range', () => {
    const existing: YearsLoad = { years: [1880], rows: [] }
    expect(applied(changeYears(existing, [1880, 1900])).years).toEqual([1880, 1900])
  })

  it('lists affected entries, including an explicit zero, before a year can be removed', () => {
    const result = changeYears(table, [2040])
    expect(result).toEqual({
      ok: false, reason: 'confirmRemoval', table,
      removed: [{ year: 2030, rowId: 'Example plant', value: 0 }],
    })
    const confirmed = changeYears(table, [2040], true)
    const remaining = applied(confirmed)
    expect(remaining.rows[0].years).toEqual({ 2040: { value: 18 } })
    expect(undoYearsLoadEdit(confirmed)).toBe(table)
  })

  it('refuses removal of the final planning year', () => {
    const one = applied(changeYears(table, [2030], true))
    expect(changeYears(one, [])).toMatchObject({ ok: false, reason: 'lastYear', table: one })
  })
})

describe('load rows and totals', () => {
  it('groups by both energy type and unit; a missing amount stays missing', () => {
    const table: YearsLoad = { years: [2030], rows: [
      row('Example electrical base', 10), row('Example electrical zero', 0),
      row('Example heat', 8, { energyType: 'heat' }),
      row('Example electrical unknown', null, { unit: 'kW' }),
      row('Example methanol', 3, { energyType: 'methanol', unit: 't a day' }),
    ] }
    expect(yearTotals(table, 2030)).toEqual([
      { ...electrical, value: 10 },
      { energyType: 'heat', unit: 'MW', value: 8 },
      { ...electrical, unit: 'kW', value: null },
      { energyType: 'methanol', unit: 't a day', value: 3 },
    ])
    expect(yearTotals(table, null)).toEqual(yearTotals(table, 2030))
  })

  it('redistributes only unlocked shares of the chosen group', () => {
    const table: YearsLoad = { years: [2030], rows: [
      row('Example locked', 3, { locked: true }), row('Example cooling', 1),
      row('Example IT', 2), row('Example hydrogen', 70, { energyType: 'hydrogen' }),
    ] }
    const result = editTotal(table, electrical, 2030, 10)
    const next = applied(result)
    expect(next.rows.map(line => line.years[2030]?.value)).toEqual([3, 2.3, 4.7, 70])
    expect(next.rows[0]).toBe(table.rows[0])
    expect(next.rows[3]).toBe(table.rows[3])
    expect(yearTotals(next, 2030)[0]?.value).toBe(10)
    expect(undoYearsLoadEdit(result)).toBe(table)
  })

  it('refuses all locked, a target below locked load, and missing shares without changing inputs', () => {
    const locked: YearsLoad = { years: [2030], rows: [row('Example locked', 3, { locked: true })] }
    expect(editTotal(locked, electrical, 2030, 3)).toMatchObject({ ok: false, reason: 'allLocked', table: locked })
    const mixed = { ...locked, rows: [...locked.rows, row('Example free', 2)] }
    expect(editTotal(mixed, electrical, 2030, 2)).toMatchObject({ ok: false, reason: 'belowLocked', table: mixed })
    const missing = { ...mixed, rows: [...mixed.rows, row('Example missing', null)] }
    expect(editTotal(missing, electrical, 2030, 7)).toMatchObject({ ok: false, reason: 'missingLoad', table: missing })
  })

  it('recalculates the total after one row edit and distinguishes blank from typed zero', () => {
    const table: YearsLoad = { years: [2030], rows: [row('Example IT', 2), row('Example cooling', 3)] }
    const zero = applied(editLoad(table, 'Example IT', 2030, 0))
    expect(zero.rows[0].years[2030]).toEqual({ value: 0 })
    expect(yearTotals(zero, 2030)[0]?.value).toBe(3)
    const blank = applied(editLoad(zero, 'Example IT', 2030, null))
    expect(blank.rows[0].years[2030]).toEqual({ value: null })
    expect(yearTotals(blank, 2030)[0]?.value).toBeNull()
    expect(editLoad(table, 'Example IT', 2030, -1)).toMatchObject({ ok: false, reason: 'invalidLoad', table })
  })

  it('uses nearby shares for a zero column and equal shares if none exist', () => {
    const table: YearsLoad = { years: [2030, 2040], rows: [
      row('Example IT', 0, { years: { 2030: { value: 0 }, 2040: { value: 8 } } }),
      row('Example cooling', 0, { years: { 2030: { value: 0 }, 2040: { value: 2 } } }),
    ] }
    expect(applied(editTotal(table, electrical, 2030, 10)).rows.map(line => line.years[2030]?.value)).toEqual([8, 2])
    const allZero: YearsLoad = { years: [2030], rows: [row('Example A', 0), row('Example B', 0)] }
    expect(applied(editTotal(allZero, electrical, 2030, 0.3)).rows.map(line => line.years[2030]?.value)).toEqual([0.2, 0.1])
  })

  it('never creates a negative rounded row on many small shares', () => {
    const table: YearsLoad = { years: [2030], rows: Array.from({ length: 10 }, (_, i) => row(`Example ${i}`, 1)) }
    const next = applied(editTotal(table, electrical, 2030, 0.6))
    expect(next.rows.map(line => line.years[2030]?.value)).toEqual([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0, 0, 0, 0])
    expect(yearTotals(next, 2030)[0]?.value).toBe(0.6)
  })

  it('keeps the displayed sum and locked rows for a reproducible range of random weights', () => {
    let seed = 13
    const pick = (bound: number) => {
      seed = (seed * 48271) % 2147483647
      return seed % bound
    }
    for (let caseNo = 0; caseNo < 250; caseNo++) {
      const locked = pick(60) / 10
      const table: YearsLoad = { years: [2030], rows: [row('Example fixed', locked, { locked: true }),
        ...Array.from({ length: 1 + pick(12) }, (_, i) => row(`Example ${i}`, pick(1000) / 10))] }
      const target = (Math.round(locked * 10) + pick(2000)) / 10
      const next = applied(editTotal(table, electrical, 2030, target))
      expect(next.rows[0]).toBe(table.rows[0])
      expect(next.rows.every(line => (line.years[2030]?.value ?? -1) >= 0)).toBe(true)
      expect(yearTotals(next, 2030)[0]?.value).toBe(target)
    }
  })
})

it.each([
  [0.06, 0.5899999999999999, 0.6],
  [0.06, 0.59, 0.7],
  [0.06, 0.5900000000000001, 0.7],
])('rounds the displayed decimal total for %s and %s to %s MW', (first, second, expected) => {
  const input = { years: [2030], rows: [row('Example pump', first), row('Example fan', second)] }
  const display = roundLoadDisplay(input)
  expect(yearTotals(display, null)[0].value).toBe(expected)
  expect(yearTotals(display, 2030)[0].value).toBe(expected)
  expect(input.rows.map(item => item.today)).toEqual([first, second])
})
