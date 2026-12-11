// UX DGS-EXTRAS-1: a field out of view says why on one line; fields a card draws itself are left out
// silently. The rules live per class here, not in per-card `hidden=` props.
import { describe, expect, it } from 'vitest'
import fixture from '../test/fixtures/assetSchema.json'
import type { AssetSchema } from '../api/assetSchema'
import { outOfView, revealReason, type ConditionInput } from './fieldConditions'
import { entry } from './testEntries'

const schema = (c: string) => (fixture as Record<string, unknown>)[c] as AssetSchema
const specsOf = (c: string) => schema(c).groups.flatMap(g => g.fields)

function input(component: string, fs: Record<string, string>, buses: Record<string, string> = {}): ConditionInput {
  const specs = specsOf(component)
  return {
    component, specs, fs, current: fs, busCarrier: n => buses[n] ?? '',
    nameOf: k => specs.find(f => f.key === k)?.label ?? k, entryOf: () => undefined,
  }
}

describe('revealReason', () => {
  it('says the rule in plain words, with option names from the catalogue', () => {
    const ctl = entry({ id: 'generator.control', plain_name: 'AC control', kind: 'enum',
      options: ['Slack', 'PV'], options_plain: ['Slack bus', 'Voltage control'] })
    expect(revealReason({ control: 'Slack' }, () => 'AC control', () => ctl)).toBe('Shown when AC control is Slack bus')
    expect(revealReason({ p_nom_extendable: true }, () => 'Sized by the optimiser', () => undefined))
      .toBe('Shown when sized by the optimiser is on')
    expect(revealReason({ unit: ['MWh', 't'] }, () => 'Unit', () => undefined)).toBe('Shown when unit is MWh or t')
  })
})

describe('outOfView', () => {
  it('gives every unmet reveal rule a reason', () => {
    const away = outOfView(input('Generator', { carrier: 'solar', p_nom_extendable: 'false', committable: 'false' }))
    expect(away.get('p_nom_min')).toMatch(/^Shown when .+ is on$/)
    expect(away.get('start_up_cost')).toMatch(/^Shown when .+ is on$/)
    expect(away.has('p_nom')).toBe(false)
  })

  it('keeps curtailment cost to renewable generators, with a reason', () => {
    expect(outOfView(input('Generator', { carrier: 'gas' })).get('curtailment_cost'))
      .toBe('Shown when the energy type is wind, solar or another renewable')
    expect(outOfView(input('Generator', { carrier: 'solar' })).has('curtailment_cost')).toBe(false)
  })

  it('shows level rows where a connected bus carries heat or steam, or a value is set', () => {
    const bus = outOfView(input('Bus', { carrier: 'heat' }))
    expect(bus.has('temperature_c')).toBe(false)
    expect(bus.get('pressure_bar')).toBe('Shown when this bus carries steam')
    const link = outOfView(input('Link', { bus0: 'g', bus1: 'h' }, { g: 'AC', h: 'urban heat' }))
    expect(link.has('max_supply_temp_c')).toBe(false)
    expect(link.get('max_pressure_bar')).toBe('Shown when one of its buses carries steam')
    expect(outOfView(input('Bus', { carrier: 'AC', temperature_c: '90' })).has('temperature_c')).toBe(false)
  })

  it('leaves out what a card draws itself, with no reason line', () => {
    const line = outOfView(input('Line', {}))
    expect(['bus0', 'bus1', 'carrier'].map(k => line.get(k))).toEqual([null, null, null])
    expect(outOfView(input('Transformer', {})).get('bus0')).toBeNull()
  })
})

describe('Link extra ports', () => {
  it('puts efficiency2 out of view until bus2 is set', () => {
    const none = outOfView(input('Link', { bus0: 'a', bus1: 'b', efficiency2: '1' }))
    expect(none.get('efficiency2')).toBe('Shown when port 2 bus is set')
    expect(none.get('efficiency3')).toBe('Shown when port 3 bus is set')
    const set = outOfView(input('Link', { bus0: 'a', bus1: 'b', bus2: 'h', efficiency2: '0.4' }))
    expect(set.has('efficiency2')).toBe(false)
    expect(set.has('efficiency3')).toBe(true)
  })
  it('keeps a stored efficiency2 in view even while bus2 is empty', () => {
    const fs = { bus0: 'a', bus1: 'b', efficiency2: '0.4' }
    expect(outOfView(input('Link', fs)).has('efficiency2')).toBe(false)
  })
})
