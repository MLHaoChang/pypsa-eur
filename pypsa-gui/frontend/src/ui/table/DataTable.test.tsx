// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import type { Column, DataTableProps } from '../contracts'
import { DataTable } from './DataTable'

type Row = { id: string; name: string; size: number | string | null; stage?: number; own?: string }
const rows: Row[] = [
  { id: 'a', name: 'Example A', size: 10, stage: 12, own: 'Yours' },
  { id: 'b', name: 'Example B', size: 9, stage: 15, own: 'Followed' },
  { id: 'c', name: '<b>x</b>', size: null },
  { id: 'd', name: 'Example D', size: 100 },
  { id: 'e', name: 'Example E', size: 10 },
]
const name: Column<Row> = { id: 'name', label: 'Name', value: row => row.name }
const size: Column<Row> = {
  id: 'size', label: 'Size', value: row => row.size, unit: 'MW', align: 'end', sortable: true,
  missingReason: () => 'Example run pending',
}
const stage: Column<Row> = { id: 'stage', label: '2045', value: row => row.stage ?? null }
const defaults: DataTableProps<Row> = {
  label: 'Example data', rows, columns: [name, size], rowId: row => row.id,
  empty: { text: 'No examples yet' },
}

it.each([
  ['58: Busbars', 'Voltage', { columns: [name, { ...size, label: 'Voltage', unit: 'kV', edit: { input: { type: 'number' } } }] }],
  ['57: Units', 'Size', {}],
  ['51: Equipment by year', '2045', { columns: [name, size, { ...stage, current: true }] }],
  ['75: Library', 'Name', {
    columns: [{ ...name, show: (row: Row) => <a href="#example">{row.name}</a> }, size],
    select: { ids: ['a'], onSelect: vi.fn(), several: true },
  }],
  ['83: Compare', 'Size', { rowKind: (row: Row) => row.id === 'a' ? 'different' as const : undefined }],
  ['91: Scenarios', 'Source', { columns: [name, size, { id: 'source', label: 'Source', value: (row: Row) => row.own ?? null }] }],
] satisfies [string, string, Partial<DataTableProps<Row>>][])('renders the %s example with its %s heading', (label, heading, props) => {
  render(<DataTable {...defaults} {...props} label={label} />)
  const table = screen.getByRole('table', { name: label })
  expect(within(table).getByRole('columnheader', { name: new RegExp(heading) }).getAttribute('scope')).toBe('col')
  if (label.startsWith('75')) {
    expect((within(table).getByRole('checkbox', { name: /Example A/ }) as HTMLInputElement).checked).toBe(true)
    expect(within(table).getByRole('link', { name: 'Example A' }).getAttribute('href')).toBe('#example')
  }
  if (label.startsWith('83')) expect(within(table).getByText('Different')).toBeTruthy()
  if (label.startsWith('51')) expect(within(table).getByText('2045').closest('th')?.getAttribute('data-current')).not.toBeNull()
  if (label.startsWith('91')) expect(within(table).getByText('Followed')).toBeTruthy()
})

it('sorts numbers stably with missing last in both directions and retains header focus', () => {
  render(<DataTable {...defaults} />)
  const button = screen.getByRole('button', { name: /sort by size/i })
  const order = () => screen.getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell')[0].textContent)
  button.focus()
  fireEvent.click(button)
  expect(order()).toEqual(['Example B', 'Example A', 'Example E', 'Example D', '<b>x</b>'])
  expect(button.closest('th')?.getAttribute('aria-sort')).toBe('ascending')
  expect(document.activeElement).toBe(button)
  fireEvent.click(button)
  expect(order()).toEqual(['Example D', 'Example A', 'Example E', 'Example B', '<b>x</b>'])
  expect(button.closest('th')?.getAttribute('aria-sort')).toBe('descending')
  expect(document.activeElement).toBe(button)
})

it('orders mixed cell types consistently and retains real zero and negative numbers', () => {
  const examples: Row[] = [
    { id: 'a', name: 'Example text', size: '19' },
    { id: 'b', name: 'Example two', size: 2 },
    { id: 'c', name: 'Example ten', size: 10 },
    { id: 'd', name: 'Example zero', size: 0 },
    { id: 'e', name: 'Example negative', size: -2 },
    { id: 'f', name: 'Example missing', size: null },
  ]
  render(<DataTable {...defaults} rows={examples} />)
  fireEvent.click(screen.getByRole('button', { name: /sort by size/i }))
  const order = screen.getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell')[0].textContent)
  expect(order).toEqual(['Example negative', 'Example zero', 'Example two', 'Example ten', 'Example text', 'Example missing'])
  expect(screen.getByRole('cell', { name: '0' })).toBeTruthy()
})

it('treats a negative cap as zero and reports the number of hidden rows', () => {
  render(<DataTable {...defaults} cap={-1} />)
  expect(screen.getByText(/showing 0 of 5 rows/i)).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
  expect(screen.queryByText('No examples yet')).toBeNull()
})

