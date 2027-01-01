// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import { regionApi, type RegionAnswer, type RegionRead, type RegionalValue } from './api'
import { RegionValues } from './RegionValues'
import nativeAnswers from './native-regional-values.fixture.json'

const cell = (region: string, overrides: Partial<RegionalValue> = {}): RegionalValue => ({
  region, basis: 'own', value: 25, unit: 'EUR/MW', money_year: 2025, projection_year: 2030,
  source: 'Example wind catalogue', source_year: 2024, low: 20, high: 30, why: null,
  assumed: false, range_kind: null, source_technology: null, includes_grid_connection: null, ...overrides,
})
const answer: RegionAnswer = {
  technology: 'onwind',
  regions: [
    { id: 'eu', name: 'Europe', currency: 'EUR', pack_version: 'eu-current' },
    { id: 'ca_federal', name: 'Canada', currency: 'CAD', pack_version: 'ca-current' },
    { id: 'uk', name: 'United Kingdom', currency: 'GBP', pack_version: 'uk-current' },
    { id: 'us_federal', name: 'United States', currency: 'USD', pack_version: 'us-current' },
  ],
  rows: [
    { key: 'cost', label: 'Investment cost', values: [
      cell('eu'), cell('ca_federal', { value: 0, unit: 'CAD/MW', money_year: 2022 }),
      cell('uk', { value: 31, unit: 'GBP/MW', money_year: 2024, source: 'Example UK report', source_year: 2021, low: null, high: null }),
      cell('us_federal', { value: null, basis: 'none', source: null, source_year: null, why: 'This pack has no local price.' }),
    ] },
    { key: 'life', label: 'Life', values: [
      cell('eu', { value: 29, unit: 'years', money_year: null, low: null, high: null }),
      cell('ca_federal', { value: 26, unit: 'years', money_year: null, basis: 'european', assumed: true, source: 'Example earlier catalogue', source_year: 2018, why: 'European pack eu-earlier.', low: null, high: null }),
      cell('uk', { value: null, basis: 'none', source: 'Example older European catalogue', source_year: 2017, why: 'Value not known in European pack eu-older.' }),
    ] },
  ],
}

function mount(read: RegionRead, siteRegion?: string, technology = 'onwind') {
  const query = new QueryClient()
  return render(<QueryClientProvider client={query}><RegionValues technology={technology} siteRegion={siteRegion} read={read} /></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('preserves units, money years, reasons and cell-level source provenance', async () => {
  const read = vi.fn<RegionRead>().mockResolvedValue(answer)
  mount(read, 'uk')
  const table = await screen.findByRole('table', { name: 'Values by region' })
  const headers = within(table).getAllByRole('columnheader')
  expect(headers.map(head => head.textContent)).toEqual([
    'Value', 'Europe', 'Canada', 'United KingdomSite region', 'United States',
  ])
  const [cost, life] = within(table).getAllByRole('row').slice(1)
  const [eu, ca, uk, us] = within(cost).getAllByRole('cell')
  expect(eu.textContent).toContain('25 EUR/MW')
  expect(eu.textContent).toContain('20–30 EUR/MW')
  expect(ca.textContent).toContain('0 CAD/MW')
  expect(ca.textContent).toContain('Prices of 2022')
  expect(uk.textContent).toContain('31 GBP/MW')
  expect(uk.textContent).toContain('Prices of 2024')
  expect(uk.textContent).toContain('Example UK report · 2021')
  expect(uk.textContent).toContain('Expected for 2030')
  expect(us.textContent).toBe('Not knownThis pack has no local price.')
  const [, fallback, unknownFallback] = within(life).getAllByRole('cell')
  expect(fallback.textContent).toContain('European value')
  expect(within(fallback).getByText('Assumed')).toBeTruthy()
  expect(fallback.textContent).toContain('26 years')
  expect(fallback.textContent).toContain('European pack eu-earlier.')
  expect(fallback.textContent).toContain('Example earlier catalogue · 2018')
  expect(unknownFallback.textContent).toContain('Not known')
  expect(unknownFallback.textContent).toContain('Value not known in European pack eu-older.')
  expect(unknownFallback.textContent).toContain('Example older European catalogue · 2017')
  expect(unknownFallback.textContent).not.toContain('European value')
  expect(read).toHaveBeenCalledWith('onwind', expect.any(AbortSignal))
})

it.each(['sofc', 'pemfc'] as const)('marks the native %s split and its range as Assumed', async technology => {
  const native = nativeAnswers[technology] as RegionAnswer
  mount(async () => native, undefined, technology)
  const table = await screen.findByRole('table')
  const values = within(table).getAllByRole('cell')
  expect(values).toHaveLength(2)
  for (const value of values) {
    expect(within(value).getAllByText('Assumed')).toHaveLength(2)
    expect(within(value).getByText(/Danish Energy Agency/)).toBeTruthy()
  }
})

it('displays the native gas benchmark equipment, grid scopes and published range', async () => {
  const native = nativeAnswers['gas-genset'] as RegionAnswer
  mount(async () => native, undefined, 'gas-genset')
  const table = await screen.findByRole('table')
  const [eu, ca, uk, us] = within(table).getAllByRole('cell')
  expect(within(eu).getByText('gas engine plant', { exact: true })).toBeTruthy()
  expect(within(ca).getByText('Natural Gas Simple Cycle', { exact: true })).toBeTruthy()
  expect(within(uk).getByText('Gas OCGT 300MW 30% Load Factor', { exact: true })).toBeTruthy()
  expect(within(us).getByText(/CTs - Simple Cycle, 1 x H-Class, 419 MW/)).toBeTruthy()
  expect(within(ca).getByText('Grid connection not included')).toBeTruthy()
  expect(within(uk).getByText('Grid connection not included')).toBeTruthy()
  expect(within(eu).getByText('Grid connection not known')).toBeTruthy()
  expect(within(us).getByText('Grid connection not known')).toBeTruthy()
  expect(within(eu).getByText(/Published range/)).toBeTruthy()
  expect(within(eu).queryByText('Assumed')).toBeNull()
})

it('provides retry when the service cannot read the comparison', async () => {
  const read = vi.fn<RegionRead>().mockRejectedValueOnce(new Error('synthetic error')).mockResolvedValueOnce(answer)
  mount(read)
  await screen.findByText('The regional values could not be read.')
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await screen.findByRole('table')
  expect(read).toHaveBeenCalledTimes(2)
})

it('supports Europe alone and no site region', async () => {
  mount(async () => ({ ...answer, regions: answer.regions.slice(0, 1) }))
  const table = await screen.findByRole('table')
  expect(within(table).getAllByRole('columnheader').map(head => head.textContent)).toEqual(['Value', 'Europe'])
  expect(screen.queryByText('Site region')).toBeNull()
})

it('uses the reserved encoded path and passes the cancellation signal', async () => {
  const signal = new AbortController().signal
  const get = vi.spyOn(client, 'get').mockResolvedValue({ data: answer })
  expect(await regionApi.read('wind/a b', signal)).toBe(answer)
  expect(get).toHaveBeenCalledWith('/library/regions/wind%2Fa%20b', { signal, skipErrorToast: true })
})
