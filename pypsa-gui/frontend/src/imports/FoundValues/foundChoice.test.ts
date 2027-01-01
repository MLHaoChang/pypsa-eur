import { describe, expect, it } from 'vitest'
import { initialIds, reconcileIds, visibleSelection } from './foundChoice'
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
