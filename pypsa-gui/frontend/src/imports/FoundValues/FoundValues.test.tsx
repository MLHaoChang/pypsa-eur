import { fireEvent, render, screen } from '@testing-library/react'
import { useLayoutEffect, useRef, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { FoundValues } from './FoundValues'
import type { FoundList } from './foundTypes'

const found: FoundList = { values: [{ id: 'new-id', group: 'g', target: 'x', label: 'Capacity', value: '10', unit: 'MW', currency: null, money_year: null, now: null, now_known: false, place: { sheet: 'Example', row: 2 }, quote: 'Example value', state: 'new', ticked: true, notes: [] }], left_out: [], counts: {} }

describe('FoundValues', () => {
  it('shows the row label and numeric source location to sighted users', () => {
    const row = { ...found.values[0], label: 'Nameplate power', place: { page: 4 } }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={() => {}} />)
    expect(screen.getByText('Nameplate power')).toBeTruthy()
    expect(screen.getByRole('cell', { name: 'Page 4' })).toBeTruthy()
  })

  it('sends exactly selected ids and values once on apply', () => {
    const onApply = vi.fn()
    render(<FoundValues found={found} onApply={onApply} />)
    expect((screen.getByRole('checkbox', { name: /Use Capacity/ }) as HTMLInputElement).checked).toBe(true)
    const button = screen.getByRole('button', { name: 'Use 1 values' })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(onApply).toHaveBeenCalledTimes(1)
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', kind: 'file' }])
  })

  it('applies once for a double activation, then allows a deliberate retry after completion', async () => {
    const onApply = vi.fn()
    render(<FoundValues found={found} onApply={onApply} />)
    const button = screen.getByRole('button', { name: 'Use 1 values' })
    fireEvent.click(button, { detail: 1 })
    await Promise.resolve()
    fireEvent.click(button, { detail: 2 })
    expect(onApply).toHaveBeenCalledTimes(1)
    await vi.waitFor(() => expect((button as HTMLButtonElement).getAttribute('aria-disabled')).toBeNull())
    fireEvent.click(button)
    await vi.waitFor(() => expect(onApply).toHaveBeenCalledTimes(2))
  })

  it('drops a selected row that refreshes to same under its stable id', () => {
    const onApply = vi.fn()
    const firstRefreshedPaint = vi.fn()
    function RefreshExample({ refreshed }: { refreshed: boolean }) {
      const root = useRef<HTMLDivElement>(null)
      useLayoutEffect(() => {
        if (refreshed) firstRefreshedPaint(root.current?.querySelector<HTMLInputElement>('input[type=checkbox]')?.checked)
      }, [refreshed])
      const row = refreshed ? { ...found.values[0], state: 'same' as const, now: '10', now_known: true } : found.values[0]
      return <div ref={root}><FoundValues found={{ ...found, values: [row] }} onApply={onApply} /></div>
    }
    const { rerender } = render(<RefreshExample refreshed={false} />)
    rerender(<RefreshExample refreshed />)
    expect(firstRefreshedPaint).toHaveBeenCalledWith(false)
    expect(screen.getByText(/1 selections were removed/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Use 0 values' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Use 0 values' }))
    expect(onApply).not.toHaveBeenCalled()
  })

  it('keeps generated invalid row controls unique when their candidate id collides', () => {
    const onApply = vi.fn()
    const valid = { ...found.values[0], id: 'invalid-row-2', label: 'Example valid row' }
    const invalid = { ...found.values[0], id: '', label: 'Example invalid row' }
    render(<FoundValues found={{ ...found, values: [valid, invalid] }} onApply={onApply} />)
    const rows = screen.getAllByRole('checkbox', { name: /Use Example/ }) as HTMLInputElement[]
    expect(rows).toHaveLength(2)
    expect(rows[0].getAttribute('aria-label')).not.toBe(rows[1].getAttribute('aria-label'))
    expect(rows[1].disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'invalid-row-2', kind: 'file' }])
  })

  it('displays ordinary Unicode line and paragraph separators as visible markers', () => {
    const row = { ...found.values[0], quote: 'first\u2028second\u2029third' }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={() => {}} />)
    expect(screen.getByText(/first⟦U\+2028⟧second⟦U\+2029⟧third/)).toBeTruthy()
  })

  it('treats different target property orders as the same conflict group', () => {
    const onApply = vi.fn()
    const rows = [
      { ...found.values[0], id: 'conflict-x', target: { class: 'Generator', field: 'p_nom' }, state: 'conflict' as const, ticked: false, value: '12' },
      { ...found.values[0], id: 'conflict-y', target: { field: 'p_nom', class: 'Generator' }, state: 'conflict' as const, ticked: false, value: '13' },
    ]
    render(<FoundValues found={{ ...found, values: rows }} onApply={onApply} />)
    const checks = screen.getAllByRole('checkbox', { name: /Choose a value to resolve this conflict/ })
    fireEvent.click(checks[0])
    fireEvent.click(checks[1])
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'conflict-y', kind: 'file' }])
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
    expect(onApply).toHaveBeenCalledWith([{ id: 'conflict-b', kind: 'file' }])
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
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', kind: 'file' }])
  })

  it('counts but never applies values past the 2,000 row cap', () => {
    const onApply = vi.fn()
    const start = performance.now()
    const values = Array.from({ length: 2003 }, (_, i) => ({ ...found.values[0], id: `row-${i}`, label: `Value ${i}` }))
    render(<FoundValues found={{ ...found, values }} onApply={onApply} />)
    expect(performance.now() - start).toBeLessThan(2000)
    expect(screen.getByText(/2,003 values found/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Use 2,000 values' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Use 2,000 values' }))
    expect(onApply).toHaveBeenCalledTimes(1)
    expect(onApply.mock.calls[0][0]).toHaveLength(2000)
    expect(onApply.mock.calls[0][0].some((item: { id: string }) => item.id === 'row-2000')).toBe(false)
  })

  it('keeps a malformed row visible without crashing and prevents applying a missing id', () => {
    const malformed = { id: '', label: null, place: null, state: 'odd', value: '<b>plain text</b>' }
    render(<FoundValues found={{ values: [malformed as never], left_out: [], counts: {} }} onApply={() => {}} />)
    expect(screen.getByRole('checkbox', { name: /Unnamed value/ })).toBeTruthy()
    expect(screen.getByText('Location not available')).toBeTruthy()
    expect((screen.getByRole('checkbox', { name: /Unnamed value/ }) as HTMLInputElement).disabled).toBe(true)
    expect(screen.getAllByText('<b>plain text</b>')).toHaveLength(2)
  })

  it('shows left-outs even without matched values, with reason and source location', () => {
    render(<FoundValues found={{ values: [], left_out: [{ reason: 'unmapped', source: { filename: 'Example.xlsx', sheet: 'Inputs', cell: 'B8', sha256: 'secret-digest' }, item: { label: 'Mystery row' } }], counts: {} }} onApply={() => {}} />)
    fireEvent.click(screen.getByText('Left out (1)'))
    expect(screen.getByText('Mystery row')).toBeTruthy()
    expect(screen.getByText(/No matching project field was found/)).toBeTruthy()
    expect(screen.getByText(/Example.xlsx, Inputs, B8/)).toBeTruthy()
    expect(screen.queryByText(/secret-digest/)).toBeNull()
  })

  it('bounds long labels and quotes and displays invisible characters as signs', () => {
    const long = { ...found.values[0], label: 'L'.repeat(250), quote: `${'Q'.repeat(590)}\u202e\t` }
    render(<FoundValues found={{ ...found, values: [long] }} onApply={() => {}} />)
    expect(screen.getByRole('checkbox', { name: /^Use L{200}/ }).getAttribute('aria-label')?.length).toBeLessThan(240)
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(screen.getByText(/⟦U\+202E⟧.*⟦U\+0009⟧/)).toBeTruthy()
  })

  it('lets a person choose a supplied suggestion with its explicit unit and reason', () => {
    const onApply = vi.fn()
    const row = { ...found.values[0], value: null, suggestion: { value: '12', unit: 'kW', reason: 'Use the schedule recommendation' } }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={onApply} />)
    expect(screen.getByText(/Use the schedule recommendation/)).toBeTruthy()
    expect(screen.getByText(/12 kW/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Use suggestion' }))
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', kind: 'suggestion' }])
  })

  it('shows source currency and money year beside the quoted file value', () => {
    const row = { ...found.values[0], currency: 'EUR', money_year: 2024 }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={() => {}} />)
    expect(screen.getByRole('cell', { name: /Example value MW EUR \(2024\)/ })).toBeTruthy()
  })

  it('prints invisible control signs in suggestion metadata before choosing it', () => {
    const row = { ...found.values[0], value: null, suggestion: { value: '12', unit: 'kW', reason: 'Schedule\u202e note' } }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={() => {}} />)
    expect(screen.getByText(/Schedule⟦U\+202E⟧ note/)).toBeTruthy()
  })

  it('does not invent a suggestion when the row has no suggestion field', () => {
    const onApply = vi.fn()
    render(<FoundValues found={found} onApply={onApply} />)
    expect(screen.queryByRole('button', { name: 'Use suggestion' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', kind: 'file' }])
  })

  it('allows an own number only within the explicit range and marks it Yours', () => {
    const onApply = vi.fn()
    const row = { ...found.values[0], value: null, allowed: { min: 2, max: 20, unit: 'kW' } }
    render(<FoundValues found={{ ...found, values: [row] }} onApply={onApply} />)
    fireEvent.change(screen.getByRole('textbox', { name: 'Your value for Capacity' }), { target: { value: '10.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use your value for Capacity' }))
    expect(screen.getByText('Yours')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'new-id', kind: 'yours', value: '10.5', unit: 'kW' }])
  })

  it('shows a distinct project unit only when the contract supplies it', () => {
    const withUnit = { ...found.values[0], now: '5', now_known: true, project_unit: 'kW' }
    const { unmount } = render(<FoundValues found={{ ...found, values: [withUnit] }} onApply={() => {}} />)
    expect(screen.getByRole('cell', { name: '5 kW' })).toBeTruthy()
    unmount()
    const withoutUnit = { ...found.values[0], now: '5', now_known: true, project_unit: undefined }
    render(<FoundValues found={{ ...found, values: [withoutUnit] }} onApply={() => {}} />)
    const cell = screen.getByRole('cell', { name: '5' })
    expect(cell.textContent).toBe('5 ')
  })

  it('omits own-number entry when no allowed range is provided', () => {
    render(<FoundValues found={found} onApply={() => {}} />)
    expect(screen.queryByRole('textbox', { name: 'Your value for Capacity' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Use your value for Capacity' })).toBeNull()
  })

  it('drops stale own and suggestion choices and drafts but preserves unrelated selections', () => {
    const onApply = vi.fn()
    const own = { ...found.values[0], id: 'own-id', label: 'Own', value: null, allowed: { min: 1, max: 20, unit: 'MW' }, ticked: false }
    const suggested = { ...found.values[0], id: 'suggested-id', label: 'Suggested', value: null, suggestion: { value: '8', unit: 'kW', reason: 'Recommended' }, ticked: false }
    const other = { ...found.values[0], id: 'other-id', label: 'Other' }
    const { rerender } = render(<FoundValues found={{ values: [own, suggested, other], left_out: [], counts: {} }} onApply={onApply} />)
    fireEvent.change(screen.getByRole('textbox', { name: 'Your value for Own' }), { target: { value: '10' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use your value for Own' }))
    fireEvent.click(screen.getByRole('button', { name: 'Use suggestion' }))
    const changedOwn = { ...own, allowed: { min: 15, max: 20, unit: 'MW' } }
    const changedSuggestion = { ...suggested, suggestion: null }
    rerender(<FoundValues found={{ values: [changedOwn, changedSuggestion, other], left_out: [], counts: {} }} onApply={onApply} />)
    expect(screen.getByRole('status').textContent).toContain('2 selections were removed')
    expect((screen.getByRole('textbox', { name: 'Your value for Own' }) as HTMLInputElement).value).toBe('')
    fireEvent.click(screen.getByRole('button', { name: 'Use 1 values' }))
    expect(onApply).toHaveBeenCalledWith([{ id: 'other-id', kind: 'file' }])
  })

  it('clamps pagination after a filtered refresh', () => {
    const rows = Array.from({ length: 1001 }, (_, i) => ({ ...found.values[0], id: `id-${i}`, label: i === 1000 ? 'Only match' : `Example ${i}` }))
    function Harness() {
      const [filter, setFilter] = useState('')
      return <FoundValues found={{ values: rows, left_out: [], counts: {} }} onApply={() => {}} filter={filter} onFilter={setFilter} />
    }
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: 'Next rows' }))
    expect(screen.getByRole('checkbox', { name: /Use Only match/ })).toBeTruthy()
    fireEvent.change(screen.getByRole('textbox', { name: 'Filter values' }), { target: { value: 'Only match' } })
    expect(screen.getByRole('checkbox', { name: /Use Only match/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Next rows' })).toBeNull()
  })

  it('clamps the active page when refreshed data has fewer pages', () => {
    const many = Array.from({ length: 1001 }, (_, i) => ({ ...found.values[0], id: `refresh-${i}`, label: `Example ${i}` }))
    const { rerender } = render(<FoundValues found={{ values: many, left_out: [], counts: {} }} onApply={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Next rows' }))
    expect(screen.getByRole('checkbox', { name: /Use Example 1000/ })).toBeTruthy()
    const fewer = Array.from({ length: 20 }, (_, i) => ({ ...found.values[0], id: `short-${i}`, label: `Short ${i}` }))
    rerender(<FoundValues found={{ values: fewer, left_out: [], counts: {} }} onApply={() => {}} />)
    expect(screen.getByRole('checkbox', { name: /Use Short 0/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Next rows' })).toBeNull()
  })

  it('shows file content as text and uses units on both sides', () => {
    render(<FoundValues found={found} onApply={() => {}} />)
    expect(screen.getByText(/10 MW/)).toBeTruthy()
    expect(screen.getByText(/Example value MW/)).toBeTruthy()
    expect(screen.getByText(/The server uses its own current list/)).toBeTruthy()
  })
})
