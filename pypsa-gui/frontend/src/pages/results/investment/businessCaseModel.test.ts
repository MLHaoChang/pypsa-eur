import { describe, expect, it } from 'vitest'
import type { BusinessCaseConfig, BusinessCaseOptions, CaseDefault, LineItem } from '../../../api/businessCase'
import KEEP_STATED from '../../../test/fixtures/keepStatedCases.json'
import {
  edited, hintUnitWords, keepStated, parsePaste, type PresetCase, priceUnitWords, placeRefusals, placeValidation, provenanceOf, refusalWords,
  sourceKind, takesVolumeClass, unitNotAllowed, unitsFor, VOLUME_SCOPE, withKind, yearsOf,
} from './businessCaseModel'

export const OPTS: BusinessCaseOptions = {
  template_id: 'eh_h2_hub',
  variants: {},
  offered_rows: [],
  categories: {
    revenue: ['product_sale', 'by_product', 'other'],
    opex: ['staff', 'maintenance'],
    capex: ['facility', 'equipment'],
  },
  escalations: ['opex', 'capex', 'contract'],
  units_by_source: {
    typed: {
      revenue: ['MWh', 'kg', 't', 'unit'],
      opex: ['MWh', 'kg', 't', 'unit'],
      capex: ['MWh', 'kg', 't', 'MW', 'unit', 'lump'],
    },
    share_of: { revenue: ['share'], opex: ['share'], capex: ['share'] },
    linked: { 'served_h2.h2_load': { revenue: ['MWh_H2', 'kg'], opex: ['MWh_H2', 'kg'], capex: ['MWh_H2', 'kg'] } },
  },
  catalogue_version: '1',
  outputs: [{ id: 'served_h2.h2_load', label: 'H2 served to h2_load', units: ['MWh_H2', 'kg'], derived: false }],
  outputs_reason: null,
  horizon: [2030, 2049],
  base_year: 2030,
  refusals: [],
  refusals_reason: null,
}

const line = (kw: Partial<LineItem> = {}): LineItem => ({
  name: 'H2 sales', kind: 'revenue', category: 'product_sale', unit: 'kg',
  quantity_source: 'typed', quantity: 10, escalation: 'opex', ...kw,
})

describe('unitsFor: the select offers only what the source allows', () => {
  it('a typed line takes its kind’s typed units', () => {
    expect(unitsFor(line(), OPTS)).toEqual(['MWh', 'kg', 't', 'unit'])
    expect(unitsFor(line({ kind: 'capex', category: 'facility', unit: 'lump' }), OPTS)).toContain('lump')
  })
  it('a linked line takes its output’s units', () => {
    const l = line({ quantity_source: 'linked:served_h2.h2_load@1', unit: 'kg' })
    expect(sourceKind(l.quantity_source)).toBe('linked')
    expect(unitsFor(l, OPTS)).toEqual(['MWh_H2', 'kg'])
  })
  it('a share takes share only', () => {
    expect(unitsFor(line({ quantity_source: 'share_of:revenue', unit: 'share' }), OPTS)).toEqual(['share'])
  })
  it('keeps a stored unit the source refuses, so the refusal is visible', () => {
    const l = line({ unit: 'lump' })
    expect(unitsFor(l, OPTS)).toEqual(['MWh', 'kg', 't', 'unit', 'lump'])
    expect(unitNotAllowed(l, OPTS)).toBe(true)
    expect(unitNotAllowed(line(), OPTS)).toBe(false)
  })
})

describe('units in words', () => {
  it('reads “USD per GPU-hour”, never the unit id', () => {
    expect(priceUnitWords('USD', 'GPU_h')).toBe('USD per GPU-hour')
    expect(hintUnitWords('USD/kW_month')).toBe('USD per kW-month')
    expect(priceUnitWords('EUR', 'lump')).toBe('EUR, lump sum')
  })
})

describe('refusal placement (G9)', () => {
  it('puts each refusal on its line and column, in words', () => {
    const placed = placeRefusals([
      { code: 'business_case_refused', refusal: 'price_not_established', field: 'lines[1].price', message: 'x' },
      { code: 'business_case_refused', refusal: 'double_count', field: 'lines[0].quantity_source', message: 'x' },
    ])
    expect(placed).toEqual([
      { line: 1, column: 'price', kind: 'price_not_established', message: expect.stringMatching(/^Price: /) },
      { line: 0, column: 'quantity_source', kind: 'double_count', message: expect.stringMatching(/^Quantity from: /) },
    ])
  })
  it('places a PUT validation error from its loc, with the column label', () => {
    const placed = placeValidation([
      { loc: ['body', 'business_case', 'inputs', 'lines', '2', 'life_years'], msg: 'Input should be greater than or equal to 1' },
    ])
    expect(placed[0]).toMatchObject({ line: 2, column: 'life_years', message: 'Life (years): Input should be greater than or equal to 1' })
  })
})

