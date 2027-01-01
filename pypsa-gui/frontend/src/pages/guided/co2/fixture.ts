// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { GuidedCo2Data } from './shape'

const years = [2027, 2030, 2035, 2040, 2045, 2050]

/** Example data from approved pictures 24 and 45, never a default for an open project. */
export const co2Fixture: GuidedCo2Data = {
  goal: 'share',
  years,
  byYear: Object.fromEntries(years.map(year => [year, '80'])),
  main: [
    {
      id: 'counted', label: 'CO2 counted', value: 'siteAndPower', source: 'template',
      input: { type: 'select', options: [
        { id: 'site', label: 'on site' },
        { id: 'siteAndPower', label: 'on site and bought electricity' },
      ] },
      why: 'This chooses which CO2 the limit covers.',
    },
    { id: 'gridIntensity', label: 'CO2 of grid electricity', value: '320', unit: 'kg per MWh', input: { type: 'number' }, source: 'source', why: 'This counts the CO2 from each MWh bought from the grid.' },
    {
      id: 'proof', label: 'Proof of green electricity', value: 'year', source: 'template',
      input: { type: 'select', options: [
        { id: 'year', label: 'every year' },
        { id: 'hour', label: 'hour by hour' },
      ] },
      why: 'This sets how often the carbon-free share is measured.',
    },
  ],
  more: [
    {
      id: 'removal', label: 'CO2 taken out of the air', summary: 'paid for: no',
      values: [{ id: 'payRemoval', label: 'Pay for CO2 removal', value: 'no', input: { type: 'yesNo' }, source: 'template' }],
    },
    {
      id: 'certificates', label: 'Green certificates', summary: 'carbon-free share of the grid: 55 % of the grid electricity a year',
      values: [{ id: 'gridCarbonFreeShare', label: 'Carbon-free share of the grid', value: '55', unit: '%', input: { type: 'number' }, source: 'source' }],
    },
  ],
  expertCount: 2,
  needed: [],
}