it('draws caller-controlled sorting and gives the linked stage its own action', () => {
  const onSort = vi.fn()
  const onOpen = vi.fn()
  render(<DataTable {...defaults} columns={[name, { ...stage, onOpen, sortable: true }]}
    sort={{ by: { columnId: 'stage', down: true }, onSort }} />)
  fireEvent.click(screen.getByRole('button', { name: '2045' }))
  fireEvent.click(screen.getByRole('button', { name: /sort by 2045/i }))
  expect(onOpen).toHaveBeenCalledTimes(1)
  expect(onSort).toHaveBeenCalledWith({ columnId: 'stage', down: false })
  expect(screen.getAllByRole('row')[1].textContent).toContain('Example A')
  expect(screen.getByRole('columnheader', { name: /2045/ }).getAttribute('aria-sort')).toBe('descending')
})

it('keeps totals last, excludes them from counting and selection, and reports the cap', () => {
  const onSelect = vi.fn()
  render(<DataTable {...defaults} rows={[{ id: 'total', name: 'Example total', size: -10 }, ...rows]}
    rowKind={row => row.id === 'total' ? 'total' : undefined}
    select={{ ids: ['total'], onSelect, several: true }} cap={2} />)
  fireEvent.click(screen.getByRole('button', { name: /sort by size/i }))
  expect(screen.getByText(/showing 2 of 5 rows/i)).toBeTruthy()
  const rendered = screen.getAllByRole('row').slice(1)
  expect(rendered.map(row => within(row).getAllByRole('cell')[1].textContent)).toEqual(['Example B', 'Example A', 'Example total'])
  expect(within(rendered[2]).queryByRole('checkbox')).toBeNull()
  fireEvent.click(within(rendered[0]).getByRole('checkbox'))
  expect(onSelect).toHaveBeenCalledWith(['b'])
})

it('keeps a text-only table native and shows missing reasons and literal text', () => {
  render(<DataTable {...defaults} />)
  const table = screen.getByRole('table', { name: 'Example data' })
  expect(table.tagName).toBe('TABLE')
  expect(screen.queryByRole('grid')).toBeNull()
  const cell = within(table).getByRole('cell', { name: 'Example run pending' })
  expect(cell.textContent).toContain('–')
  expect(screen.getByText('<b>x</b>')).toBeTruthy()
  expect(table.querySelector('b')).toBeNull()
})

it('shows empty actions and switches to an accessible pending state', () => {
  const add = vi.fn()
  const { rerender } = render(<DataTable {...defaults} rows={[]} empty={{ text: 'No examples yet', action: { label: 'Add an example', onClick: add } }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Add an example' }))
  expect(add).toHaveBeenCalledTimes(1)
  expect(screen.getByText('No examples yet')).toBeTruthy()
  rerender(<DataTable {...defaults} rows={[]} loading />)
  expect(screen.getByRole('region', { name: 'Example data', busy: true })).toBeTruthy()
  expect(screen.getByRole('status').textContent).toContain('Loading')
  expect(screen.queryByText('No examples yet')).toBeNull()
})

it('shows a retryable error above stale rows and uses it instead of empty', () => {
  const retry = vi.fn()
  const error = 'Example read failed'
  const { rerender } = render(<DataTable {...defaults} error={error} onRetry={retry} />)
  expect(screen.getByRole('alert').textContent).toContain(error)
  expect(screen.getByText('Example A')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(retry).toHaveBeenCalledTimes(1)
  rerender(<DataTable {...defaults} error={error} rows={[]} />)
  expect(screen.getByRole('alert').textContent).toContain(error)
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  expect(screen.queryByText('No examples yet')).toBeNull()
})

it('announces stale figures and read-only reason with the table', () => {
  const { rerender } = render(<DataTable {...defaults} outOfDate="Example inputs changed" readOnly="Example run in progress" />)
  expect(screen.getByRole('status', { name: 'Out of date. Example inputs changed' })).toBeTruthy()
  expect(screen.getByRole('table', { name: 'Example data', description: 'Out of date Example inputs changed Example run in progress' })).toBeTruthy()
  expect(screen.getByText('Example A')).toBeTruthy()
  rerender(<DataTable {...defaults} />)
  expect(screen.queryByRole('status')).toBeNull()
})

it('draws a virtual window of a 1,000-row table with the sticky leading column', () => {
  const example = Array.from({ length: 1000 }, (_, i) => ({ id: String(i), name: `Example ${i}`, size: i }))
  const columns = [name, ...Array.from({ length: 11 }, (_, i) => ({ ...size, id: String(i), label: `Size ${i}` }))]
  const started = performance.now()
  render(<DataTable {...defaults} rows={example} columns={columns} total={1020} />)
  expect(performance.now() - started).toBeLessThan(2000)
  const table = screen.getByRole('table', { name: 'Example data' })
  const visible = within(table).getAllByRole('row')
  expect(visible.length).toBeGreaterThan(2)
  expect(visible.length).toBeLessThan(100)
  expect(table.getAttribute('aria-rowcount')).toBe('1021')
  expect(visible[1].getAttribute('aria-rowindex')).toBe('2')
  expect(within(table).getByRole('columnheader', { name: 'Name' }).classList.contains('sticky')).toBe(true)
  expect(screen.getByText(/showing 1,000 of 1,020 rows/i)).toBeTruthy()
})
