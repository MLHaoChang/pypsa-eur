// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
export const yearsFields = {
  add: 'Add a year',
  addAction: 'Add year',
  load: (name: string, year: number | 'Today', unit: string) => `${name}, ${year}${unit ? `, ${unit}` : ''}`,
  total: (carrier: string) => `Total ${carrier}`,
  lock: (name: string) => `Lock ${name}`,
  unlock: (name: string) => `Unlock ${name}`,
  remove: (year: number) => `Remove ${year}`,
  growth: (carrier: string) => `Percent a year, ${carrier}`,
  missing: 'Not set',
} as const
