// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'
import enteredNumbers from './enteredNumbers.json'
import { parseEnteredNumber } from './parseEnteredNumber'

it.each(enteredNumbers)('reads $text according to the shared cases', ({ text, answer }) => {
  expect(parseEnteredNumber(text)).toEqual(answer)
})

it('refuses a long malformed grouping', () => {
  expect(parseEnteredNumber('1' + ' 000'.repeat(2499) + ' 1 ')).toEqual({ kind: 'invalid' })
})

it.each([0, -7, 1.125, -1.25, 1.234, Number.MIN_VALUE, Number.MAX_VALUE, 1e21, 1e-7])(
  'reads back String(%s)', value => {
    expect(parseEnteredNumber(String(value))).toMatchObject({ kind: 'number', value })
  },
)

const shippedValues = readFileSync(join(
  __dirname, '../../../backend/services/library/defaults_pack/versions/2026-12-25/values.csv',
), 'utf8')

it.each([
  ['battery.power.overnight', 'EUR/kW', 213.9279],
  ['battery.energy.overnight', 'EUR/kWh', 189.861],
  ['electrolysis.investment.overnight', 'EUR/kW_e', 1886.0019],
  ['battery.power.efficiency', 'per unit', 0.96],
  ['battery.round_trip_efficiency', 'per unit', 0.9216],
  ['dc-arch-ac.stage.mv_lv_transformer.efficiency', 'per unit', 0.985],
])('preserves the shipped %s as text in %s', (key, unit, expected) => {
  // These selected rows have unquoted cells through original_unit. No unit conversion belongs in this reader.
  const row = shippedValues.split('\n').find(line => line.startsWith(key + ','))!
  const [, , , , , , , , , raw, originalUnit] = row.split(',')
  expect(originalUnit).toBe(unit)
  expect(parseEnteredNumber(raw)).toMatchObject({ kind: 'number', value: expected })
})
