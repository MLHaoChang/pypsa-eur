import { StrictMode } from 'react'
import { act, render, renderHook, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Term } from '../hubDesign/shared/Term'
import { SortHeader, TableSearchBox, useFilterableTable } from './useFilterableTable'

vi.mock('../../components/GuidedTour', () => ({
  useGuideField: (_key: string, fallback: string) => fallback,
}))

const rows = [
  { name: 'A', value: 2 }, { name: 'B', value: null }, { name: 'C', value: 1 },
  { name: 'D', value: Infinity }, { name: 'E', value: 2 }, { name: 'F', value: NaN },
  { name: 'G', value: undefined }, { name: 'H', value: -Infinity },
]
function useTable() {
  return useFilterableTable({
    rows, getValue: (row, key: 'value' | 'name') => row[key],
    getSearchText: row => row.name.toLowerCase() + (row.value === 2 ? ' wind' : ' sun'),
  })
}

describe('filter and sort', () => {
  it.each([
    [1, 'ascending', 'CAEBDFGH'],
    [2, 'descending', 'AECBDFGH'],
    [3, undefined, 'ABCDEFGH'],
  ] as const)('keeps ties stable and missing values last after %i clicks', (count, direction, order) => {
    const { result } = renderHook(useTable)
    for (let n = 0; n < count; n++) act(result.current.onSortClick('value'))
    expect(result.current.ariaSort('value')).toBe(direction)
    expect(result.current.rows.map(r => r.name).join('')).toBe(order)
  })

  it('keeps the filter when switching columns, and restores the sort after clearing it', () => {
    const { result } = renderHook(useTable)
    act(() => result.current.setSearch('  SUN '))
    act(result.current.onSortClick('value'))
    expect(result.current.rows.map(r => r.name)).toEqual(['C', 'B', 'D', 'F', 'G', 'H'])
    act(result.current.onSortClick('name'))
    expect(result.current.rows.map(r => r.name)).toEqual(['B', 'C', 'D', 'F', 'G', 'H'])
    act(() => result.current.setSearch(''))
    expect(result.current.rows).toEqual(rows)
  })

  it('cycles once per click even when StrictMode repeats the updater', () => {
    const { result } = renderHook(useTable, { wrapper: StrictMode })
    for (const dir of ['asc', 'desc', null]) {
      act(result.current.onSortClick('value'))
      expect(result.current.sortDir).toBe(dir)
    }
  })

  it('gives each search field a name independent of its placeholder', () => {
    render(<><TableSearchBox value="" onChange={vi.fn()} placeholder="Name" />
      <TableSearchBox value="" onChange={vi.fn()} label="Find a plant" /></>)
    expect(screen.getByRole('searchbox', { name: 'Filter the table' })).toBeTruthy()
    expect(screen.getByRole('searchbox', { name: 'Find a plant' })).toBeTruthy()
  })
})

function Table() {
  const { sortKey, sortDir, onSortClick } = useTable()
  return <table><thead><tr>
    {(['name', 'value'] as const).map(key => <SortHeader key={key} columnKey={key}
      label={key} sortKey={sortKey} sortDir={sortDir} onClick={onSortClick(key)} />)}
  </tr></thead></table>
}

it.each([true, false])('uses real keyboard controls with aria-sort on the column (strict %s)', async strict => {
  const user = userEvent.setup()
  render(strict ? <StrictMode><Table /></StrictMode> : <Table />)
  for (const name of ['name', 'value']) {
    await user.tab()
    const button = screen.getByRole('button', { name })
    const head = screen.getByRole('columnheader', { name })
    expect(document.activeElement).toBe(button)
    expect(button.getAttribute('type')).toBe('button')
    expect(button.hasAttribute('aria-sort')).toBe(false)
    for (const [key, dir] of [['{Enter}', 'ascending'], [' ', 'descending'], ['{Enter}', 'none']]) {
      await user.keyboard(key)
      expect(head.getAttribute('aria-sort')).toBe(dir)
    }
  }
})

it('keeps a Term tooltip independently reachable without sorting', async () => {
  const user = userEvent.setup()
  const sort = vi.fn()
  render(<table><thead><tr>
    <SortHeader columnKey="value" label="Severity"
      wrapButton={button => <Term k="fmea_severity">{button}</Term>} sortKey={null} sortDir={null} onClick={sort} title="Sort severity" />
  </tr></thead></table>)
  const button = screen.getByRole('button', { name: 'Severity' })
  expect(screen.getByTitle('Sort severity')).toBe(button)
  expect(button.querySelector('button,[tabindex]')).toBeNull()
  await user.tab()
  expect(document.activeElement).toBe(button)
  await user.tab()
  expect(screen.getByRole('tooltip')).toBeTruthy()
  await user.click(document.activeElement!)
  expect(sort).not.toHaveBeenCalled()
  await user.click(button)
  expect(sort).toHaveBeenCalledTimes(1)
})
