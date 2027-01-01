import { describe, expect, it } from 'vitest'
import { bulkIds, initialIds, normalizeFoundList, ownNumberFault, overrideIsCurrent, reconcileIds, visibleSelection } from './foundChoice'
import type { FoundRow } from './foundTypes'

const row = (id: string, state: FoundRow['state'], ticked = false): FoundRow => ({
  id, group: 'g', target: id, label: id, value: 'v', unit: 'MW', currency: null,
  money_year: null, now: null, now_known: false, place: { sheet: 'S', row: 3 }, quote: 'q',
  state, ticked, notes: [],
})

describe('FoundValues selection', () => {
  it('starts only new and ordinary replacements selected', () => {
    expect(initialIds(['new', 'same', 'replaces', 'replaces_typed', 'not_confirmed', 'quote_not_found', 'conflict'].map((s, i) => row(String(i), s as FoundRow['state'], true))))
      .toEqual(['0', '2'])
  })

  it('bulk selects only safe default states', () => {
    const rows = ['new', 'same', 'replaces', 'replaces_typed', 'not_confirmed', 'quote_not_found', 'conflict'].map((state, i) => row(String(i), state as FoundRow['state']))
    expect(bulkIds(rows)).toEqual(['0', '2'])
  })

  it('normalizes malformed fields and caps incoming rows at 2,000', () => {
    const malformed = { id: '', label: undefined, place: null, state: 'unexpected', value: 'ok', target: 't' }
    const result = normalizeFoundList({ values: [malformed], left_out: [], counts: {} })
    expect(result.values[0]).toMatchObject({ id: 'invalid-row-1', label: 'Unnamed value', place: {}, state: 'not_confirmed' })
    const large = normalizeFoundList({ values: Array.from({ length: 2003 }, (_, i) => ({ ...row(String(i), 'new') })), left_out: [], counts: {} })
    expect(large.values).toHaveLength(2000)
    expect(large.overflow).toBe(3)
  })

  it('allows only finite own numbers within the provided unit-specific range', () => {
    const allowed = { min: 2, max: 20, unit: 'MW' }
    expect(ownNumberFault('10.5', allowed)).toBeNull()
    expect(ownNumberFault('1', allowed)).toBe('belowMin')
    expect(ownNumberFault('21', allowed)).toBe('aboveMax')
    expect(ownNumberFault('1,234', allowed)).toBe('ambiguous')
    expect(ownNumberFault('1e1', allowed)).toBeNull()
    expect(ownNumberFault('1e999', allowed)).toBe('invalid')
    expect(ownNumberFault('1'.repeat(31), allowed)).toBe('tooLong')
  })

  it('disables own-number entry if the contract has no allowed range', () => {
    expect(ownNumberFault('10', undefined)).toBe('notAllowed')
  })

  it('preserves backend group and state counts', () => {
    const counts = { generator: { values: 3, left_out: 1, new: 1, same: 1, replaces_typed: 1 }, load: { values: 2, left_out: 0, replaces: 2 } }
    expect(normalizeFoundList({ values: [], left_out: [], counts }).counts).toEqual(counts)
  })

  it('invalidates an own override when range, unit or mode changes', () => {
    const base = row('x', 'replaces_typed')
    const choice = { kind: 'yours' as const, value: '10', unit: 'MW', range: { min: 1, max: 20, unit: 'MW' }, suggestion: null }
    expect(overrideIsCurrent({ ...base, allowed: choice.range }, choice)).toBe(true)
    expect(overrideIsCurrent({ ...base, allowed: { min: 15, max: 20, unit: 'MW' } }, choice)).toBe(false)
    expect(overrideIsCurrent({ ...base, allowed: { min: 1, max: 20, unit: 'kW' } }, choice)).toBe(false)
    expect(overrideIsCurrent({ ...base, allowed: null }, choice)).toBe(false)
  })

  it('invalidates a suggestion override when the offer changes or disappears', () => {
    const base = row('x', 'not_confirmed')
    const choice = { kind: 'suggestion' as const, value: '8', unit: 'kW', reason: 'Suggested', range: null }
    expect(overrideIsCurrent({ ...base, suggestion: choice }, choice)).toBe(true)
    expect(overrideIsCurrent({ ...base, suggestion: { ...choice, value: '9' } }, choice)).toBe(false)
    expect(overrideIsCurrent({ ...base, suggestion: null }, choice)).toBe(false)
  })

  it('keeps an explicitly selected typed overwrite when filtered and reports it', () => {
    const rows = [row('typed', 'replaces_typed')]
    expect(visibleSelection(['typed'], rows, [])).toEqual({ ids: ['typed'], hidden: 1 })
  })

  it('drops a changed identity and keeps unchanged selections', () => {
    expect(reconcileIds(['same', 'old'], ['same', 'new'])).toEqual({ ids: ['same'], dropped: 1 })
  })

  it('select all excludes conflicts and other rows that need a look', () => {
    expect(initialIds(['new', 'replaces', 'conflict', 'not_confirmed'].map((s, i) => row(String(i), s as FoundRow['state']))))
      .toEqual(['0', '1'])
  })
})