describe('parsePaste (BCA-SCOPE-1 Q2)', () => {
  const years = [2030, 2031, 2032]
  it('reads a spreadsheet row from the focused year', () => {
    expect(parsePaste('1\t2,000\t3\n', years, 2030)).toEqual({ values: { 2030: 1, 2031: 2000, 2032: 3 }, bad: [], extra: 0 })
  })
  it('reads a column the same way, from a later year', () => {
    expect(parsePaste('5\n6', years, 2031)).toEqual({ values: { 2031: 5, 2032: 6 }, bad: [], extra: 0 })
  })
  it('never reads text as 0 and counts cells past the last year', () => {
    expect(parsePaste('n/a\t\t7\t8', years, 2030)).toEqual({ values: { 2032: 7 }, bad: [2030], extra: 1 })
  })
})

describe('line edits', () => {
  it('an edit to an assumed column makes it stated', () => {
    const l = line({ kind: 'opex', category: 'staff', price: 5,
      assumed: { price: { key: 'k', value: 5, unit: 'EUR/unit', source: 'Pack', source_year: 2025, pack: 'p', status: 'assumed' } } })
    expect(provenanceOf(l)).toBe('assumed')
    expect(provenanceOf(edited(l, { price: 6 }))).toBe('stated')
    expect(provenanceOf(edited(l, { note: 'x' }))).toBe('assumed')
  })
  it('a kind change picks that kind’s category and an allowed unit', () => {
    const l = withKind(line({ unit: 'lump', kind: 'capex', category: 'facility', life_years: 20 }), 'opex', OPTS)
    expect(l).toMatchObject({ kind: 'opex', category: 'staff', unit: 'MWh' })
    expect(l.life_years).toBeUndefined()
  })
  it('years run start..end, or the horizon', () => {
    expect(yearsOf(line({ start_year: 2030, end_year: 2032 }), null)).toEqual([2030, 2031, 2032])
    expect(yearsOf(line(), [2030, 2031])).toEqual([2030, 2031])
    expect(yearsOf(line(), null)).toEqual([])
  })
})

