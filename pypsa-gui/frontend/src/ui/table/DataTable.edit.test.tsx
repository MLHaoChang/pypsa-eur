// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { Column, DataTableProps } from '../contracts'
import { DataTable } from './DataTable'

beforeEach(() => {
  // Keep user-event delays moving while making the scroll debounce drainable.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
})

afterEach(() => {
  try {
    cleanup()
    // TanStack's scroll reset can outlive unmount. Run it while jsdom is still available.
    vi.runOnlyPendingTimers()
  } finally {
    vi.useRealTimers()
  }
})

type Row = { name: string; size: number; locked?: boolean; fault?: string }
const rows: Row[] = Array.from({ length: 6 }, (_, i) => ({ name: `Example ${i + 1}`, size: i + 10 }))
const name: Column<Row> = { id: 'name', label: 'Name', value: row => row.name, edit: { input: { type: 'text' } } }
const size: Column<Row> = {
  id: 'size', label: 'Size', value: row => row.size, edit: {
    input: { type: 'number' },
    can: row => row.locked ? 'Example cell is locked' : true,
    fault: row => row.fault,
  },
}
const defaults: DataTableProps<Row> = {
  label: 'Example assets', rows, columns: [name, size], rowId: row => row.name,
  empty: { text: 'No examples' },
}
const cell = (name: string) => screen.getByRole('gridcell', { name })
const focus = (node: HTMLElement) => act(() => node.focus())
const paste = (target: EventTarget, text: string) =>
  fireEvent.paste(target as HTMLElement, { clipboardData: { getData: () => text } })

it('edits by keyboard, rejects invalid numbers, then accepts a decimal comma and advances', async () => {
  const onEdit = vi.fn()
  const user = userEvent.setup()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  await user.tab()
  expect(document.activeElement).toBe(cell('Example 1'))
  await user.keyboard('{ArrowRight}bad{Enter}')
  const input = screen.getByRole('textbox', { name: 'Size' }) as HTMLInputElement
  expect(input.value).toBe('bad')
  expect(input.getAttribute('aria-invalid')).toBe('true')
  expect(screen.getByRole('alert').textContent).toMatch(/number/i)
  expect(onEdit).not.toHaveBeenCalled()
  await user.clear(input)
  await user.type(input, '2,5{Enter}')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: '2.5' }])
  expect(document.activeElement).toBe(cell('11'))
  expect(cell('10').textContent).toBe('10')
})

it('cancels with Escape, keeps a tabbed edit, and offers row actions by keyboard', async () => {
  const onEdit = vi.fn()
  const onOpenRow = vi.fn()
  const user = userEvent.setup()
  render(<DataTable {...defaults} onEdit={onEdit} onOpenRow={onOpenRow} />)
  focus(cell('Example 1'))
  await user.keyboard('{Enter}X{Escape}')
  expect(document.activeElement).toBe(cell('Example 1'))
  expect(onEdit).not.toHaveBeenCalled()
  await user.keyboard('Z{Tab}')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'name', text: 'Z' }])
  expect(document.activeElement).toBe(cell('10'))
  await user.tab()
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Open Example 1' }))
  await user.keyboard('{Enter}')
  expect(onOpenRow).toHaveBeenCalledExactlyOnceWith('Example 1')
})

it('shows the authoritative value after a refusal and describes the affected cell', () => {
  const onEdit = vi.fn()
  const { rerender } = render(<DataTable {...defaults} onEdit={onEdit} />)
  fireEvent.keyDown(cell('10'), { key: '7' })
  fireEvent.keyDown(screen.getByRole('textbox', { name: 'Size' }), { key: 'Enter' })
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: '7' }])
  rerender(<DataTable {...defaults} onEdit={onEdit} rows={[{ ...rows[0], fault: 'Example change was refused' }, ...rows.slice(1)]} />)
  const refused = screen.getByRole('gridcell', { name: /10/ })
  expect(refused.textContent).toContain('10')
  expect(within(refused).getByRole('alert').textContent).toBe('Example change was refused')
  expect(screen.queryByRole('gridcell', { name: '7' })).toBeNull()
})

it('sends a block as one edit on the real clipboard gesture, including WebKit body retargeting', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  focus(cell('Example 1'))
  paste(document.body, 'Example pasted\t22\nExample next\t23')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([
    { rowId: 'Example 1', columnId: 'name', text: 'Example pasted' },
    { rowId: 'Example 1', columnId: 'size', text: '22' },
    { rowId: 'Example 2', columnId: 'name', text: 'Example next' },
    { rowId: 'Example 2', columnId: 'size', text: '23' },
  ])
})

