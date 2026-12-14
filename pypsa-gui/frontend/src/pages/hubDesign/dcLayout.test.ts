// DC 14 S4: the campus layout's pure part. The suggested-N cases are the same
// file the backend parity test runs against services/dc_layout.py (GK A (54) S4 b).
import { describe, expect, it } from 'vitest'
import {
  LAYOUT_BASIS_CASES, LAYOUT_CASES, createLayoutBody, draftBasis, duCountError, layoutBody, layoutDraft, layoutErrors, suggestDuCount,
  suggestionHint, summaryWords, type LayoutSpec,
} from './dcLayout'
import { dcFieldOf, dcLoadBody, initialDcDraft, validateDc } from './dcLoadForm'

/** As the backend stores a default layout (`dc_load.spec.layout`). */
const STORED: LayoutSpec = {
  classes: {
    chillers: { count: null, lv_kv: 4.16, mva: 4.0, z_pct: 6.0 },
    compute: { count: null, lv_kv: 0.48, mva: 4.0, z_pct: 6.0 },
    mechanical: { count: null, lv_kv: 0.415, mva: 1.5, z_pct: 5.0 },
    support: { count: null, lv_kv: 0.415, mva: 2.0, z_pct: 6.0 },
  },
  core: { classes: {
    mechanical: { count: null, lv_kv: 0.415, mva: 1.5, z_pct: 5.0 },
    support: { count: null, lv_kv: 0.415, mva: 2.0, z_pct: 6.0 },
  } },
  du_count: null, du_it_mw: null, feeder: { length_km: 0.3 },
  shares: { chiller_share: 0.65, core_share: 0.1, mech_share: 0.25 },
}
const RESOLVED = {
  du_count: 5, du_count_source: 'compute group', units: ['du01', 'du02', 'du03', 'du04', 'du05'],
  du: { compute: { count: 2, count_source: 'derived' as const, demand_mw: 6.9 } }, core: {},
}

describe('suggested N', () => {
  it.each(LAYOUT_CASES)('$it_mw MW → $du_count', ({ it_mw, du_count }) => {
    expect(suggestDuCount(it_mw)).toBe(du_count)
  })
  it.each(LAYOUT_BASIS_CASES)('$it_mw MW on $basis → $du_count', ({ it_mw, basis, du_count }) => {
    expect(suggestDuCount(it_mw, basis)).toBe(du_count)
  })
  it('the file covers an exact multiple, the 1e-9 boundary and the cap', () => {
    const n = LAYOUT_CASES.map(c => c.du_count)
    expect(n).toContain(99)
    expect(n).toContain(null)
    expect(LAYOUT_CASES.some(c => c.it_mw === 15.2 && c.du_count === 2)).toBe(true)
    expect(LAYOUT_CASES.some(c => c.it_mw === 7.600000002 && c.du_count === 2)).toBe(true)
  })
  it('no IT load, no suggestion and no hint', () => {
    expect(suggestDuCount(0)).toBeNull()
    expect(suggestDuCount(NaN)).toBeNull()
    expect(suggestionHint(0)).toBe('')
    expect(suggestionHint(NaN)).toBe('')
  })
  it('an edited layout sizes on its own compute row or IT per unit, as the backend', () => {
    // 36 MW on 3 × 4 MVA × 0.95 = 11.4 MW per unit → 4; on 2 × 5 MVA = 9.5 → 4; on 6 MW per unit → 6.
    expect(suggestionHint(36, { computeCount: 3 })).toBe('Suggested: 4, from 3 × 4 MVA of compute transformers per unit.')
    expect(suggestDuCount(36, { computeMva: 5 })).toBe(4)
    expect(suggestionHint(36, { duItMw: 6 })).toBe('Suggested: 6, from 6 MW of IT per unit.')
    const d = layoutDraft(STORED)
    expect(draftBasis(d)).toEqual({ computeCount: undefined, computeMva: 4 })
    expect(draftBasis({ ...d, du_it_mw: '6' })).toEqual({ duItMw: 6 })
  })
  it('the hint names the number and the reason, or the cap', () => {
    expect(suggestionHint(36)).toBe('Suggested: 5, from 2 × 4 MVA of compute transformers per unit.')
    expect(suggestionHint(1000)).toBe('No suggestion: this IT load needs more than 99 units of 2 × 4 MVA of compute transformers per unit.')
  })
})

