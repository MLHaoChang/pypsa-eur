import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { FoundValues } from './FoundValues'
import type { FoundList } from './foundTypes'

const found: FoundList = { values: [{ id: 'new-id', group: 'g', target: 'x', label: 'Capacity', value: '10', unit: 'MW', currency: null, money_year: null, now: null, now_known: false, place: { sheet: 'Example', row: 2 }, quote: 'Example value', state: 'new', ticked: true, notes: [] }], left_out: [], counts: {} }

describe('FoundValues', () => {
  it('sends exactly selected ids and values once on apply', () => {
    const onApply = vi.fn()
    render(<FoundValues found={found} onApply={onApply} />)
    expect((screen.getByRole('checkbox', { name: /Use Capacity/ }) as HTMLInputElement).checked).toBe(true)
    const button = screen.getByRole('button', { name: 'Use 1 values' })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(onApply).toHaveBeenCalledTimes(1)
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', value: '10' }])
  })

  it('requires an individual choice for conflicts and submits only one conflicting row', () => {
    const onApply = vi.fn()
    const conflictRows = [
      { ...found.values[0], id: 'conflict-a', target: { field: 'x' }, state: 'conflict' as const, ticked: false, value: '12' },
      { ...found.values[0], id: 'conflict-b', target: { field: 'x' }, state: 'conflict' as const, ticked: false, value: '13' },
    ]
    render(<FoundValues found={{ ...found, values: conflictRows }} onApply={onApply} />)
    fireEvent.click(screen.getAllByRole('checkbox', { name: /Use Capacity; Choose a value to resolve this conflict/ })[0])
    expect(screen.getByRole('button', { name: 'Use 1 values' })).toBeTruthy()
    fireEvent.click(screen.getAllByRole('checkbox', { name: /Use Capacity; Choose a value to resolve this conflict/ })[1])
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'conflict-b', value: '13' }])
  })

  it('keeps an explicitly selected typed overwrite counted across filtering', () => {
    const onApply = vi.fn()
    function Harness() {
      const [filter, setFilter] = useState('')
      return <FoundValues found={{ ...found, values: [{ ...found.values[0], state: 'replaces_typed', ticked: false }] }} onApply={onApply} filter={filter} onFilter={setFilter} />
    }
    render(<Harness />)
    fireEvent.click(screen.getByRole('checkbox', { name: /Use Capacity; Replaces your value/ }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Filter values' }), { target: { value: 'not-present' } })
    expect(screen.getByRole('status').textContent).toContain('1 selected values are outside the rows shown')
    expect(screen.getByRole('button', { name: 'Use 1 values' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', value: '10' }])
  })

  it('shows file content as text and uses units on both sides', () => {
    render(<FoundValues found={found} onApply={() => {}} />)
    expect(screen.getByText(/10 MW/)).toBeTruthy()
    expect(screen.getByText(/Example value MW/)).toBeTruthy()
    expect(screen.getByText(/The server uses its own current list/)).toBeTruthy()
  })
})
