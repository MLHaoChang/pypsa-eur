// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
export type LoadGroup = { energyType: string; unit: string }
export type LoadCell = { value: number | null; assumed?: true }
export type LoadRow = LoadGroup & {
  id: string
  locked: boolean
  today: number | null
  years: Readonly<Record<number, LoadCell>>
}
export type YearsLoad = { years: readonly number[]; rows: readonly LoadRow[] }
type RemovedLoad = { year: number; rowId: string; value: number }
type Refusal = 'invalidYear' | 'lastYear' | 'confirmRemoval' | 'allLocked' | 'belowLocked'
  | 'missingLoad' | 'invalidLoad' | 'lockedRow' | 'unknownRow'

export type YearsLoadEdit =
  | { ok: true; table: YearsLoad; previous: YearsLoad }
  | { ok: false; table: YearsLoad; reason: Refusal; removed?: readonly RemovedLoad[] }

export function changeYears(table: YearsLoad, _years: readonly number[], _confirmed = false): YearsLoadEdit {
  return { ok: true, table, previous: table }
}

export function yearTotals(_table: YearsLoad, _year: number | null): (LoadGroup & { value: number | null })[] {
  return []
}

export function editLoad(table: YearsLoad, _rowId: string, _year: number, _value: number | null): YearsLoadEdit {
  return { ok: true, table, previous: table }
}

export function editTotal(table: YearsLoad, _group: LoadGroup, _year: number, _total: number): YearsLoadEdit {
  return { ok: true, table, previous: table }
}

export function undoYearsLoadEdit(edit: YearsLoadEdit): YearsLoad {
  return edit.ok ? edit.previous : edit.table
}
