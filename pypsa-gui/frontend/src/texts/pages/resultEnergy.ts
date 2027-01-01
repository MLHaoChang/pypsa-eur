// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const resultEnergyText = {
  section: 'Equipment and energy',
  energy: (year: number) => `Energy in ${year}`,
  energyTotal: (year: number, total: string) => `Energy in ${year}: ${total}`,
  year: 'Result year',
  sources: 'Sources',
  uses: 'Uses',
  carbonFree: 'Carbon-free electricity',
  shareUnavailable: 'Not calculated',
  unaccounted: (amount: string) => `${amount} not accounted for`,
  flow: (label: string, value: string) => `${label}, ${value}`,
  noFlows: 'No values to show',
  noEnergy: 'Not calculated for this year',
  noYears: 'No years to show',
  equipmentByYear: 'Equipment by year',
  equipmentSummary: (kinds: number, stages: number) =>
    `${kinds} new ${kinds === 1 ? 'kind' : 'kinds'}, ${stages} ${stages === 1 ? 'stage' : 'stages'}`,
  load: 'Load',
  loads: 'Loads by year',
  equipment: 'Equipment',
  today: 'Today',
  electricityTotal: 'Electricity, total',
  investment: 'Investment',
  millionEuro: 'million €',
} as const
