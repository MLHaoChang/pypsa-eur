// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const yearText = {
  today: 'Today',
  year: 'Year',
  low: 'Low',
  used: 'Used',
  high: 'High',
  kind: 'Kind',
  missing: '–',
  hideTable: 'Hide values',
  pointsOnly: 'Only individual values are available.',
  instructions: 'Use the arrow keys to adjust a point. Hold Shift for ten steps. Press Enter to save or Escape to cancel.',
  range: (from: number, to: number) => from === to ? String(from) : `${from}–${to}`,
  table: (label: string) => `${label} by year`,
  edit: (label: string, year: number) => `${label}, ${year}`,
  outside: (years: readonly number[]) => `${years.join(', ')} outside the year axis.`,
  invalidAxis: 'The year axis must have finite endpoints in order.',
  stages: (years: readonly number[]) => `Stage years: ${years.join(', ')}`,
  kinds: {
    measured: 'Measured',
    published: 'Published',
    between: 'Between published years',
    heldConstant: 'Held constant',
    yours: 'Yours',
  },
}
