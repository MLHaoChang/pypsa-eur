// The offsite PPA rule, one case table with the backend (SCU04 K7b, GK B plan
// condition 1): backend/tests/test_offsite_ppa_cases.py runs the same file through
// contracts.offsite_ppa_kind.
import { describe, expect, it } from 'vitest'
import TABLE from './offsitePpaCases.json'
import type { CommercialContract } from '../../api/types'
import { boardParty, CARD_FIELDS, cardLabel, offsiteCards, offsiteKind } from './offsitePpaCards'

describe('offsiteKind', () => {
  for (const c of TABLE.cases) {
    it(`${c.name}: ${c.expected ?? 'no card'}`, () => {
      expect(offsiteKind(c.contract as never)).toBe(c.expected)
    })
  }
})

const REF = { id: 'de_day_ahead', version: 2, hash: 'a'.repeat(64), source: 't' }
const PARTICIPANTS = [{ id: 'site', name: 'Main site' }, { id: 'dev', name: '' }]
const EXTERNALS = ['Retailer']

describe('offsiteCards', () => {
  it('names parties by the board, flags one not on it, and keeps missing values missing', () => {
    const cards = offsiteCards([
      { type: 'ppa', id: 'p1', kind: 'pay_as_produced', price: 60, tenor_years: 10, seller: 'dev',
        buyer: 'site', asset_ids: ['pv'] },
      { type: 'ppa', id: 'v1', kind: 'pay_as_produced', settlement: 'financial', price: 50,
        tenor_years: 10, seller: 'Wind Far BV', buyer: ' SITE ', asset_ids: ['w'], reference_price: REF,
        suspend_on_negative_price: null },
      { type: 'ppa', id: 's1', kind: 'sleeved', price: 55, tenor_years: 10, seller: 'dev', buyer: 'site',
        asset_ids: ['w'], sleeving_fee_eur_per_mwh: null, sleeving_party: 'retailer' },
      { type: 'cfd', id: 'c1', strike: 70, tenor_years: 15, asset_ids: ['pv'] },
    ] as CommercialContract[], PARTICIPANTS, EXTERNALS)
    expect(cards.map(c => [c.id, c.kind])).toEqual([['v1', 'financial'], ['s1', 'sleeved']])
    const [v, s] = cards
    expect(v.seller).toEqual({ name: 'Wind Far BV', onBoard: false })
    expect(v.buyer).toEqual({ name: 'Main site', onBoard: true })
    expect([v.reference, v.suspended, v.baseload]).toEqual([REF, true, false])
    expect(s.seller).toEqual({ name: 'dev', onBoard: true })          // unnamed: its id
    expect(s.sleevingParty).toEqual({ name: 'Retailer', onBoard: true })
    expect(s.sleevingFee).toBeNull()                                    // never 0
    expect([s.reference, s.suspended]).toEqual([null, false])
  })

  it('a financial PPA without the negative-price clause and a baseload PPA are not suspended', () => {
    const [v, b] = offsiteCards([
      { type: 'ppa', id: 'v', kind: 'pay_as_produced', settlement: 'financial', price: 50, tenor_years: 10,
        seller: 'dev', buyer: 'site', asset_ids: [], suspend_on_negative_price: false },
      { type: 'ppa', id: 'b', kind: 'baseload', price: 50, tenor_years: 10, seller: 'dev', buyer: 'site',
        asset_ids: [], baseload_mw: 3 },
    ] as CommercialContract[], PARTICIPANTS, EXTERNALS)
    expect([v.suspended, b.suspended, b.baseload, b.baseloadMw]).toEqual([false, false, true, 3])
    expect(b.price).toBe(50)
  })

  it('an empty or missing party is not set', () => {
    expect(boardParty('  ', PARTICIPANTS, EXTERNALS)).toBeNull()
    expect(boardParty(null, PARTICIPANTS, EXTERNALS)).toBeNull()
  })
})

describe('cardLabel', () => {
  it("reads 7b's own field words, without the unit the value carries", () => {
    expect(CARD_FIELDS.map(cardLabel)).toEqual([
      'Seller', 'Buyer', 'Price', 'Baseload', 'Reference price series', 'Sleeving party', 'Sleeving fee'])
  })
})
