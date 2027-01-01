// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import { shelvesApi, type Entry, type Shelves } from '../api'
import { useLibraryStore } from '../libraryStore'
import type { YearSeries } from '../years/api'
import { Compare } from './Compare'

const a = 'pack:example-one'
const b = 'pack:example-two'
const example = (id: string, name: string, moneyYear: number): Entry => ({
  id, name, kind: 'Transformer', figures: [
    { label: 'Lifetime', unit: 'years', value: 0, money_year: null, pack_key: `${id}.investment.lifetime`,
      source: 'Example service record', source_year: 2024, assumed: id === a },
    { label: 'Overnight cost', unit: 'EUR/MW', value: 255, money_year: moneyYear,
      pack_key: `${id}.investment.overnight`, source: 'Example price source', source_year: 2022 },
  ],
  shelf: 'equipment', mark: 'sourced', size: null, voltages_kv: [], source: 'Example entry source',
  source_year: 2023, origin_version: 'example', missing: [], assumed_because: [],
  pack_technology: null, country: null, unreadable: false,
})
const entries = [example(a, 'Example One', 2024), example(b, 'Example Two', 2025),
  { ...example('type:unreadable', 'Example unreadable', 2025), unreadable: true }]
const shelves: Shelves = {
  entries, unreadable: 1,
  counts: Object.fromEntries(['equipment', 'prices', 'series', 'rules'].map(shelf =>
    [shelf, { total: 0, sourced: 0, assumed: 0, yours: 0, missing: 0 }])) as Shelves['counts'],
}

function cost(entry: string, values: [number, number]): YearSeries {
  return {
    id: entry, label: 'Investment', quantity: 'investment', unit: 'EUR/MWh', money_year: 2025,
    source: 'Example central cost', source_year: 2024, country: null, group: 'studies',
    licence: null, notes: [],
    points: values.map((value, i) => ({ year: 2030 + i * 10, value, kind: i === 0 ? 'assumed' : 'published' })),
  }
}

function mount(ids: string[], options: Partial<React.ComponentProps<typeof Compare>> = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onOpenEntry = vi.fn()
  const onBack = vi.fn()
  const readYears = vi.fn(async (id: string) => ({
    entry_id: id, series: [cost(id, id === a ? [0.21, 0.16] : [0.235, 0.145])], left_out: [],
  }))
  render(<QueryClientProvider client={queryClient}>
    <Compare scope="test-org" ids={ids} onOpenEntry={onOpenEntry} onBack={onBack} readYears={readYears} {...options} />
  </QueryClientProvider>)
  return { onOpenEntry, onBack, readYears, user: userEvent.setup() }
}