describe('the volume factor in words (BC 15)', () => {
  it('the volume class applies to typed revenue and opex only, and a kind change clears it (BC 18)', () => {
    expect(takesVolumeClass('revenue', 'typed')).toBe(true)
    expect(takesVolumeClass('opex', 'typed')).toBe(true)
    expect(takesVolumeClass('capex', 'typed')).toBe(false)
    expect(takesVolumeClass('revenue', 'linked:served_h2.h2_load@1')).toBe(false)
    expect(takesVolumeClass('opex', 'share_of:revenue')).toBe(false)
    const ln = { name: 'S', kind: 'opex', category: 'staff', unit: 'unit', quantity_source: 'typed',
      escalation: 'opex', volume_class: 'fixed' } as const
    expect(withKind({ ...ln }, 'revenue', null).volume_class).toBe('fixed')
    expect(withKind({ ...ln }, 'capex', null)).not.toHaveProperty('volume_class')
  })
  it('a typed line refused under a lease-up names its column and the fix, never the kind', () => {
    const t = refusalWords('volume_factor_typed_line', 'lines[0].volume_class')
    expect(t).toMatch(/^Volume class: choose Fixed or Follows volume, /)
    expect(t).toMatch(/100 %/)
    expect(t).not.toMatch(/volume_factor|lease-up:/i)
  })
  it('an unclassified row names the row and the fix', () => {
    expect(refusalWords('volume_factor_unclassified', 'energy_export')).toBe(
      'Volume factor (lease-up), %: The energy-model row “energy export” does not follow served volume, so it cannot be scaled. '
      + 'Set the volume factor to 100 % in the years it runs')
    expect(refusalWords('volume_factor_unclassified', 'linked:export')).toMatch(/: A line on export does not follow/)
    expect(refusalWords('volume_factor_unclassified')).toMatch(/^Volume factor \(lease-up\), %: .*100 %/)
  })
  it('the scope sentence names what scales, what is kept and what refuses', () => {
    expect(VOLUME_SCOPE).toMatch(/^Scales: lines priced on the model's served output, energy, network and fuel costs, .* per-kWh taxes and certificates and typed lines whose volume class is Follows volume\. Kept: capacity lines, capital cost lines, fixed charges and typed lines whose volume class is Fixed\. Refused while a year is below 100 %: a typed revenue or cost line with no volume class stated, /)
  })
})

// The twin of the backend's `presets.keep_stated` (GK B P2 on C#19): the same cases as
// tests/test_business_case_preset_kw_per_gpu.py, so the card and the chat apply one rule.
describe('keepStated: the preset fills what is empty or assumed; a stated value stays', () => {
  const KWA: CaseDefault = { value: 1.275, unit: 'kW/GPU', source: 'datasheet', source_year: 2023,
                             range_low: 0.9, range_high: 1.85, status: 'assumed' }
  const PACK = { key: 'k', value: 9.469e6, unit: 'EUR/MW', source: 'pack', source_year: 2026, pack: 'p',
                 status: 'assumed' as const }
  const GPU: LineItem = { name: 'GPU-hours', kind: 'revenue', category: 'service_fee', unit: 'GPU_h',
                          quantity_source: 'linked:it_energy@1', escalation: 'contract', price: null }
  const FAC: LineItem = { name: 'Facility', kind: 'capex', category: 'facility', unit: 'MW', quantity_source: 'typed',
                          escalation: 'capex', price: 9.469e6, money_year: 2025, assumed: { price: PACK } }
  const preset = { inputs: { preset: 'eh_datacenter.gpu_cloud@1', lines: [GPU, FAC] }, kw_per_gpu: 1.275,
                   kw_per_gpu_assumed: KWA }
  const old = (lines: LineItem[], kw: Partial<BusinessCaseConfig> = {}): BusinessCaseConfig =>
    ({ inputs: { receivable_days: 45, lines }, ...kw })
  const line = (c: BusinessCaseConfig, n: string) => c.inputs.lines.find(l => l.name === n)!

  it('keeps a typed revenue price with its money year, and a stated kW per GPU', () => {
    const { config: out, kept } = keepStated(old([{ ...GPU, price: 3.1, money_year: 2026 }], { kw_per_gpu: 1.5 }), preset)
    expect(kept).toBe(2)
    expect([line(out, 'GPU-hours').price, line(out, 'GPU-hours').money_year]).toEqual([3.1, 2026])
    expect([out.kw_per_gpu, out.kw_per_gpu_assumed]).toEqual([1.5, null])
    expect(out.inputs).toMatchObject({ receivable_days: 45, preset: 'eh_datacenter.gpu_cloud@1' })
  })
  it('an empty or assumed kW per GPU takes the preset\'s; a preset with none leaves the old one', () => {
    for (const o of [null, old([]), old([], { kw_per_gpu: 1.0, kw_per_gpu_assumed: { ...KWA, value: 1.0 } })]) {
      const { config: out, kept } = keepStated(o, preset)
      expect(kept).toBe(0)
      expect([out.kw_per_gpu, out.kw_per_gpu_assumed?.value]).toEqual([1.275, 1.275])
    }
    expect(keepStated(old([], { kw_per_gpu: 1.5 }), { ...preset, kw_per_gpu: null, kw_per_gpu_assumed: null })
      .config.kw_per_gpu).toBe(1.5)
  })
  it('cost lines follow the same rule: a typed price stays, an assumed one is the preset\'s', () => {
    const typed = line(keepStated(old([{ ...FAC, price: 8e6, money_year: 2026, assumed: {} }]), preset).config, 'Facility')
    expect([typed.price, typed.money_year, typed.assumed]).toEqual([8e6, 2026, {}])
    expect(line(keepStated(old([{ ...FAC, price: 1 }]), preset).config, 'Facility').price).toBe(9.469e6)
  })
  it('a line of another shape is the preset\'s; per-year cells stay with their column', () => {
    for (const change of [{ unit: 'MWh' }, { kind: 'opex' }, { quantity_source: 'typed' }] as Partial<LineItem>[]) {
      expect(line(keepStated(old([{ ...GPU, price: 3.1, ...change }]), preset).config, 'GPU-hours').price).toBeNull()
    }
    const cells = line(keepStated(old([{ ...GPU, price_by_year: { '2030': 2.5 } }]), preset).config, 'GPU-hours')
    expect([cells.price, cells.price_by_year]).toEqual([null, { '2030': 2.5 }])
  })
})

// The P2 case table `presets.keep_stated` reads too (GK B (94)), so the two copies of the rule cannot drift.
describe('keepStated: the shared case table', () => {
  type Case = { name: string; old: BusinessCaseConfig; preset?: PresetCase; kept: number
                expected: { lines: LineItem[]; kw_per_gpu: number | null; kw_per_gpu_assumed: CaseDefault | null } }
  const table = KEEP_STATED as unknown as { preset: PresetCase; cases: Case[] }
  it.each(table.cases.map(c => [c.name, c] as const))('%s', (_, c) => {
    const { config, kept } = keepStated(c.old, c.preset ?? table.preset)
    expect({ lines: config.inputs.lines, kw_per_gpu: config.kw_per_gpu, kw_per_gpu_assumed: config.kw_per_gpu_assumed })
      .toStrictEqual(c.expected)
    expect(kept).toBe(c.kept)
  })
})