it('fills five cells selected by keyboard and supports one value per selected row', async () => {
  const onEdit = vi.fn()
  const user = userEvent.setup()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  focus(cell('10'))
  await user.keyboard('{Shift>}{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{/Shift}')
  expect(screen.getAllByRole('gridcell', { selected: true })).toHaveLength(5)
  paste(document.activeElement!, '30')
  expect(onEdit).toHaveBeenNthCalledWith(1, rows.slice(0, 5).map(row => ({ rowId: row.name, columnId: 'size', text: '30' })))
  paste(document.activeElement!, '31\n32\n33\n34\n35')
  expect(onEdit).toHaveBeenNthCalledWith(2, rows.slice(0, 5).map((row, i) => ({ rowId: row.name, columnId: 'size', text: String(i + 31) })))
})

it('keeps totals outside a keyboard range and its clipboard contents', async () => {
  const user = userEvent.setup()
  const onEdit = vi.fn()
  render(<DataTable {...defaults} rows={[...rows.slice(0, 2), { name: 'Example total', size: 21 }]}
    onEdit={onEdit} rowKind={row => row.name === 'Example total' ? 'total' : undefined} />)
  focus(cell('10'))
  await user.keyboard('{Shift>}{ArrowDown}{ArrowDown}{/Shift}')
  expect(document.activeElement).toBe(cell('11'))
  const setData = vi.fn()
  fireEvent.copy(document.activeElement!, { clipboardData: { setData } })
  expect(setData).toHaveBeenCalledExactlyOnceWith('text/plain', '10\r\n11')
})

it('rejects an entire paste across locked, invalid or out-of-bounds cells', () => {
  const onEdit = vi.fn()
  const sample = [{ ...rows[0], locked: true }, ...rows.slice(1)]
  render(<DataTable {...defaults} rows={sample} onEdit={onEdit} />)
  focus(cell('Example 1'))
  paste(document.activeElement!, 'Example pasted\t23')
  expect(screen.getByRole('alert').textContent).toContain('Example cell is locked')
  focus(cell('Example 2'))
  paste(document.activeElement!, 'Example pasted\tbad')
  expect(screen.getByRole('alert').textContent).toMatch(/number/i)
  focus(cell('15'))
  paste(document.activeElement!, '21\t22\n23\t24')
  expect(screen.getByRole('alert').textContent).toMatch(/paste target/i)
  expect(onEdit).not.toHaveBeenCalled()
})

it('prevents typed and pasted edits while the whole table is read-only', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} readOnly="Example is view only" />)
  const target = cell('10')
  focus(target)
  fireEvent.keyDown(target, { key: '7' })
  expect(screen.queryByRole('textbox')).toBeNull()
  paste(target, '20')
  expect(screen.getByRole('alert').textContent).toContain('Example is view only')
  expect(onEdit).not.toHaveBeenCalled()
})

it('copies with optional headers, guards formulas, and leaves numeric negatives as numbers', async () => {
  const onEdit = vi.fn()
  const user = userEvent.setup()
  render(<DataTable {...defaults} rows={[{ name: '=Example', size: -12 }]} onEdit={onEdit} />)
  focus(cell('=Example'))
  await user.keyboard('{Shift>}{ArrowRight}{/Shift}')
  const setData = vi.fn()
  fireEvent.copy(document.activeElement!, { clipboardData: { setData } })
  expect(setData).toHaveBeenLastCalledWith('text/plain', "'=Example\t-12")
  await user.click(screen.getByRole('checkbox', { name: 'Include column headers' }))
  focus(cell('-12'))
  fireEvent.copy(document.activeElement!, { clipboardData: { setData } })
  expect(setData).toHaveBeenLastCalledWith('text/plain', "Name\tSize\r\n'=Example\t-12")
})

it('copies a plain table through a keyboard-accessible action with headers and guarded text', async () => {
  const user = userEvent.setup()
  render(<DataTable {...defaults} rows={[{ name: '=Example', size: -12 }]} />)
  expect(screen.getByRole('table', { name: 'Example assets' })).toBeTruthy()
  await user.click(screen.getByRole('checkbox', { name: 'Include column headers' }))
  const copy = screen.getByRole('button', { name: 'Copy table' })
  focus(copy)
  await user.keyboard('{Enter}')
  expect(await navigator.clipboard.readText()).toBe("Name\tSize\r\n'=Example\t-12")
  expect(document.activeElement).toBe(copy)
})