beforeEach(() => {
  useLibraryStore.getState().clear()
  vi.spyOn(shelvesApi, 'read').mockResolvedValue(shelves)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('renders the chart, money years and keyboard-reachable figure source', async () => {
  const { onOpenEntry, readYears, user } = mount([a, b])
  expect(await screen.findByText('From 2037 the investment for “Example Two” is lower than for “Example One”, per MWh.')).toBeTruthy()
  expect(screen.getByText('2030: 0.21 EUR/MWh (Assumed)')).toBeTruthy()
  const table = screen.getByRole('table', { name: 'Compare figures' })
  const overnight = within(table).getByRole('row', { name: /Overnight cost/ })
  expect(within(overnight).getByText('Not directly comparable')).toBeTruthy()
  expect(within(overnight).getByText('Prices of 2024')).toBeTruthy()
  expect(within(overnight).getByText('Prices of 2025')).toBeTruthy()
  const source = within(overnight).getByLabelText('Source for Example One')
  source.focus()
  expect(document.activeElement).toBe(source)
  await user.keyboard('{Enter}')
  expect(within(overnight).getAllByText('Example price source · 2022')).toHaveLength(2)
  expect(within(table).getAllByText('0 years')).toHaveLength(2)
  expect(within(table).getByText('Assumed')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Example Two' }))
  expect(onOpenEntry).toHaveBeenCalledWith(b)
  expect(readYears).toHaveBeenCalledWith(a, expect.any(AbortSignal))
})

it('finds a selected entry on a later page of its needed shelf', async () => {
  vi.restoreAllMocks()
  const get = vi.spyOn(client, 'get')
    .mockResolvedValueOnce({ data: { ...shelves, entries: [entries[0]], left_out: 1 } })
    .mockResolvedValueOnce({ data: { ...shelves, entries: [entries[1]], left_out: 0 } })
  mount([a, b])

  const table = await screen.findByRole('table', { name: 'Compare figures' })
  expect(within(table).getByRole('columnheader', { name: /Example Two/ })).toBeTruthy()
  expect(get).toHaveBeenNthCalledWith(1, '/library/shelves', expect.objectContaining({
    params: { shelf: 'equipment', page: 1 },
  }))
  expect(get).toHaveBeenNthCalledWith(2, '/library/shelves', expect.objectContaining({
    params: { shelf: 'equipment', page: 2 },
  }))
})

it('deduplicates, keeps unknown and unreadable columns, and caps at four distinct selections', async () => {
  mount([a, a, 'unknown-a', 'type:unreadable', b, 'unknown-b'])
  const table = await screen.findByRole('table', { name: 'Compare figures' })
  expect(within(table).getAllByRole('columnheader')).toHaveLength(5)
  expect(screen.getByText('Showing the first four entries.')).toBeTruthy()
  expect(within(table).getByRole('columnheader', { name: /This entry could not be found in the library/ })).toBeTruthy()
  expect(within(table).getByText('This entry could not be read.')).toBeTruthy()
})

it('updates the shared selection on removal and offers a way back with one left', async () => {
  useLibraryStore.getState().select('test-org', [], [a, b])
  const { onBack, user } = mount([a, b])
  await user.click(await screen.findByRole('button', { name: 'Remove Example Two' }))
  expect(useLibraryStore.getState().compared).toEqual([a])
  expect(screen.getByText('Choose a second entry.')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Back to the library' }))
  expect(onBack).toHaveBeenCalledTimes(1)
})

it.each(['money year', 'capacity basis'] as const)(
  'omits series with a different %s and leaves the source table available', async difference => {
    const readYears = vi.fn(async (id: string) => ({
      entry_id: id, series: [{
        ...cost(id, [12, 13]),
        money_year: id === a && difference === 'money year' ? 2024 : 2025,
        capacity_basis: id === a && difference === 'capacity basis' ? 'input_electric' : 'output_electric',
      }],
      left_out: [],
    }))
    mount([a, b], { readYears })
    expect(await screen.findByText('No price chart: at least two entries with comparable prices are needed.')).toBeTruthy()
    expect(screen.queryByText(/is lower than/)).toBeNull()
    expect(screen.getByRole('table', { name: 'Compare figures' })).toBeTruthy()
  })

it('rounds display noise in a comparison figure', async () => {
  const [first, ...rest] = entries
  vi.mocked(shelvesApi.read).mockResolvedValue({
    ...shelves,
    entries: [{ ...first, figures: first.figures.map(figure => figure.label === 'Overnight cost'
      ? { ...figure, value: 1383305.9000000001 }
      : figure) }, ...rest],
  })
  mount([a, b])

  const table = await screen.findByRole('table', { name: 'Compare figures' })
  const displayed = new Intl.NumberFormat().format(1383305.9)
  expect(within(table).getByText(`${displayed} EUR/MW`)).toBeTruthy()
})

it('keeps both displayed values distinct when the comparison finds a difference', async () => {
  const values = [1000000, 1000000.004]
  vi.mocked(shelvesApi.read).mockResolvedValue({
    ...shelves,
    entries: entries.slice(0, 2).map((entry, index) => ({
      ...entry,
      figures: entry.figures.map(figure => figure.label === 'Overnight cost'
        ? { ...figure, value: values[index], money_year: 2025 }
        : figure),
    })),
  })
  mount([a, b])

  const table = await screen.findByRole('table', { name: 'Compare figures' })
  const row = within(table).getByRole('row', { name: /Overnight cost/ })
  expect(within(row).getByText('Different')).toBeTruthy()
  for (const value of values) {
    expect(within(row).getByText(`${new Intl.NumberFormat().format(value)} EUR/MW`)).toBeTruthy()
  }
})

it('excludes a split SOFC investment beside a whole gas engine plant', async () => {
  const sofc = 'pack:sofc'
  const gas = 'pack:gas-genset'
  vi.mocked(shelvesApi.read).mockResolvedValue({ ...shelves, entries: [
    { ...example(sofc, 'Solid-oxide fuel cell', 2025), figures: [
      { label: 'Solid-oxide fuel cell stack overnight cost', pack_key: 'sofc.stack.overnight', value: 801481.9, unit: 'EUR/MW' },
      { label: 'Solid-oxide fuel cell balance of plant overnight cost', pack_key: 'sofc.bop.overnight', value: 1870124.3, unit: 'EUR/MW' },
    ] },
    { ...example(gas, 'Gas engine plant', 2025), figures: [
      { label: 'Gas genset (gas engine plant) overnight cost', pack_key: 'gas-genset.investment.overnight', value: 633170.7, unit: 'EUR/MW' },
    ] },
  ] })
  mount([sofc, gas], { readYears: async id => ({
    entry_id: id, left_out: [], series: [{ ...cost(id, id === sofc ? [801481.9, 801481.9] : [633170.7, 633170.7]), unit: 'EUR/MW' }],
  }) })
  expect(await screen.findByText('Solid-oxide fuel cell: The price of this entry is split into parts, so it is not in the chart.')).toBeTruthy()
  expect(screen.queryByText(/Central projection/)).toBeNull()
})

it('shows shipped fuel-cell figure labels and the direct-comparison hint', async () => {
  const sofc = 'pack:sofc'
  const pemfc = 'pack:pemfc'
  const sofcEfficiency = "Solid-oxide fuel cell (SOFC, natural gas) electric efficiency, average over a stack's life"
  const pemfcEfficiency = 'Low-temperature PEM fuel cell (hydrogen) electric efficiency at full load'
  vi.mocked(shelvesApi.read).mockResolvedValue({ ...shelves, entries: [
    { ...example(sofc, 'Solid-oxide fuel cell (SOFC, natural gas)', 2025), figures: [
      { label: sofcEfficiency, value: 0.6, unit: 'per unit', money_year: null, pack_key: 'sofc.stack.efficiency' },
    ] },
    { ...example(pemfc, 'Low-temperature PEM fuel cell (hydrogen)', 2025), figures: [
      { label: pemfcEfficiency, value: 0.5, unit: 'per unit', money_year: null, pack_key: 'pemfc.stack.efficiency' },
    ] },
  ] })
  mount([sofc, pemfc])

  const table = await screen.findByRole('table', { name: 'Compare figures' })
  const row = within(table).getByRole('row', { name: /Stack efficiency/ })
  expect(within(row).getByText('Not directly comparable')).toBeTruthy()
  expect(within(row).getByText(sofcEfficiency)).toBeTruthy()
  expect(within(row).getByText(pemfcEfficiency)).toBeTruthy()
})
