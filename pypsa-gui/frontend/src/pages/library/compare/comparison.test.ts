import { describe, expect, it } from 'vitest'
import type { Entry, Figure } from '../api'
import type { YearSeries } from '../years/api'
import { compareRows, crossover } from './comparison'

const fig = (label: string, value: Figure['value'], rest: Partial<Figure> = {}): Figure => ({
  label, value, unit: 'EUR/MW', money_year: 2025, source: 'Example catalogue', source_year: 2024, ...rest,
})
const entry = (id: string, figures: readonly Figure[]): Entry => ({
  id, name: id, kind: 'Transformer', shelf: 'equipment', figures, mark: 'sourced',
  size: null, voltages_kv: [], source: null, source_year: null, missing: [],
  origin_version: null, assumed_because: [], country: null, pack_technology: null, unreadable: false,
})

describe('compareRows', () => {
  it('pairs equivalent pack-key suffixes and separates distinct figures', () => {
    const rows = compareRows([
      entry('a', [fig('Overnight cost', 3, { pack_key: 'one.investment.overnight' }),
        fig('Fixed upkeep', 4, { pack_key: 'one.power.fom_share' })]),
      entry('b', [fig('overnight cost', 3, { pack_key: 'two.investment.overnight' }),
        fig('fixed upkeep', 4, { pack_key: 'two.investment.vom' }),
        fig('Investment cost', 3, { pack_key: 'two.stack.overnight' })]),
    ])
    expect(rows.map(({ label, state }) => [label, state])).toEqual([
      ['Overnight cost', 'same'], ['Power part fixed operation and maintenance', 'incomplete'],
      ['Variable operation and maintenance', 'incomplete'], ['Stack overnight cost', 'incomplete'],
    ])
    expect(rows[0].figures.map(figure => figure?.pack_key)).toEqual([
      'one.investment.overnight', 'two.investment.overnight',
    ])
  })

  it('does not use an unkeyed figure to bridge two differently keyed rows', () => {
    const rows = compareRows([
      entry('a', [fig('Cost', 1)]),
      entry('b', [fig('Cost', 1, { pack_key: 'b.overnight' })]),
      entry('c', [fig('Cost', 1, { pack_key: 'c.fom_share' })]),
    ])
    expect(rows.map(row => row.state)).toEqual(['incomplete', 'incomplete'])
    expect(rows[0].figures[2]).toBeNull()
  })

  it('keeps missing distinct from zero and preserves native currency and money year', () => {
    const rows = compareRows([
      entry('a', [
        fig('Missing', null), fig('Known zero', 0), fig('Other currency', 3),
        fig('Other year', 3), fig('Unknown money basis', 3, { money_year: null }),
        fig('Text', 'Type A', { unit: '', money_year: null }),
        fig('Technical', 0, { unit: 'years', money_year: null }),
        fig('Apparent power', 25, { unit: 'MVA', money_year: null }),
      ]),
      entry('b', [
        fig('Missing', 0), fig('Known zero', 0), fig('Other currency', 3, { unit: 'USD/MW' }),
        fig('Other year', 3, { money_year: 2024 }), fig('Unknown money basis', 3, { money_year: null }),
        fig('Text', 'Type B', { unit: '', money_year: null }),
        fig('Technical', 1, { unit: 'years', money_year: null }),
        fig('Apparent power', 30, { unit: 'MVA', money_year: null }),
      ]),
    ])
    expect(rows.map(row => row.state)).toEqual([
      'incomplete', 'same', 'not comparable', 'not comparable', 'not comparable', 'different', 'different', 'different',
    ])
    expect(rows[0].figures[1]?.value).toBe(0)
    expect(rows[2].figures.map(figure => figure?.unit)).toEqual(['EUR/MW', 'USD/MW'])
  })

  it('uses relative tolerance over the pairwise spread, with no absolute zero floor', () => {
    const values = (id: string, tiny: number, wide: number) => entry(id, [
      fig('Tiny', tiny), fig('Wide', wide),
    ])
    expect(compareRows([values('a', 0, 1), values('b', 1e-12, 1 + 0.9e-9),
      values('c', 1e-12, 1 - 0.9e-9)]).map(row => row.state)).toEqual(['different', 'different'])
  })
})

const series = (id: string, values: readonly (readonly [number, number | null])[], changes: Partial<YearSeries> = {}): YearSeries => ({
  id, label: id, quantity: 'price', unit: 'EUR/MWh', money_year: 2025,
  source: 'Example outlook', source_year: 2024, country: null, group: 'studies', licence: null, notes: [],
  points: values.map(([year, value]) => ({ year, value, kind: 'published', range_kind: null })),
  ...changes,
})