it('prompts with the cell count above 200, supports cancellation, and commits once on confirmation', () => {
  const onEdit = vi.fn()
  const sample = Array.from({ length: 101 }, (_, i) => ({ name: `Example ${i + 1}`, size: i }))
  render(<DataTable {...defaults} rows={sample} onEdit={onEdit} />)
  const target = cell('Example 1')
  focus(target)
  const block = sample.map((_, i) => `Paste ${i + 1}\t200`).join('\n')
  paste(target, block.split('\n').slice(0, 100).join('\n'))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(onEdit.mock.calls[0][0]).toHaveLength(200)
  onEdit.mockClear()
  paste(target, block)
  let dialog = screen.getByRole('dialog', { name: /202 cells/i })
  expect(onEdit).not.toHaveBeenCalled()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(onEdit).not.toHaveBeenCalled()
  paste(target, block)
  dialog = screen.getByRole('dialog', { name: /202 cells/i })
  fireEvent.click(within(dialog).getByRole('button', { name: 'Paste' }))
  expect(onEdit).toHaveBeenCalledTimes(1)
  expect(onEdit.mock.calls[0][0]).toHaveLength(202)
})

it('requires an explicit decimal or thousands value for an ambiguous typed comma', async () => {
  const onEdit = vi.fn()
  const user = userEvent.setup()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  focus(cell('10'))
  await user.keyboard('1,234{Enter}')
  expect(onEdit).not.toHaveBeenCalled()
  const input = screen.getByRole('textbox', { name: 'Size' }) as HTMLInputElement
  expect(input.value).toBe('1,234')
  expect(screen.getByRole('alert').textContent).toMatch(/1,234.*1234.*1\.234/)
  await user.clear(input)
  await user.type(input, '0,125{Enter}')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: '0.125' }])
})

it('rejects an ambiguous comma in an entire pasted block but accepts an unambiguous decimal comma', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const start = cell('Example 1')
  focus(start)
  paste(start, 'Example pasted\t1,234')
  expect(onEdit).not.toHaveBeenCalled()
  expect(screen.getByRole('alert').textContent).toMatch(/1,234.*1234.*1\.234/)
  paste(start, 'Example pasted\t12,5')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([
    { rowId: 'Example 1', columnId: 'name', text: 'Example pasted' },
    { rowId: 'Example 1', columnId: 'size', text: '12.5' },
  ])
})

it('refuses a paste when a checked row is beyond the table cap', () => {
  const onEdit = vi.fn()
  const onSelect = vi.fn()
  const { rerender } = render(<DataTable {...defaults} onEdit={onEdit} cap={2}
    select={{ ids: ['Example 5'], several: true, onSelect }} />)
  focus(cell('10'))
  paste(cell('10'), '99')
  expect(onEdit).not.toHaveBeenCalled()
  expect(screen.getByRole('alert').textContent).toMatch(/selected rows.*shown/i)
  rerender(<DataTable {...defaults} onEdit={onEdit} cap={2}
    select={{ ids: ['Example 2'], several: true, onSelect }} />)
  paste(cell('10'), '99')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 2', columnId: 'size', text: '99' }])
})

it('saves a typed edit before moving to another cell after virtual scrolling', () => {
  const onEdit = vi.fn()
  const sample = Array.from({ length: 150 }, (_, i) => ({ name: `Example ${i + 1}`, size: i + 10 }))
  render(<DataTable {...defaults} rows={sample} onEdit={onEdit} />)
  const start = cell('11')
  focus(start)
  fireEvent.keyDown(start, { key: '7' })
  fireEvent.change(screen.getByRole('textbox', { name: 'Size' }), { target: { value: '777' } })
  const scroll = screen.getByRole('grid').parentElement!
  fireEvent.scroll(scroll, { target: { scrollTop: 90 } })
  expect((screen.getByRole('textbox', { name: 'Size' }) as HTMLInputElement).value).toBe('777')
  const next = cell('100')
  fireEvent.mouseDown(next, { button: 0 })
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 2', columnId: 'size', text: '777' }])
  expect(document.activeElement).toBe(next)
  fireEvent.keyDown(next, { key: '6' })
  fireEvent.keyDown(screen.getByRole('textbox', { name: 'Size' }), { key: 'Enter' })
  expect(onEdit).toHaveBeenNthCalledWith(2, [{ rowId: 'Example 91', columnId: 'size', text: '6' }])
})

it.each(['0x10', '0b10', '0o10'])('refuses pasted nondecimal notation %s', text => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const target = cell('10')
  focus(target)
  paste(target, text)
  expect(onEdit).not.toHaveBeenCalled()
  expect(screen.getByRole('alert').textContent).toContain('Enter a valid number.')
})

it.each([['-1.25e2', '-1.25e2'], ['+0,125e1', '1.25']])('keeps decimal scientific notation %s', (text, expected) => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const target = cell('10')
  focus(target)
  paste(target, text)
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: expected }])
})

