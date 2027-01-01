// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResultEnergy } from './ResultEnergy'
import { resultEnergyFixture as fixture } from './fixture'
import { energyFigures } from './figures'
import type { ResultEnergyData } from './shape'

afterEach(cleanup)

function show(data: ResultEnergyData = fixture, year = 2050) {
  const onYear = vi.fn()
  const onOpenAsset = vi.fn()
  render(<ResultEnergy data={data} year={year} onYear={onYear} onOpenAsset={onOpenAsset} />)
  return { onYear, onOpenAsset }
}

async function openEquipment() {
  const disclosure = screen.getByRole('button', { name: /Equipment by year/ })
  if (disclosure.getAttribute('aria-expanded') !== 'true') await userEvent.click(disclosure)
}

describe('equipment and energy results', () => {
  it('shows the hand-checked yearly energy and electricity figures with their units', async () => {
    show()
    expect(screen.getByRole('heading', { name: 'Energy in 2050: 869 GWh' })).toBeTruthy()
    expect(screen.getByText('80 %')).toBeTruthy()
    expect(screen.queryByText(/not accounted for/)).toBeNull()
    expect(screen.getByRole('button', { name: /6 new kinds, 6 stages/ })).toBeTruthy()

    await openEquipment()
    const total = screen.getByRole('row', { name: /Electricity, total/ })
    expect(within(total).getByRole('cell', { name: '85 MW' }).getAttribute('data-current')).toBe('')
    for (const name of ['Loads by year', 'Equipment']) {
      const table = within(screen.getByRole('table', { name }))
      expect(table.getByRole('columnheader', { name: '2050' }).getAttribute('data-current')).toBe('')
      expect(table.getByRole('columnheader', { name: 'Today' })).toBeTruthy()
    }
  })

  it('uses all sources, not uses, for the carbon-free share, and shows the source surplus', () => {
    show({
      ...fixture,
      energy: { 2050: {
        sources: [
          { id: 'clean', label: 'Clean source', gwh: 30, carbonFree: true },
          { id: 'other', label: 'Other source', gwh: 70, carbonFree: false },
        ],
        uses: [{ id: 'load', label: 'Load', gwh: 60, carbonFree: false }],
      } },
    })

    expect(screen.getByRole('heading', { name: 'Energy in 2050: 60 GWh' })).toBeTruthy()
    expect(screen.getByText('30 %')).toBeTruthy()
    expect(screen.getByText('40 GWh not accounted for')).toBeTruthy()
  })

  it('reports the magnitude of a shortfall without rescaling the bars', () => {
    show({
      ...fixture,
      energy: { 2050: {
        sources: [{ id: 'grid', label: 'Grid', gwh: 100, carbonFree: false }],
        uses: [{ id: 'load', label: 'Load', gwh: 102, carbonFree: false }],
      } },
    })
    expect(screen.getByText('2 GWh not accounted for')).toBeTruthy()
    expect(within(screen.getByRole('figure', { name: 'Sources' })).getByText('100 GWh')).toBeTruthy()
    expect(within(screen.getByRole('figure', { name: 'Uses' })).getByText('102 GWh')).toBeTruthy()
  })

  it('does not warn at exactly half a percent, and leaves the share unknown with no source energy', () => {
    const energy = { 2050: {
      sources: [{ id: 'grid', label: 'Grid', gwh: 100, carbonFree: true }],
      uses: [{ id: 'load', label: 'Load', gwh: 99.5, carbonFree: false }],
    } }
    const { rerender } = render(<ResultEnergy data={{ ...fixture, energy }} year={2050} onYear={vi.fn()} onOpenAsset={vi.fn()} />)
    expect(screen.queryByText(/not accounted for/)).toBeNull()
    const withoutSupply = { 2050: { ...energy[2050], sources: [] } }
    rerender(<ResultEnergy data={{ ...fixture, energy: withoutSupply }} year={2050} onYear={vi.fn()} onOpenAsset={vi.fn()} />)
    expect(screen.getByText('99.5 GWh not accounted for')).toBeTruthy()
    expect(screen.queryByText(/^0 %$/)).toBeNull()
  })

  it('names the label, value and unit of each bar', () => {
    show()
    const sources = within(screen.getByRole('figure', { name: 'Sources' }))
    const uses = within(screen.getByRole('figure', { name: 'Uses' }))
    expect(sources.getAllByRole('listitem').map(item => item.textContent)).toEqual(expect.arrayContaining([
      'Solar, 35 GWh', 'Backup engines, 3.5 GWh',
    ]))
    expect(uses.getAllByRole('listitem').map(item => item.textContent)).toContain('Power for ships, 291 GWh')
  })

  it('keeps a retired asset and missing investment as dashes, but displays real zero', async () => {
    const retired = fixture.equipment[2]
    show({
      ...fixture,
      equipment: [{ ...retired, byYear: { ...retired.byYear, 2045: 0 } }],
      investment: { ...fixture.investment, 2050: null },
    })
    await openEquipment()
    const diesel = screen.getByRole('row', { name: /Diesel engines/ })
    expect(within(diesel).getByRole('cell', { name: '0 MW' })).toBeTruthy()
    const selected = diesel.querySelector('[data-current]')
    expect(selected?.textContent).toMatch(/[—–]/)
    expect(selected?.textContent).not.toContain('0')
    expect(screen.getByRole('row', { name: /Investment/ }).querySelector('[data-current]')?.textContent).toMatch(/[—–]/)
  })

  it('omits the electricity total when units differ', async () => {
    show({ ...fixture, loads: [...fixture.loads, { ...fixture.loads[0], id: 'product', label: 'Product', unit: 't a day' }] })
    await openEquipment()
    expect(screen.queryByRole('row', { name: /Electricity, total/ })).toBeNull()
    expect(screen.getByRole('row', { name: /Product/ })).toBeTruthy()
  })

  it('leaves a total unknown if any figure for that year is missing', async () => {
    show({
      ...fixture,
      loads: fixture.loads.map((load, i) => i === 0 ? { ...load, byYear: { ...load.byYear, 2050: null } } : load),
    })
    await openEquipment()
    expect(screen.getByRole('row', { name: /Electricity, total/ }).querySelector('[data-current]')?.textContent).toMatch(/[—–]/)
  })

  it('keeps other years and equipment readable when the selected year has no energy', async () => {
    show(fixture, 2030)
    expect(screen.getByText('Not calculated for this year')).toBeTruthy()
    expect(screen.queryByRole('figure', { name: 'Sources' })).toBeNull()
    await openEquipment()
    const table = within(screen.getByRole('table', { name: 'Equipment' }))
    expect(table.getByRole('columnheader', { name: '2030' }).getAttribute('data-current')).toBe('')
  })

  it('shows an empty state without year or asset controls when there are no years', () => {
    show({ ...fixture, years: [] })
    expect(screen.getByRole('status').textContent).toContain('No years to show')
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('keeps stale figures visible and opens an asset by its row name', async () => {
    const { onOpenAsset } = show({ ...fixture, outOfDate: 'The inputs changed' })
    expect(screen.getByRole('status', { name: /Out of date/ }).textContent).toContain('The inputs changed')
    expect(screen.getByRole('heading', { name: 'Energy in 2050: 869 GWh' })).toBeTruthy()
    await openEquipment()
    await userEvent.click(screen.getByRole('button', { name: 'Grid connection' }))
    expect(onOpenAsset).toHaveBeenCalledExactlyOnceWith('grid')
  })

  it('allows year changes but no asset actions in view-only mode', async () => {
    const { onYear, onOpenAsset } = show({ ...fixture, viewOnly: 'Project is read-only' })
    expect(screen.getByRole('status', { name: 'View only' }).textContent).toContain('Project is read-only')
    await userEvent.click(screen.getByRole('radio', { name: '2045' }))
    expect(onYear).toHaveBeenCalledExactlyOnceWith(2045)
    await openEquipment()
    expect(screen.queryByRole('button', { name: 'Grid connection' })).toBeNull()
    expect(screen.getByRole('row', { name: /Grid connection/ })).toBeTruthy()
    expect(onOpenAsset).not.toHaveBeenCalled()
  })
})

it('keeps the signed difference between all sources and uses', () => {
  const figures = energyFigures(fixture.energy[2050])
  expect(figures?.difference).toBe(0.5)
  expect(figures?.share).toBeCloseTo(696 / 869.5, 12)
})

it('does not publish a balance or share from invalid directional flow values', () => {
  const energy = { 2050: {
    sources: [
      { id: 'clean', label: 'Clean generation', gwh: 40, carbonFree: true },
      { id: 'invalid', label: 'Other generation', gwh: -20, carbonFree: false },
    ],
    uses: [{ id: 'load', label: 'Load', gwh: 20, carbonFree: false }],
  } }
  show({ ...fixture, energy })
  expect(screen.getByText('Not calculated for this year')).toBeTruthy()
  expect(screen.queryByText('200 %')).toBeNull()
  expect(screen.queryByRole('figure', { name: 'Sources' })).toBeNull()
  const invalidUse = { gwh: Infinity, id: 'load', label: 'Load', carbonFree: false }
  expect(energyFigures({ ...energy[2050], uses: [invalidUse] })).toBeNull()
})

it('distinguishes an empty flow record from an explicit zero reading', () => {
  const energy = { 2050: { sources: [], uses: [] } }
  const { rerender } = render(<ResultEnergy data={{ ...fixture, energy }} year={2050} onYear={vi.fn()} onOpenAsset={vi.fn()} />)
  expect(screen.getByText('Not calculated for this year')).toBeTruthy()

  const zero = { id: 'zero', label: 'Reported reading', gwh: 0, carbonFree: false }
  const measured = { 2050: { sources: [zero], uses: [zero] } }
  rerender(<ResultEnergy data={{ ...fixture, energy: measured }} year={2050} onYear={vi.fn()} onOpenAsset={vi.fn()} />)
  expect(screen.getByRole('heading', { name: 'Energy in 2050: 0 GWh' })).toBeTruthy()
  expect(screen.queryByText(/not accounted for/)).toBeNull()
  expect(screen.queryByText('0 %')).toBeNull()
})