describe('crossover', () => {
  it('reports the first whole year strictly after the checked fractional crossing', () => {
    const a = series('a', [[2030, 0.21], [2040, 0.16]])
    const b = series('b', [[2030, 0.235], [2040, 0.145]])
    expect(crossover(a, b)).toBe(2037)
    expect(crossover(a, { ...b, money_year: 2024 })).toBeNull()
    expect(crossover({ ...a, money_year: null }, { ...b, money_year: null })).toBeNull()
    expect(crossover(a, { ...b, unit: 'USD/MWh' })).toBeNull()
    expect(crossover(a, { ...b, quantity: 'investment' })).toBeNull()
    expect(crossover({ ...a, capacity_basis: 'input_electric' },
      { ...b, capacity_basis: 'output_electric' })).toBeNull()
  })

  it('does not report a crossover for parallel or merely touching lines', () => {
    const a = series('a', [[2030, 10], [2040, 10]])
    expect(crossover(a, series('parallel', [[2030, 8], [2040, 8]]))).toBeNull()
    expect(crossover(a, series('touch', [[2030, 12], [2035, 10], [2040, 13]]))).toBeNull()
  })

  it('uses the sustained crossing and waits past a tie exactly on a whole year', () => {
    const a = series('a', [[2030, 10], [2050, 10]])
    const b = series('b', [[2030, 12], [2035, 8], [2040, 13], [2046, 7], [2050, 6]])
    expect(crossover(a, b)).toBe(2044)
  })

  it('recognises a cheaper interval after the later of two crossings', () => {
    const a = series('a', [[2030, 10], [2045, 10]])
    const b = series('b', [[2030, 8], [2035, 12], [2040, 8], [2045, 8]])
    expect(crossover(a, b)).toBe(2038)
  })

  it('never fabricates an overlap or crosses a missing observation', () => {
    const a = series('a', [[2030, 9], [2040, 8]])
    expect(crossover(a, series('b', [[2037, 12], [2050, 4]]))).toBeNull()
    expect(crossover(a, series('gap', [[2030, 11], [2034, null], [2037, 7], [2040, 6]]))).toBeNull()
    expect(crossover(a, series('last tie', [[2030, 11], [2040, 8]]))).toBeNull()
    expect(crossover(a, series('too late', [[2030, 11], [2039, 8.11], [2040, 8.01], [2055, 2]]))).toBeNull()
  })
})