it('revalidates the visible target before committing a confirmed paste', () => {
  const onEdit = vi.fn()
  const sample = Array.from({ length: 101 }, (_, i) => ({ name: `Example ${i + 1}`, size: i }))
  const { rerender } = render(<DataTable {...defaults} rows={sample} onEdit={onEdit} />)
  const start = cell('Example 1')
  focus(start)
  paste(start, sample.map((_, i) => `Paste ${i + 1}\t200`).join('\n'))
  expect(screen.getByRole('dialog', { name: /202 cells/i })).toBeTruthy()
  rerender(<DataTable {...defaults} rows={sample} onEdit={onEdit} cap={2} />)
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Paste' }))
  expect(onEdit).not.toHaveBeenCalled()
  expect(screen.getByRole('alert').textContent).toMatch(/paste target is no longer available/i)
})

it('passes a pasted Unicode minus as a standard minus', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const target = cell('10')
  focus(target)
  paste(target, '−3')
  expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: '-3' }])
})

it('keeps an ambiguous editor open on blur and does not send unchanged numeric values', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const target = cell('10')
  fireEvent.doubleClick(target)
  let input = screen.getByRole('textbox', { name: 'Size' })
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(onEdit).not.toHaveBeenCalled()

  fireEvent.doubleClick(target)
  input = screen.getByRole('textbox', { name: 'Size' })
  fireEvent.change(input, { target: { value: '1,200' } })
  fireEvent.blur(input)
  expect(screen.getByRole('textbox', { name: 'Size' })).toBe(input)
  expect(screen.getByRole('alert').textContent).toMatch(/1,200.*1200.*1\.200/)
  expect(onEdit).not.toHaveBeenCalled()
})

it('keeps numeric infinity words on type and paste', () => {
  const onEdit = vi.fn()
  render(<DataTable {...defaults} onEdit={onEdit} />)
  const target = cell('10')
  fireEvent.doubleClick(target)
  const input = screen.getByRole('textbox', { name: 'Size' })
  fireEvent.change(input, { target: { value: 'Infinity' } })
  fireEvent.keyDown(input, { key: 'Enter' })
  focus(target)
  paste(target, '-∞')
  expect(onEdit.mock.calls).toEqual([
    [[{ rowId: 'Example 1', columnId: 'size', text: 'Infinity' }]],
    [[{ rowId: 'Example 1', columnId: 'size', text: '-∞' }]],
  ])
})

it('blocks a 300-cell paste with one ambiguity and commits a corrected block atomically', () => {
  const onEdit = vi.fn()
  const sample = Array.from({ length: 150 }, (_, i) => ({ name: `Example ${i + 1}`, size: i }))
  render(<DataTable {...defaults} rows={sample} onEdit={onEdit} />)
  const target = cell('Example 1')
  const block = sample.map((_, i) => `Paste ${i + 1}\t${i === 149 ? '1,200' : '0,28'}`).join('\n')
  focus(target)
  paste(target, block)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.getByRole('alert').textContent).toMatch(/1,200.*1200.*1\.200/)
  expect(onEdit).not.toHaveBeenCalled()
  paste(target, block.replace('1,200', '1 200'))
  const dialog = screen.getByRole('dialog', { name: /300 cells/i })
  expect(onEdit).not.toHaveBeenCalled()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Paste' }))
  expect(onEdit).toHaveBeenCalledExactlyOnceWith(sample.flatMap(({ name }, i) => [
    { rowId: name, columnId: 'name', text: `Paste ${i + 1}` },
    { rowId: name, columnId: 'size', text: i === 149 ? '1200' : '0.28' },
  ]))
})

it.each([[1.25, '1.250', '1.25', false], [1.125, '0,28', '0.28', true]] as const)(
  'shows the accepted reading when editing %s only after typing, without an alert', (size, text, readAs, writes) => {
    const onEdit = vi.fn()
    render(<DataTable {...defaults} rows={[{ name: 'Example 1', size }]} onEdit={onEdit} />)
    fireEvent.doubleClick(cell(String(size)))
    const input = screen.getByRole('textbox', { name: 'Size' })
    const message = `Read as ${readAs}, with a decimal point.`
    expect(screen.queryByText(/Read as/)).toBeNull()
    fireEvent.change(input, { target: { value: text } })
    const help = screen.getByText(message)
    expect(input.getAttribute('aria-describedby')).toBe(help.id)
    expect(input.getAttribute('aria-invalid')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(onEdit).not.toHaveBeenCalled()
    fireEvent.keyDown(input, { key: 'Enter' })
    if (writes) {
      expect(onEdit).toHaveBeenCalledExactlyOnceWith([{ rowId: 'Example 1', columnId: 'size', text: readAs }])
    } else {
      expect(onEdit).not.toHaveBeenCalled()
    }
  },
)
