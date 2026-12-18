import { describe, expect, it } from 'vitest'
import type { CommercialConfig, LibraryItemRef, UpdateEntry } from '../../../api/types'
import { buildUpdate, STALE_WORDS, mergedItem, OTHER_FIELD, showValue, updateFieldWords, updateRefusalWords, updateRows, wouldChange } from './libraryUpdates'
import { StaleEditError } from '../../../api/commercial'

const ref = (kind: LibraryItemRef['kind'], version: number): LibraryItemRef =>
  ({ kind, id: 'x', version, hash: String(version).repeat(64) })
const entry = (slot: UpdateEntry['slot'], changes: UpdateEntry['changes'], contract_id: string | null = null): UpdateEntry => ({
  slot, contract_id, pinned: ref(slot === 'contract' ? 'contract' : slot === 'tariff' ? 'tariff' : 'connection_agreement', 1),
  latest: ref(slot === 'contract' ? 'contract' : slot === 'tariff' ? 'tariff' : 'connection_agreement', 2), changes })
const ch = (key: string, old: unknown, nw: unknown) =>
  ({ key, old, new: nw, present_old: old !== undefined, present_new: nw !== undefined })

describe('rows', () => {
  it('words a contract field as the editor does and marks an edited one kept', () => {
    const e = entry('contract', [ch('price', 60, 65), ch('tenor_years', 15, 20)], 'ppa_lib1')
    const rows = updateRows(e, { type: 'ppa', kind: 'pay_as_produced', price: 60, tenor_years: 12 })
    expect(rows.map(r => [r.key, r.old, r.new, r.kept, r.stays])).toEqual([['price', '60', '65', false, '60'], ['tenor_years', '15', '20', true, '12']])
    expect(rows[0].label).not.toBe('price')
    expect(wouldChange(rows)).toBe(true)
  })
  it('offers no change when every changed field is the user\'s', () => {
    const e = entry('contract', [ch('price', 60, 65)], 'c')
    expect(wouldChange(updateRows(e, { type: 'ppa', kind: 'pay_as_produced', price: 70 }))).toBe(false)
  })
  it('words a connection field with the 7a label', () => {
    const rows = updateRows(entry('connection', [ch('import_cap_mw', 5, 8)]), { import_cap_mw: 5 })
    expect(rows[0].label).toBe('import cap (MW)')
  })
  it('shows lists and objects in one line', () => {
    expect(showValue(['a', 'b'])).toBe('a, b')
    expect(showValue([{ a: 1 }, { a: 2 }])).toBe('2 entries')
    expect(showValue(null)).toBe('(not set)')
    expect(showValue({ a: 1, secret: 'x' })).toBe('(changed)')
  })
})

describe('labels', () => {
  it('names a field with no editor word generically, never by its stored key', () => {
    const e = entry('contract', [ch('internal_flag', 1, 2)], 'c')
    const rows = updateRows(e, { type: 'ppa', kind: 'pay_as_produced', internal_flag: 1 })
    expect(rows[0].label).toBe(OTHER_FIELD)
    expect(rows[0].label).not.toContain('internal_flag')
    expect(updateRows(entry('connection', [ch('zz', 1, 2)]), {})[0].label).toBe(OTHER_FIELD)
    expect(updateRows(entry('tariff', [ch('zz', 1, 2)]), {})[0].label).toBe(OTHER_FIELD)
  })
})

describe('merge, per kind', () => {
  it('contract: a changed field is replaced, an edited one stays, the pin moves by version and hash', () => {
    const e = entry('contract', [ch('price', 60, 65), ch('tenor_years', 15, 20), ch('seller', undefined, 'New BV')], 'ppa_lib1')
    const cur = { id: 'ppa_lib1', type: 'ppa', price: 60, tenor_years: 12, library_ref: e.pinned }
    const m = mergedItem(e, cur)
    expect(m).toMatchObject({ price: 65, tenor_years: 12, seller: 'New BV', id: 'ppa_lib1' })
    expect((m.library_ref as LibraryItemRef)).toEqual(e.latest)
  })
  it('a key the latest version dropped is removed unless the user changed it', () => {
    const e = entry('contract', [ch('floor', 3, undefined)], 'c')
    expect(mergedItem(e, { floor: 3 })).not.toHaveProperty('floor')
    expect(mergedItem(e, { floor: 4 })).toHaveProperty('floor', 4)
  })
  it('connection: patch holds the merged agreement and keeps the user\'s cap', () => {
    const e = entry('connection', [ch('import_cap_mw', 5, 8), ch('curtailment_hours_per_year', 10, 20)])
    const stored = { connection: { kind: 'firm', import_cap_mw: 6, curtailment_hours_per_year: 10, available_from: '2027-01-01', library_ref: e.pinned } } as CommercialConfig
    const b = buildUpdate(stored, e)
    expect(b.stale).toBe(false)
    if (!b.stale) expect(b.patch.connection).toMatchObject({ import_cap_mw: 6, curtailment_hours_per_year: 20, library_ref: e.latest })
  })
  it('tariff: re-points the ref and leaves no inline copy', () => {
    const e = entry('tariff', [ch('name', 'a', 'b')])
    const b = buildUpdate({ poc_link: 'p', import_tariff_ref: e.pinned } as CommercialConfig, e)
    expect(b).toEqual({ stale: false, patch: { import_tariff_ref: e.latest, import_tariff: null, import_tariff_id: null } })
  })
})