it('keeps the IT basis visible and refuses an overnight cost with a different MW basis', () => {
  const rows = compareRows([
    entry('dc-arch-ac', [fig('AC power chain overnight cost (per MW of IT)', 1600,
      { pack_key: 'dc-arch-ac.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
    entry('gas-genset', [fig('Gas genset (OCGT) overnight cost', 633,
      { pack_key: 'gas-genset.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
  ])
  expect(rows[0].state).toBe('not comparable')
  expect(rows[0].figures.map(figure => figure?.label)).toEqual([
    'AC power chain overnight cost (per MW of IT)', 'Gas genset (OCGT) overnight cost',
  ])
})

it('matches a per-MW qualifier whether it precedes or follows the figure name', () => {
  const rows = compareRows([
    entry('dc-arch-ac', [fig('AC power chain (per MW of IT) overnight cost', 1600,
      { pack_key: 'dc-arch-ac.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
    entry('dc-arch-mv-ups', [fig('MV UPS power chain overnight cost (per MW of IT)', 1500,
      { pack_key: 'dc-arch-mv-ups.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
  ])
  expect(rows[0].state).toBe('different')
})

it('refuses an overnight figure with a parenthesized non-electric MW basis', () => {
  const rows = compareRows([
    entry('haber-bosch', [fig('Haber-Bosch loop (per MW of NH3 output) overnight cost', 1842.9888,
      { pack_key: 'haber-bosch.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
    entry('ccgt', [fig('Combined-cycle gas turbine (CCGT) overnight cost', 1108.7166,
      { pack_key: 'ccgt.investment.overnight', unit: 'EUR/MW', money_year: 2025 })]),
  ])
  expect(rows[0].state).toBe('not comparable')
})

it('refuses the shipped CCGT warm-start cost beside the unqualified OCGT start cost', () => {
  const rows = compareRows([
    entry('ccgt', [fig('Combined-cycle gas turbine (CCGT) start-up cost per MW started (warm start)', 60,
      { pack_key: 'ccgt.investment.start_cost', unit: 'EUR/MW/start', money_year: 2025 })]),
    entry('scgt', [fig('Simple-cycle gas turbine (open cycle, incl. aeroderivative) start-up cost per MW started', 57.4395,
      { pack_key: 'scgt.investment.start_cost', unit: 'EUR/MW/start', money_year: 2025 })]),
  ])
  expect(rows[0].state).toBe('not comparable')
})

it('keeps the shipped heat-pump COP and boiler efficiency comparable on the same heat basis', () => {
  const rows = compareRows([
    entry('industrial-heat-pump-ht', [fig(
      'High-temperature industrial heat pump, up to 150 degC COP (heat out per electricity in, annual average)',
      3.05, { pack_key: 'industrial-heat-pump-ht.investment.efficiency', unit: 'per unit', money_year: null },
    )]),
    entry('electric-boiler-steam', [fig(
      'Electric (electrode) steam boiler, 10 kV efficiency (heat out per electricity in, annual average)',
      0.99, { pack_key: 'electric-boiler-steam.investment.efficiency', unit: 'per unit', money_year: null },
    )]),
  ])
  expect(rows[0].state).toBe('different')
})

it('keeps same-basis shipped annual efficiency rows comparable', () => {
  const rows = compareRows([
    entry('gas-genset', [fig('Gas genset (OCGT) efficiency (electricity, annual average)', 0.4,
      { pack_key: 'gas-genset.investment.efficiency', unit: 'per unit', money_year: null })]),
    entry('fuel-cell', [fig('Fuel cell (LT-PEMFC) efficiency (electricity, annual average)', 0.5,
      { pack_key: 'fuel-cell.investment.efficiency', unit: 'per unit', money_year: null })]),
  ])
  expect(rows[0].state).toBe('different')
})

it('pairs known lifetime values for the European onshore wind and ground-mounted solar pack rows', () => {
  const rows = compareRows([
    entry('onwind', [fig('Onshore wind lifetime', 30, { pack_key: 'onwind.investment.lifetime', unit: 'years', money_year: null })]),
    entry('solar-utility', [fig('Solar PV (ground-mounted) lifetime', 40, { pack_key: 'solar-utility.investment.lifetime', unit: 'years', money_year: null })]),
  ])
  expect(rows.map(row => [row.label, row.figures.map(figure => figure?.value)])).toEqual([['Lifetime', [30, 40]]])
})

it('uses any paired pack figure label as a fallback for an unkeyed entry', () => {
  const rows = compareRows([
    entry('wind', [fig('Wind lifetime', 30, { pack_key: 'onwind.investment.lifetime' })]),
    entry('solar', [fig('Rooftop solar lifetime', 40, { pack_key: 'solar-rooftop.investment.lifetime' })]),
    entry('own', [fig('Rooftop solar lifetime', 35)]),
  ])
  expect(rows.map(row => row.figures.map(figure => figure?.value))).toEqual([[30, 40, 35]])
})

it('prefers an exact pack-key match over an earlier unkeyed label match', () => {
  const rows = compareRows([
    entry('first', [fig('Solar overnight cost', 11),
      fig('Wind overnight cost', 22, { pack_key: 'onwind.investment.overnight' })]),
    entry('second', [fig('Solar overnight cost', 33, { pack_key: 'solar-rooftop.investment.overnight' })]),
  ])
  expect(rows.map(row => row.figures.map(figure => figure?.value))).toEqual([[11, undefined], [22, 33]])
})

it('joins all three shipped onshore wind and rooftop solar investment figures', () => {
  // European defaults pack 2026-12-25, with the loader's EUR/kW and percent conversions.
  const rows = compareRows([
    entry('onwind', [
      fig('Onshore wind overnight cost', 1383.3059 * 1000, { pack_key: 'onwind.investment.overnight' }),
      fig('Onshore wind fixed O&M (share of overnight cost per year)', 1.2167 * 0.01,
        { pack_key: 'onwind.investment.fom_share', unit: 'share/year', money_year: null }),
      fig('Onshore wind lifetime', 30, { pack_key: 'onwind.investment.lifetime', unit: 'years', money_year: null }),
    ]),
    entry('solar-rooftop', [
      fig('Solar PV (rooftop) overnight cost', 883.8138 * 1000, { pack_key: 'solar-rooftop.investment.overnight' }),
      fig('Solar PV (rooftop) fixed O&M (share of overnight cost per year)', 1.4234 * 0.01,
        { pack_key: 'solar-rooftop.investment.fom_share', unit: 'share/year', money_year: null }),
      fig('Solar PV (rooftop) lifetime', 40, { pack_key: 'solar-rooftop.investment.lifetime', unit: 'years', money_year: null }),
    ]),
  ])
  expect(rows.map(row => [row.label, row.figures.map(figure => figure?.value)])).toEqual([
    ['Overnight cost', [1383.3059 * 1000, 883.8138 * 1000]],
    ['Fixed operation and maintenance', [1.2167 * 0.01, 1.4234 * 0.01]],
    ['Lifetime', [30, 40]],
  ])
})

it('compares shared operating rows across technologies with neutral labels', () => {
  const operating = (technology: string, minLoad: number, warm: number, ramp: number) => ({
    ...entry(technology, [
      fig(`${technology} minimum load`, minLoad, { pack_key: `${technology}.investment.min_load`, unit: 'per unit', money_year: null }),
      fig(`${technology} warm start-up time`, warm, { pack_key: `${technology}.investment.start_time_warm`, unit: 'h', money_year: null }),
      fig(`${technology} ramp`, ramp, { pack_key: `${technology}.investment.ramp`, unit: 'per unit/h', money_year: null }),
    ]), pack_technology: technology,
  })
  const rows = compareRows([operating('ccgt', 0.4, 1, 0.05), operating('scgt', 0.5, 5, 0.1)])
  expect(rows.map(row => [row.label, row.figures.map(figure => figure?.value)])).toEqual([
    ['Minimum load', [0.4, 0.5]], ['Warm start-up time', [1, 5]], ['Ramp limit', [0.05, 0.1]],
  ])
})

it('names shared battery and supercapacitor parts without joining unlike parts', () => {
  const battery = { ...entry('battery', [
    fig('Battery inverter fixed O&M', 0.003375, { pack_key: 'battery.power.fom_share', unit: 'share/year', money_year: null }),
    fig('Battery round-trip efficiency', 0.92, { pack_key: 'battery.round_trip_efficiency', unit: 'per unit', money_year: null }),
  ]), pack_technology: 'battery' }
  const supercapacitor = { ...entry('supercapacitor', [
    fig('Supercapacitor fixed O&M', 0.00107527, { pack_key: 'supercapacitor.power.fom_share', unit: 'share/year', money_year: null }),
    fig('Supercapacitor round-trip efficiency', 0.91, { pack_key: 'supercapacitor.round_trip_efficiency', unit: 'per unit', money_year: null }),
  ]), pack_technology: 'supercapacitor' }
  expect(compareRows([battery, supercapacitor]).map(row => [row.label, row.figures.map(figure => figure?.value)])).toEqual([
    ['Power part fixed operation and maintenance', [0.003375, 0.00107527]], ['Round-trip efficiency', [0.92, 0.91]],
  ])
})

it('keeps shared stack and balance-of-plant maintenance labels distinct', () => {
  const equipment = (technology: string) => entry(technology, [
    fig(`${technology} stack fixed O&M`, 0.01, { pack_key: `${technology}.stack.fom_share`, unit: 'share/year', money_year: null }),
    fig(`${technology} balance-of-plant fixed O&M`, 0.02, { pack_key: `${technology}.bop.fom_share`, unit: 'share/year', money_year: null }),
  ])
  expect(compareRows([equipment('sofc'), equipment('pemfc')]).map(row => row.label)).toEqual([
    'Stack fixed operation and maintenance', 'Balance of plant fixed operation and maintenance',
  ])
})

it('keeps shipped fuel-cell efficiency bases visible and marks them not comparable', () => {
  const rows = compareRows([
    entry('sofc', [fig(
      "Solid-oxide fuel cell (SOFC, natural gas) electric efficiency, average over a stack's life",
      0.6, { pack_key: 'sofc.stack.efficiency', unit: 'per unit', money_year: null },
    )]),
    entry('pemfc', [fig(
      'Low-temperature PEM fuel cell (hydrogen) electric efficiency at full load',
      0.5, { pack_key: 'pemfc.stack.efficiency', unit: 'per unit', money_year: null },
    )]),
  ])
  expect(rows).toHaveLength(1)
  expect(rows[0].state).toBe('not comparable')
  expect(rows[0].figures.map(figure => figure?.label)).toEqual([
    "Solid-oxide fuel cell (SOFC, natural gas) electric efficiency, average over a stack's life",
    'Low-temperature PEM fuel cell (hydrogen) electric efficiency at full load',
  ])
})
