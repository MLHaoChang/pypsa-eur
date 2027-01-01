// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const guidedCo2 = {
  title: 'How clean must it be?',
  next: 'Next: Money',
  settings: 'CO2 and sustainability',
  questions: ['How do I reach 100 % carbon-free?', 'What counts as CO2 here?'],
  goal: 'CO2 goal',
  noGoal: 'No goal',
  share80: '80 % carbon-free',
  share100: '100 % carbon-free',
  tonnes: 'Limit in tonnes a year',
  shareTitle: 'Carbon-free part of the electricity used in each year, at least',
  tonnesTitle: 'CO2 limit in each year',
  annual: 'Each year',
  shareUnit: '%',
  tonnesUnit: 'tonnes a year',
  shareRange: 'Enter a share from 0 to 100.',
  tonnesRange: 'Enter zero or more tonnes.',
  gridRange: 'Enter zero or more kg per MWh.',
} as const
