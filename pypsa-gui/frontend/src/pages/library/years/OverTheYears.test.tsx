// @vitest-environment jsdom
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import { yearsApi, type YearsAnswer, type YearSeries } from './api'
import { OverTheYears } from './OverTheYears'

const central: YearSeries = {
  id: 'example-central', quantity: 'price', label: 'Example study', unit: 'EUR/MWh', money_year: 2026,
  source: 'Example institute', source_year: 2028, country: 'DE', group: 'studies', licence: 'Example licence',
  points: [
    { year: 2030, value: 100, kind: 'published', low: 85, high: null },
    { year: 2032, value: 105, kind: 'between', low: null, high: null },
    { year: 2035, value: null, kind: 'published', low: null, high: null },
    { year: 2040, value: -15, kind: 'published', low: null, high: null },
  ],
  notes: ['Example interpolation note'],
}
const extra = (id: string, label: string, changes: Partial<YearSeries> = {}): YearSeries => ({
  ...central, id, label, ...changes,
})
const data: YearsAnswer = {
  entry_id: 'outlook:example', series: [
    central,
    extra('same', 'Example same basis', { country: 'FR', group: 'operators' }),
    extra('currency-year', 'Example different year', { money_year: 2020, country: 'GB', source_year: 2024 }),
    extra('unit', 'Example different unit', { unit: 'GBP/MWh' }),
    extra('efficiency', 'Example efficiency', { quantity: 'efficiency', unit: '%', money_year: null,
      points: [{ year: 2030, value: 0.35, kind: 'published', low: null, high: null }] }),
  ], left_out: [{ what: 'Example outcome', why: 'Example omission' }],
}

