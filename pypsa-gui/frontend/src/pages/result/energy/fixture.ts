// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { EnergyFlow, EnergyRow, ResultEnergyData } from './shape'

const years = [2027, 2030, 2035, 2040, 2045, 2050]
const annual = (values: (number | null)[]) => Object.fromEntries(years.map((year, i) => [year, values[i]]))
const row = (id: string, label: string, unit: string, today: number | null, values: (number | null)[]): EnergyRow => ({
  id, label, unit, today, byYear: annual(values), isNew: today === null, source: 'calculated',
})
const flow = (id: string, label: string, gwh: number, carbonFree = false, carrier?: string): EnergyFlow => ({
  id, label, gwh, carbonFree, carrier,
})

/** Example figures from the approved result design, picture 51. */
export const resultEnergyFixture: ResultEnergyData = {
  years,
  today: true,
  loads: [
    row('terminal', 'Cranes and terminal', 'MW', 12, [12, 16, 19, 23, 26, 30]),
    row('ships', 'Power for ships', 'MW', 8, [8, 14, 21, 27, 34, 40]),
    row('trucks', 'Truck charging', 'MW', 2, [2, 4.5, 7, 10, 12, 15]),
  ],
  equipment: [
    row('grid', 'Grid connection', 'MW', 26, [35, 52, 69, 86, 100, 120]),
    row('transformers', 'Transformers', 'MVA', 80, [80, 250, 250, 250, 250, 250]),
    row('diesel', 'Diesel engines', 'MW', 6.5, [6.5, 6.5, null, null, null, null]),
    row('battery', 'Battery', 'MWh', 5.5, [5.5, 5.5, 5.5, null, null, null]),
    row('batteries', 'New batteries', 'MWh', null, [9.5, 21, 32, 48, 59, 70]),
    row('backup', 'New backup engines', 'MW', null, [3.5, 7.5, 17, 21, 24, 28]),
    row('solar', 'New solar field', 'MW', null, [12, 19, 25, 32, 38, 45]),
    row('electrolyser', 'New electrolyser', 'MW', null, [10, 18, 25, 33, 40, 48]),
    row('methanol', 'New methanol plant', 't a day', null, [20, 36, 52, 68, 84, 100]),
    row('tanks', 'New e-methanol tanks', 't', null, [300, 540, 780, 1000, 1250, 1500]),
  ],
  investment: annual([35.7, 33.8, 29.3, 25.6, 21.7, 23.3]),
  energy: {
    2050: {
      sources: [
        flow('solar', 'Solar', 35, true, 'solar'),
        flow('carbon-free-grid', 'Grid, carbon-free', 457, true, 'AC'),
        flow('certificates', 'Grid, with certificates', 204, true, 'AC'),
        flow('other-grid', 'Grid, other', 170, false, 'AC'),
        flow('backup', 'Backup engines', 3.5, false, 'diesel'),
      ],
      uses: [
        flow('ships', 'Power for ships', 291),
        flow('terminal', 'Cranes and terminal', 237),
        flow('electrolyser', 'Electrolyser', 210),
        flow('trucks', 'Truck charging', 131),
      ],
    },
  },
}
