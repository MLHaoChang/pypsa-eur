import { describe, expect, it } from 'vitest'
import type { ValueFlowConfig } from '../../api/types'
import { STREAM_WORDS } from '../results/investment/businessCaseWords'
import {
  SPLIT_STREAM_WORDS, splitProblemWords, addSplit, normalisedSplits, removeSplit, setSharePct, splitsReady, streamLabel, streamOptions, totalPct,
} from './splitsModel'

const base: ValueFlowConfig = { participants: [{ id: 'site', name: 'S', role: 'site_owner' }] }

describe('splitsModel (K4)', () => {
  it('offers the whole bill, each item, the connection and the export revenue', () => {
    expect(streamOptions({ tariff_items: [{ id: 'energy', kind: 'energy', default_payee: 'retailer',
                                            stream: 'energy_import' }] }).map(o => o.id))
      .toEqual(['bill', 'bill:energy', 'connection', 'export_price'])
    expect(streamLabel('bill:energy')).toBe('Energy bill: one item')
  })

  it('labels every stream from the bill\'s own words, never a key (rule 33)', () => {
    const ctx = { tariff_items: [{ id: 'energy', kind: 'energy', default_payee: 'retailer',
                                   stream: 'energy_import' }] }
    for (const id of ['bill', 'connection', 'export_price'] as const) {
      expect(SPLIT_STREAM_WORDS[id]).toBeTruthy()
      expect(SPLIT_STREAM_WORDS[id]).not.toMatch(/_/)
    }
    expect(SPLIT_STREAM_WORDS.bill.startsWith(STREAM_WORDS.bill)).toBe(true)
    expect(streamOptions(ctx).map(o => o.label)).toEqual([
      'Energy bill (all items)', 'Energy bill: energy import', 'Network capacity charge', 'Export sales'])
    expect(splitProblemWords('stream connection is split twice', ctx)).toBe('Network capacity charge: It is split twice.')
    expect(splitProblemWords('split names bill item peak, which the import tariff does not have (items: [])', ctx))
      .toBe('Energy bill: one item: The import tariff has no such item.')
  })

  it('words a bill-item split with no import tariff (UX 56)', () => {
    expect(splitProblemWords('split names bill item peak, but the project has no import tariff'))
      .toBe('A split names a bill item, but the project has no import tariff. Remove that split.')
  })

  it('words every server split refusal with the stream label and board names, no keys or raw numbers (UX 50)', () => {
    const ctx = { tariff_items: [{ id: 'energy', kind: 'energy', default_payee: 'retailer',
                                   stream: 'energy_import' }] }
    const names = { tenant: 'Tenant Ltd' }
    const cases: [string, string][] = [
      ['split of bill: tenant is not a participant', 'Energy bill (all items): Tenant Ltd is not a party on this board.'],
      ['split of bill:energy: ghost is not a participant',
        'Energy bill: energy import: ghost is not a party on this board.'],
      ['split of connection: Tenant  is named twice (trimmed, case-insensitive)',
        'Network capacity charge: Tenant Ltd is named twice.'],
      ['split of export_price: the hub allocation key already splits the shared sources; use one or the other',
        "Export sales: The energy hub's allocation key already shares this stream. Use one or the other."],
      ['Value error, split shares must sum to 1, got 0.85', 'Each split must sum to 100 %.'],
      ['Value error, each share is between 0 and 1', 'Each share must be between 0 % and 100 %.'],
      ['Value error, unknown split stream bill:: bill, bill:<item_id>, connection or export_price',
        'A split names a stream this project does not have.'],
    ]
    for (const [raw, words] of cases) {
      const out = splitProblemWords(raw, ctx, names)
      expect(out).toBe(words)
      expect(out).not.toMatch(/bill:\S|export_price|got \d/)
    }
  })

  it('adds a split with the site holding it all, once per stream', () => {
    const one = addSplit(base, 'bill', 'site')
    expect(one.splits).toEqual([{ stream: 'bill', shares: { site: 1 } }])
    expect(addSplit(one, 'bill', 'site')).toBe(one)
    expect(removeSplit(one, 'bill').splits).toEqual([])
  })

  it('edits shares in percent, drops an emptied cell and gates on 100 %', () => {
    let c = addSplit(base, 'bill', 'site')
    c = setSharePct(c, 'bill', 'site', 70)
    expect(splitsReady(c)).toBe(false)
    expect(totalPct(c.splits![0])).toBe(70)
    c = setSharePct(c, 'bill', 'tenant', 30)
    expect(splitsReady(c)).toBe(true)
    c = setSharePct(c, 'bill', 'tenant', null)
    expect(c.splits![0].shares).toEqual({ site: 0.7 })
    expect(splitsReady(setSharePct(c, 'bill', 'x', 130))).toBe(false)
  })

  it('puts the float residue on the last party so the shares sum to exactly 1', () => {
    let c = addSplit(base, 'connection', 'site')
    c = setSharePct(c, 'connection', 'site', 33.33)
    c = setSharePct(c, 'connection', 'a', 33.33)
    c = setSharePct(c, 'connection', 'b', 33.34)
    const out = normalisedSplits(c).splits![0].shares
    expect(Object.values(out).reduce((x, y) => x + y, 0)).toBe(1)
    expect(out.b).toBeCloseTo(0.3334, 12)
  })

  it('reads a bill item by the ledger\'s stream words, as section 7 and the business case do (UX 50)', () => {
    const streams = ['energy_import', 'network_energy', 'network_capacity', 'demand_charge', 'retail_fixed', 'tax']
    const ctx = { tariff_items: streams.map((st, i) => ({ id: `item_${i}`, kind: 'energy', default_payee: 'x', stream: st })) }
    for (const [i, st] of streams.entries()) {
      const label = streamLabel(`bill:item_${i}`, ctx)
      expect(label).toBe(`${STREAM_WORDS.bill}: ${STREAM_WORDS[st].toLowerCase()}`)
      expect(label).not.toMatch(/item_|_/)
    }
  })

  it('numbers two items on one stream and falls back to one fixed sentence for an unmapped clause', () => {
    const two = { tariff_items: [{ id: 'a', kind: 'energy', default_payee: 'x', stream: 'energy_import' },
                                 { id: 'b', kind: 'energy', default_payee: 'x', stream: 'energy_import' }] }
    expect(streamLabel('bill:b', two)).toBe('Energy bill: energy import (2)')
    expect(splitProblemWords('split of connection: some new backend clause 0.85', two))
      .toBe('Network capacity charge: this split cannot be saved as it is.')
  })
})
