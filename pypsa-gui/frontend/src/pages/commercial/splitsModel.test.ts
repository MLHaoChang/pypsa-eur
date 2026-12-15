import { describe, expect, it } from 'vitest'
import type { ValueFlowConfig } from '../../api/types'
import {
  addSplit, normalisedSplits, removeSplit, setSharePct, splitsReady, streamLabel, streamOptions, totalPct,
} from './splitsModel'

const base: ValueFlowConfig = { participants: [{ id: 'site', name: 'S', role: 'site_owner' }] }

describe('splitsModel (K4)', () => {
  it('offers the whole bill, each item, the connection and the export revenue', () => {
    expect(streamOptions({ tariff_items: [{ id: 'energy', kind: 'energy', default_payee: 'retailer',
                                            stream: 'energy_import' }] }).map(o => o.id))
      .toEqual(['bill', 'bill:energy', 'connection', 'export_price'])
    expect(streamLabel('bill:energy')).toBe('Bill item · energy')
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
})