describe('compare-and-swap, tariff and connection', () => {
  it('a tariff or connection pin that moved is stale', () => {
    const t = entry('tariff', [ch('name', 'a', 'b')])
    expect(buildUpdate({ poc_link: 'p', import_tariff_ref: ref('tariff', 2) } as CommercialConfig, t)).toEqual({ stale: true })
    expect(buildUpdate({ poc_link: 'p', import_tariff_ref: { ...t.pinned, hash: 'f'.repeat(64) } } as CommercialConfig, t)).toEqual({ stale: true })
    expect(buildUpdate({ poc_link: 'p' } as CommercialConfig, t)).toEqual({ stale: true })
    const c = entry('connection', [ch('import_cap_mw', 5, 8)])
    const conn = (r: LibraryItemRef | null) => ({ poc_link: 'p', connection: { kind: 'firm', import_cap_mw: 5, available_from: 'x', library_ref: r } }) as unknown as CommercialConfig
    expect(buildUpdate(conn(ref('connection_agreement', 2)), c)).toEqual({ stale: true })
    expect(buildUpdate(conn({ ...c.pinned, hash: 'f'.repeat(64) }), c)).toEqual({ stale: true })
    expect(buildUpdate(conn(null), c)).toEqual({ stale: true })
    expect(buildUpdate({ poc_link: 'p' } as CommercialConfig, c)).toEqual({ stale: true })
  })
})

describe('compare-and-swap on the pin', () => {
  const e = entry('contract', [ch('price', 60, 65)], 'c1')
  const cfg = (r: LibraryItemRef | null) => ({ poc_link: 'p', contracts: [{ id: 'c1', type: 'ppa', library_ref: r }] }) as unknown as CommercialConfig
  it('a pin moved since the list was read is stale: nothing is built', () => {
    expect(buildUpdate(cfg(ref('contract', 2)), e)).toEqual({ stale: true })
    expect(buildUpdate(cfg({ ...e.pinned, hash: 'f'.repeat(64) }), e)).toEqual({ stale: true })
    expect(buildUpdate(cfg(null), e)).toEqual({ stale: true })
    expect(buildUpdate(null, e)).toEqual({ stale: true })
  })
  it('a contract removed since is stale; the others are untouched on success', () => {
    expect(buildUpdate({ poc_link: 'p', contracts: [] } as unknown as CommercialConfig, e)).toEqual({ stale: true })
    const two = { poc_link: 'p', contracts: [{ id: 'c0', price: 1 }, { id: 'c1', price: 60, library_ref: e.pinned }] } as unknown as CommercialConfig
    const b = buildUpdate(two, e)
    if (b.stale) throw new Error('stale')
    expect(b.patch.contracts).toEqual([{ id: 'c0', price: 1 }, { id: 'c1', price: 65, library_ref: e.latest }])
  })
})

describe('stale words', () => {
  it('are two sentences: the list is refreshed, then nothing was updated', () => {
    for (const w of Object.values(STALE_WORDS)) expect(w).toMatch(/The list is refreshed\. Nothing was updated\.$/)
  })
})

describe('updateRefusalWords', () => {
  const err = (loc: unknown[], msg: string) => ({ response: { data: { detail: [{ loc, msg }] } } })
  it('words a connection field by the editor label, and a required one as a missing field', () => {
    const words = updateFieldWords('connection')
    const bad = updateRefusalWords(err(['body', 'commercial', 'connection', 'import_cap_mw'], 'Input should be greater than 0'), words)
    expect(bad).toBe('Not updated: the import cap in the new version is not valid.')
    expect(bad).not.toMatch(/import_cap_mw|Input should/)
    expect(updateRefusalWords(err(['body', 'connection', 'import_cap_mw'], 'Field required'), words))
      .toBe('Not updated: the new version needs its import cap first.')
  })
  it('falls back to one sentence for an unknown field, no detail, or no loc, and keeps the stale words', () => {
    const generic = 'Not updated: the server refused the new version. Check the item and try again.'
    const words = updateFieldWords('connection')
    expect(updateRefusalWords(err(['x', 'unknown_key'], 'boom'), words)).toBe(generic)
    expect(updateRefusalWords({}, words)).toBe(generic)
    expect(updateRefusalWords(new StaleEditError('moved'), words)).toBe(STALE_WORDS.project)
  })
})
