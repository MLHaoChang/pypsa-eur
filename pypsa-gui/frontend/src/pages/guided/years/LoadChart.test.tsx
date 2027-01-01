// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen, within } from '@testing-library/react'
import { expect, it } from 'vitest'
import { LoadChart } from './LoadChart'
import type { LoadRow } from './yearsLoad'

const exampleRows: LoadRow[] = [
  { id: 'Example cooling', energyType: 'electrical', unit: 'MW', locked: true, today: 8,
    years: { 2030: { value: 1.2 }, 2035: { value: 0 }, 2040: { value: 4 } } },
  { id: 'Example controls', energyType: 'electrical', unit: 'MW', locked: false, today: 2,
    years: { 2030: { value: 2.3 }, 2035: { value: 0 } } },
  { id: 'Example process', energyType: 'methanol', unit: 't/day', locked: false, today: 3,
    years: { 2030: { value: 5 } } },
  { id: 'Example substation', energyType: 'electrical', unit: 'kW', locked: false, today: 9,
    years: { 2030: { value: 10 } } },
]

it('stacks table rows in separate carrier and unit groups and distinguishes zero from missing', () => {
  render(<LoadChart table={{ years: [2030, 2035, 2040], rows: exampleRows }} />)

  const power = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  expect(within(power).getByText('3.5 MW')).toBeTruthy()
  expect(within(power).getByText('1.2 MW')).toBeTruthy()
  expect(within(power).getByText('2.3 MW')).toBeTruthy()
  expect(within(power).getAllByText('0 MW')).toHaveLength(3)
  expect(within(power).getByText('Not set')).toBeTruthy()
  expect(within(power).queryByText('4 MW')).toBeNull()
  expect(power.querySelectorAll('[data-bar-value]')).toHaveLength(2)
  expect(power.querySelectorAll('[data-bar-part]')).toHaveLength(4)
  const methanol = screen.getByRole('figure', { name: 'Load by planning year for methanol (t/day)' })
  expect(within(methanol).getAllByText('5 t/day')).toHaveLength(2)
  const substation = screen.getByRole('figure', { name: 'Load by planning year for electricity (kW)' })
  expect(within(substation).getAllByText('10 kW')).toHaveLength(2)
  expect(within(power).queryByText('Example process')).toBeNull()
  expect(within(power).queryByText('Example substation')).toBeNull()
  expect(screen.queryByText('Today')).toBeNull()
  expect(screen.queryByRole('slider')).toBeNull()
  expect(screen.queryByRole('button')).toBeNull()
})

it('shows a single planned year and leaves the no-load state to the page', () => {
  const { rerender } = render(<LoadChart table={{ years: [2030], rows: exampleRows.slice(0, 1) }} />)
  expect(screen.getByText('2030')).toBeTruthy()
  expect(screen.queryByText('2035')).toBeNull()
  rerender(<LoadChart table={{ years: [2030], rows: [] }} />)
  expect(screen.queryByRole('figure')).toBeNull()
})

it('shows why no bars are drawn when there are no planned years', () => {
  render(<LoadChart table={{ years: [], rows: exampleRows.slice(0, 1) }} />)
  expect(screen.getByText('No investment years are set.')).toBeTruthy()
})