describe('create body', () => {
  it('off sends no layout key; on with N blank sends {}; on with N typed sends it', () => {
    const d = initialDcDraft()
    expect(dcLoadBody(d, 'eh_datacenter')).toEqual({ dc_load: {} })
    expect(dcLoadBody({ ...d, layout: { on: true, du: '' } }, 'eh_datacenter')).toEqual({ dc_load: { layout: {} } })
    expect(dcLoadBody({ ...d, layout: { on: true, du: '8' } }, 'eh_datacenter_staged')).toEqual({ dc_load: { layout: { du_count: 8 } } })
    expect(createLayoutBody(' ')).toEqual({})
  })
  it('a typed N is a whole number from 1 to 99, checked only while on', () => {
    const d = initialDcDraft()
    for (const bad of ['0', '2.5', '100', 'x']) {
      expect(validateDc({ ...d, layout: { on: true, du: bad } }, 'eh_datacenter').layout).toBe(
        'Deployment units (DU): enter a whole number from 1 to 99, or leave it blank.')
      expect(validateDc({ ...d, layout: { on: false, du: bad } }, 'eh_datacenter').layout).toBeUndefined()
    }
    expect(duCountError('99')).toBeNull()
    expect(duCountError('')).toBeNull()
  })
  it('a layout refusal belongs to the layout section', () => {
    expect(dcFieldOf('dc_load.layout.classes.compute')).toBe('layout')
    expect(dcFieldOf('dc_load.layout')).toBe('layout')
  })
})

describe('editor body', () => {
  it('an unedited stored layout goes back as its own spec, derived counts absent', () => {
    const body = layoutBody(layoutDraft(STORED)) as Record<string, any>
    expect(body).toEqual({
      feeder: { length_km: 0.3 },
      classes: {
        chillers: { lv_kv: 4.16, mva: 4, z_pct: 6 }, compute: { lv_kv: 0.48, mva: 4, z_pct: 6 },
        mechanical: { lv_kv: 0.415, mva: 1.5, z_pct: 5 }, support: { lv_kv: 0.415, mva: 2, z_pct: 6 },
      },
      core: { classes: { mechanical: { lv_kv: 0.415, mva: 1.5, z_pct: 5 }, support: { lv_kv: 0.415, mva: 2, z_pct: 6 } } },
      shares: { chiller_share: 0.65, core_share: 0.1, mech_share: 0.25 },
    })
    // Never a resolved key (GK A (54) S4 a).
    expect(JSON.stringify(body)).not.toMatch(/count_source|demand_mw|units|"count"/)
  })
  it('an entered count and N are sent; a cleared one goes back to derived', () => {
    const d = layoutDraft({ ...STORED, du_count: 8, classes: { ...STORED.classes, compute: { count: 3, lv_kv: 0.48, mva: 4, z_pct: 6 } } })
    const body = layoutBody(d) as Record<string, any>
    expect(body.du_count).toBe(8)
    expect(body.classes.compute).toEqual({ count: 3, lv_kv: 0.48, mva: 4, z_pct: 6 })
    const cleared = layoutBody({ ...d, du_count: '', du: { ...d.du, compute: { ...d.du.compute!, count: '' } } }) as Record<string, any>
    expect('du_count' in cleared).toBe(false)
    expect('count' in cleared.classes.compute).toBe(false)
  })
  it('shares are edited in percent and sent as fractions', () => {
    const d = layoutDraft(STORED)
    expect([d.core_share, d.chiller_share, d.mech_share]).toEqual(['10', '65', '25'])
    expect((layoutBody({ ...d, chiller_share: '70', mech_share: '30' }) as Record<string, any>).shares)
      .toEqual({ core_share: 0.1, chiller_share: 0.7, mech_share: 0.3 })
  })
  it('rows follow the spec order, compute first, whatever the stored key order', () => {
    const d = layoutDraft(STORED)
    expect(Object.keys(d.du)).toEqual(['compute', 'support', 'chillers', 'mechanical'])
    expect(Object.keys(d.core)).toEqual(['support', 'mechanical'])
  })
  it('without a stored layout the draft is the defaults', () => {
    expect(layoutBody(layoutDraft(null))).toEqual(layoutBody(layoutDraft(STORED)))
  })
  it('checks name the field in its own words', () => {
    const d = layoutDraft(STORED)
    expect(layoutErrors(d)).toEqual([])
    expect(layoutErrors({ ...d, chiller_share: '80', mech_share: '30' })).toEqual(
      ['Chillers share and Mechanical share add up to more than 100 (%). Lower one of them; support takes what is left.'])
    expect(layoutErrors({ ...d, chiller_share: '70', mech_share: '30' })).toEqual([])
    expect(layoutErrors({ ...d, feeder_km: '0' })).toEqual(['Feeder length (km): enter a number above 0.'])
    expect(layoutErrors({ ...d, du: { ...d.du, compute: { ...d.du.compute!, count: '1.5' } } })).toEqual(
      ['Compute (per unit): the transformer count is a whole number from 1 to 99, or blank to size it.'])
    expect(layoutErrors({ ...d, core: { ...d.core, support: { ...d.core.support!, z_pct: '0' } } })).toEqual(
      ['Support (core unit): Impedance (%Z) is above 0 and up to 100.'])
  })
})

describe('Guided summary', () => {
  it('reads the resolved N and compute count', () => {
    expect(summaryWords(STORED, RESOLVED)).toBe('5 DU · 2 × 4 MVA compute per unit')
    expect(summaryWords({ ...STORED, du_count: 8 }, null)).toBe('8 DU')
  })
})
