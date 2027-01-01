// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { yearsFields as fields } from '../../../texts/fields/years'
import { guidedYearsText as words } from '../../../texts/pages/guidedYears'
import { Bars } from '../../../ui/charts/frame/Bars'
import type { BarValue } from '../../../ui/contracts'
import { groupLabel, shownLoad } from './LoadTable'
import { yearTotals, type YearsLoad } from './yearsLoad'

export function LoadChart({ table }: { table: YearsLoad }) {
  const columns = table.years.map(year => yearTotals(table, year))

  return yearTotals(table, null).map(({ energyType, unit, hourly }, group) => {
    const rows = table.rows.filter(row => row.active !== false && row.energyType === energyType && row.unit === unit)
    const shown = (value: number) => ({ text: shownLoad(value), unit })
    const bars: BarValue[] = table.years.map((year, column) => {
      const { value } = columns[column][group]
      return {
        id: String(year), label: String(year), value,
        shown: value === null ? { text: hourly ? words.hourlyValues : fields.missing }
          : hourly ? { text: words.peakTotal(`${shownLoad(value)} ${unit || words.noUnit}`, hourly) } : shown(value),
        // A partial stack would appear to be the full total for this year.
        parts: value === null ? undefined : rows.flatMap(row => {
          const amount = row.years[year]?.value
          return amount == null ? [] : [{ id: row.id, label: row.hourly ? words.namedHighestLoad(row.id) : row.id,
            value: amount, shown: shown(amount) }]
        }),
      }
    })

    return <Bars key={JSON.stringify([energyType, unit])} label={words.chart(groupLabel(energyType), unit || words.noUnit)}
      bars={bars} empty={words.noYears} />
  })
}
