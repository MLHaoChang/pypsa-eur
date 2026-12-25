// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { expect, it } from 'vitest'
import { loleCi } from './ResultsCard'

const report = (payload: object) => ({ sections: { certification: { status: 'ok', payload } } }) as never

// Process walk 03: a bar of 4.7 h/yr carried a range of 62 to 108, the hours over 18 years.
it('gives the likely range per year, as the figure beside it', () => {
  const [lo, hi] = loleCi(report({ lole_h_per_year: 1, lole_ci: [62.25, 108.2], horizon_years: 18 }))!
  expect(lo).toBeCloseTo(3.46, 2)
  expect(hi).toBeCloseTo(6.01, 2)
})

it('keeps a single-year range as it is', () => {
  expect(loleCi(report({ lole_h_per_year: 1, lole_ci: [1, 2], horizon_years: 1 }))).toEqual([1, 2])
  expect(loleCi(report({ lole_h_per_year: 1, lole_ci: [1, 2] }))).toEqual([1, 2])
})
