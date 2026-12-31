// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const tableText = {
  loading: 'Loading…',
  notCalculated: 'Not calculated',
  missing: '–',
  outOfDate: 'Out of date',
  retry: 'Try again',
  different: 'Different',
  selection: 'Selection',
  actions: 'Actions',
  select: (row: string) => `Select ${row}`,
  selectVisible: 'Select all shown rows',
  sortBy: (column: string) => `Sort by ${column}`,
  open: (row: string) => `Open ${row}`,
  rowCount: (shown: number, total: number) => `Showing ${shown.toLocaleString('en')} of ${total.toLocaleString('en')} rows.`,
}