const stages = [2030, 2035, 2040]
function mount(props: Partial<Parameters<typeof OverTheYears>[0]> = {}) {
  const user = userEvent.setup()
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const values = {
    scope: 'example-reader', entryId: data.entry_id, stageYears: stages, today: 2031,
    read: vi.fn().mockResolvedValue(data), ...props,
  }
  const node = (next = values) => <QueryClientProvider client={query}><OverTheYears {...next} /></QueryClientProvider>
  const rendered = render(node())
  return { user, rerender: (next: typeof props) => rendered.rerender(node({ ...values, ...next })) }
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('Library values over the years', () => {
  it('reads the authorized entry with an encoded id and abort signal', async () => {
    const signal = new AbortController().signal
    const get = vi.spyOn(client, 'get').mockResolvedValue({ data })
    await expect(yearsApi.read('outlook:example/a', signal)).resolves.toEqual(data)
    expect(get).toHaveBeenCalledWith('/library/shelves/outlook%3Aexample%2Fa/years', { signal, skipErrorToast: true })
  })

  it('keeps interpolation and gaps distinct and draws a negative price without a partial band', async () => {
    const { user } = mount()
    expect(await screen.findByText('Example institute · 2028 · Prices of 2026')).toBeTruthy()
    expect(screen.getByText('Example omission', { exact: false })).toBeTruthy()
    const chart = screen.getByRole('group', { name: 'Example study' })
    expect(chart.querySelector('[data-year="2032"]')?.getAttribute('data-kind')).toBe('between')
    expect(chart.querySelector('[data-year="2032"]')?.getAttribute('r')).toBe('0')
    expect(chart.querySelector('[data-source-line="projection:between"] circle')?.getAttribute('r')).toBe('3')
    expect(chart.querySelector('[data-year="2040"] title')?.textContent).toContain('-15 EUR/MWh')
    expect(chart.querySelector('[data-year-band]')).toBeNull()
    await user.click(screen.getByRole('button', { name: /table|show values/i }))
    const rows = within(screen.getByRole('table', { name: 'Example study by year' })).getAllByRole('row')
    expect(rows.find(row => row.textContent?.startsWith('2032'))?.textContent).toContain('Between published years')
    expect(rows.find(row => row.textContent?.startsWith('2035'))?.textContent).toBe('2035–––Published')
    expect(screen.getByRole('radio', { name: 'Low' })).toBeTruthy()
    expect(screen.queryByRole('radio', { name: 'High' })).toBeNull()
  })

  it('labels ranges according to the origin of their bounds', async () => {
    const series = extra('range-origins', 'Example estimate with ranges', {
      capacity_basis: 'input_electric',
      points: [
        { year: 2030, value: 100, kind: 'published', low: 85, high: 110, range_kind: 'assumed' },
        { year: 2040, value: 105, kind: 'published', low: 93, high: 121, range_kind: 'published' },
        { year: 2050, value: 109, kind: 'published', range_kind: null },
      ],
    })
    mount({ read: async () => ({ ...data, series: [series] }) })
    expect(await screen.findByText('Assumed range: 2030.')).toBeTruthy()
    expect(screen.getByText('Published range: 2040.')).toBeTruthy()
    expect(screen.getByText('Capacity basis: per MW of electrical input.')).toBeTruthy()
    expect(screen.queryByText(/range: .*2050/)).toBeNull()
  })

  it('filters the grouped sources and compares only matching units and money years', async () => {
    const { user } = mount()
    await user.click(await screen.findByRole('button', { name: 'Show all sources' }))
    const incompatible = screen.getByRole('checkbox', { name: /Example different year/ })
    await user.click(incompatible)
    expect(incompatible).toHaveProperty('checked', false)
    expect(screen.getByText("Other money year, can't be drawn together.")).toBeTruthy()
    const wrongUnit = screen.getByRole('checkbox', { name: /Example different unit/ })
    await user.click(wrongUnit)
    expect(wrongUnit).toHaveProperty('checked', false)
    await user.click(screen.getByRole('checkbox', { name: /Example same basis/ }))
    expect(document.querySelector('[data-source-line="same"]')).toBeTruthy()
    expect(document.querySelector('[data-source-line="currency-year"]')).toBeNull()
    expect(document.querySelector('[data-source-line="unit"]')).toBeNull()
    await user.selectOptions(screen.getByRole('combobox', { name: 'Country' }), 'GB')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Source year' }), '2024')
    expect(screen.queryByRole('checkbox', { name: /Example same basis/ })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Make Example different year the main source' }))
    expect(screen.getByText('Example institute · 2024 · Prices of 2020')).toBeTruthy()
    expect(document.querySelector('[data-source-line="same"]')).toBeNull()
  })

  it('refuses to mix costs per MW of input and output', async () => {
    const cost = extra('input', 'Input investment', {
      quantity: 'investment', unit: 'EUR/MW', capacity_basis: 'input_electric',
    })
    const output = extra('output', 'Output investment', {
      quantity: 'investment', unit: 'EUR/MW', capacity_basis: 'output_electric',
    })
    const { user } = mount({ read: async () => ({ ...data, series: [cost, output] }) })
    await user.click(await screen.findByRole('button', { name: 'Show all sources' }))
    const differentBasis = screen.getByRole('checkbox', { name: /Output investment/ })
    await user.click(differentBasis)
    expect(differentBasis).toHaveProperty('checked', false)
    expect(document.querySelector('[data-source-line="output"]')).toBeNull()
  })

  it('keeps assumed values and assumed low or high bounds distinct from publications', async () => {
    const estimate = extra('estimate', 'Example assumption', {
      points: [{ year: 2030, value: 100, kind: 'assumed' }],
    })
    const { user } = mount({ read: async () => ({ ...data, series: [estimate] }) })
    const chart = await screen.findByRole('group', { name: 'Example assumption' })
    expect(chart.querySelector('path[data-year="2030"][data-kind="assumed"] title')?.textContent).toContain('Assumed')
    expect(screen.queryByText('One published year.')).toBeNull()
    await user.click(screen.getByRole('button', { name: /table|show values/i }))
    expect(within(screen.getByRole('table')).getByText('Assumed')).toBeTruthy()
  })

  it.each(['Low', 'High'])('labels an assumed %s bound in chart and table', async mode => {
    const study = extra('range', 'Example range', {
      points: [{ year: 2030, value: 100, kind: 'published', low: 85, high: 110, range_kind: 'assumed' }],
    })
    const { user } = mount({ read: async () => ({ ...data, series: [study] }) })
    await user.click(await screen.findByRole('radio', { name: mode }))
    const point = document.querySelector('[data-year="2030"] title')
    expect(point?.textContent).toContain('Assumed')
    expect(point?.textContent).toContain(mode === 'Low' ? '85 EUR/MWh' : '110 EUR/MWh')
    expect(screen.queryByText('One published year.')).toBeNull()
    await user.click(screen.getByRole('button', { name: /table|show values/i }))
    expect(within(screen.getByRole('table')).getByText('Assumed')).toBeTruthy()
  })

  it('shows a read error and retries to a genuine empty result', async () => {
    const read = vi.fn().mockRejectedValueOnce(new Error('Example offline'))
      .mockResolvedValueOnce({ ...data, series: [] })
    const { user } = mount({ read })
    expect(await screen.findByText('Could not read values over the years.')).toBeTruthy()
    expect(screen.queryByText('No values over the years.')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No values over the years.')).toBeTruthy()
  })

  it('holds the last earlier value instead of joining it to a future publication', async () => {
    const { user } = mount()
    await user.click(await screen.findByRole('radio', { name: 'Constant' }))
    expect(screen.getAllByText('Held at the 2030 value.').length).toBeGreaterThan(0)
    expect(document.querySelector('[data-year="2040"] title')?.textContent).toContain('100 EUR/MWh')
    expect(document.querySelector('[data-year-line="held"]')).toBeTruthy()
  })

  it('has individual points for a single publication and excludes editing in view only', async () => {
    mount({ viewOnly: 'Example view-only access', onUse: vi.fn(),
      read: async () => ({ ...data, series: [data.series[4]] }) })
    expect(await screen.findByText('One published year.')).toBeTruthy()
    expect(screen.getByText('Example view-only access')).toBeTruthy()
    expect(screen.queryByRole('radio', { name: 'Own' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Use' })).toBeNull()
  })

  it('keeps own rates and precise keyboard edits across quantity and entry changes', async () => {
    const onUse = vi.fn()
    const next = { ...data, entry_id: 'outlook:other' }
    const read = async (id: string) => id === next.entry_id ? next : data
    const { user, rerender } = mount({ onUse, read })
    await user.click(await screen.findByRole('radio', { name: 'Own' }))
    await user.type(screen.getByLabelText('Annual rate (%)'), 'Example')
    await user.click(screen.getByRole('button', { name: 'Apply annual rate' }))
    expect(screen.getByRole('alert').textContent).toContain('greater than −100%')
    await user.clear(screen.getByLabelText('Annual rate (%)'))
    await user.type(screen.getByLabelText('Annual rate (%)'), '-100')
    await user.click(screen.getByRole('button', { name: 'Apply annual rate' }))
    expect(screen.getByRole('alert').textContent).toContain('greater than −100%')
    await user.clear(screen.getByLabelText('Annual rate (%)'))
    await user.type(screen.getByLabelText('Annual rate (%)'), '-2')
    await user.click(screen.getByRole('button', { name: 'Apply annual rate' }))
    const point = screen.getByRole('slider', { name: /2035/ })
    expect(Number(point.getAttribute('aria-valuenow'))).toBeCloseTo(90.39207968, 8)
    const values = screen.getByRole('radiogroup', { name: 'Quantity' })
    const efficiencyChoice = within(values).getByRole('radio', { name: 'Efficiency' })
    efficiencyChoice.focus()
    await user.keyboard(' ')
    expect(screen.getByRole('radio', { name: 'Efficiency' })).toHaveProperty('checked', true)
    await user.click(screen.getByRole('radio', { name: 'Own' }))
    const efficiency = screen.getByRole('slider', { name: /2030/ })
    efficiency.focus()
    await user.keyboard('{ArrowUp}{Enter}')
    expect(Number(efficiency.getAttribute('aria-valuenow'))).toBeCloseTo(0.36)
    rerender({ entryId: next.entry_id })
    await screen.findByRole('radio', { name: 'Price' })
    rerender({ entryId: data.entry_id })
    await user.click(await screen.findByRole('radio', { name: 'Price' }))
    await user.click(screen.getByRole('radio', { name: 'Own' }))
    expect(screen.getByLabelText('Annual rate (%)')).toHaveProperty('value', '-2')
    await user.click(screen.getByRole('button', { name: 'Use' }))
    expect(onUse).toHaveBeenCalledOnce()
    const delivered = onUse.mock.calls[0][0] as readonly { year: number; kind: string; value: number }[]
    const annual = delivered.find(point => point.year === 2035)
    expect(annual?.kind).toBe('yours')
    expect(annual?.value).toBeCloseTo(90.39207968, 8)
  })
})
