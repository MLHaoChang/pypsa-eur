// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The example sites, one per site type, single and staged. This file is the only one that names a site type (GENERIC-1);
// in the app these facts come from the project. Shortfall per set of the data centre, the microgrid and hydrogen (single)
// is calculated (.scratch/integrated-design/spec.md, 22 December, without load flow). EVERYTHING ELSE IS INVENTED.
import type { OneLineCampus, OneLineState } from './oneline'
import type { Buy, Check, Counted, Fig, GoalGroup, GoalRow, RunState, Site, Sized, TableRow, Target } from './data'

const n1 = (x: number) => x.toFixed(1)
const n0 = (x: number) => (x > 0 && x < 0.5 ? '< 1' : Math.round(x).toLocaleString('en'))
const small = (x: number) => (x < 0.005 ? '< 0.01' : x.toFixed(2))
const h1 = (x: number) => (x > 0 && x < 0.1 ? '< 0.1' : n1(x))
const CALC = 'Shortfall of each set: calculated on 22 December, without load flow. Everything else on this page is invented.'
const FAKE = 'Every figure on this page is invented.'

// ── What the goals count ──
const HOURS: Counted = { label: 'Expected shortfall', noun: 'the shortfall', unit: 'h/yr', long: 'h a year', digits: 1, better: 'lower' }
const share = (what: string, of = 'the contract'): Counted => ({ label: `${what} delivered`, noun: `the ${what.toLowerCase()} delivered`, unit: `% of ${of}`, long: `% of ${of}`, digits: 1, better: 'higher' })
const allLoad = (o: Partial<Target> = {}): Target => ({ id: 'lole', name: 'All load', counted: HOURS, limit: 3, tight: 0.2, ...o })
const hospital = (tight: number): Target => ({ id: 'crit', name: 'Hospital', counted: { ...HOURS, label: 'Expected shortfall, hospital', noun: 'the hospital’s shortfall' }, limit: 3, tight, within: 'lole' })
const contract = (what: string, unit: string, amount: number[], tight: number): Target => ({ id: 'share', name: what, counted: share(what), limit: 99, tight, of: { unit, amount, text: 'the contracted yearly amount' } })

// ── Rows of "Before and after" ──
const SIM = 'Outage simulation'
const NO_SHORT = 'not judged: the simulation works in steps of one hour'
const NO_FREQ = 'not judged: single outages are not counted yet'
/** Long and short interruptions stand apart, never only as a sum (SWITCHING-3). The number comes first. */
const loadRows = (o: { mw: number; short: number; shortHours: number; critical?: string; crit?: boolean; hours?: (v: number) => number; counted?: boolean }): TableRow[] => {
  const h = o.hours ?? ((v: number) => v)
  return [
    { id: 'lole', label: 'Expected shortfall', engine: SIM, ...(o.counted === false ? { cell: v => `${h1(h(v))} h/yr` } : { target: 'lole' }) },
    { id: 'long', label: 'Interruptions longer than 3 min', sub: true, engine: SIM, firstLabel: 'Interruptions longer than 3 min (number not counted yet)', cell: (v, judged) => `${judged ? `${n1(0.2 + h(v) * 0.17)} a year · ` : ''}${h1(Math.max(h(v) - o.shortHours, 0))} h/yr` },
    { id: 'short', label: 'Interruptions up to 3 min', sub: true, engine: SIM, firstWhy: NO_SHORT, cell: () => `${n1(o.short)} a year · ${small(o.shortHours)} h/yr` },
    ...(o.crit ? [{ id: 'crit', label: 'Expected shortfall, hospital', engine: SIM, target: 'crit' }] : []),
    { id: 'ens', label: 'Energy not supplied', engine: SIM, cell: v => `${n0(h(v) * o.mw)} MWh/yr` },
    ...(o.critical ? [{ id: 'critical', label: `Outage hours, ${o.critical}`, engine: SIM, firstWhy: 'not judged: critical load is not reported on its own yet', cell: (v: number) => `${h1(h(v) * 0.6)} h/yr` }] : []),
  ]
}
const productRows = (what: string, unit: string, amount: number[], perHour: number): TableRow[] => [
  { id: 'share', label: `${what} delivered`, engine: SIM, target: 'share' },
  { id: 'lost', label: 'Not delivered', sub: true, engine: SIM, cell: (v, _j, i) => `${n0(v / 100 * amount[i])} ${unit}/yr` },
  { id: 'below', label: 'Hours below the contract', engine: SIM, cell: (v, _j, i) => `${n0(v / 100 * amount[i] / perHour)} h/yr` },
  { id: 'times', label: 'Times below the contract', engine: SIM, firstWhy: NO_FREQ, cell: (v, _j, i) => `${n1(1 + v / 100 * amount[i] / perHour / 14)} a year` },
]

// ── Goal rows ──
const row = (id: string, label: string, unit: string, hint: string, say: (v: string) => string, more: Partial<GoalRow> = {}): GoalRow => ({ id, label, unit, hint, say, value: '', on: false, source: '', ...more })
const GB3: Partial<GoalRow> = { value: '3', on: true, source: 'Great Britain’s standard for the national grid, 3 h/yr' }
const loadGoals = (o: { lole?: Partial<GoalRow>; hospital?: boolean; critical?: boolean } = {}): GoalRow[] => [
  row('lole', 'Expected shortfall', 'h per year', 'Hours in which some of the load is not served, on average per year. Long and short interruptions both count.', x => `at most ${x} h of shortfall a year`, o.lole),
  ...(o.hospital ? [row('crit', 'Expected shortfall, hospital', 'h per year', 'Only the hospital counts. Its cable is part of it.', x => `at most ${x} h for the hospital`, { value: '3', on: true, source: 'Same value as for all load', within: 'lole' })] : []),
  row('ens', 'Energy not supplied', '% of demand', 'How much energy is missing, not only for how long. A strict value is 0.01 % of the demand.', x => `at most ${x} % of the energy not supplied`),
  row('freq', 'Interruptions', 'per year', 'How often the supply is interrupted. Interruptions up to 3 min and longer ones are counted apart.', x => `at most ${x} interruptions a year`, { missingWhy: 'The outage simulation does not count single outages yet.' }),
  ...(o.critical ? [row('critical', 'Outage hours, critical load', 'h per year', 'Only the load marked critical counts, after UPS and batteries.', x => `at most ${x} outage hours a year for the critical load`, { missingWhy: 'The outage simulation does not report the critical load on its own yet.' })] : []),
]
const MAKE_UP: GoalRow = { id: 'makeup', short: 'Days to make up a missed delivery', label: 'A missed delivery still counts if it is made up within', unit: 'days', value: '30', on: true, source: 'One month, from the missed delivery', hint: 'Only what the plant really makes on top counts. What a store delivers during an outage is on time and is never counted as missed.' }
const productGoals = (what: string, reference: string, more: Partial<GoalRow> = {}): GoalGroup => ({
  title: what, reference: { text: `Contract: ${reference}`, set: 'Commercial & parties' }, makeUp: MAKE_UP,
  rows: [
    row('share', `${what} delivered`, '% of the contracted yearly amount', 'From the site’s own production. Bought-in product does not count.', x => `at least ${x} % of the contracted ${what.toLowerCase()} a year`, { word: 'at least', value: '99', on: true, source: 'Default for a site that sells a product, no published figure found', ...more }),
    row('below', 'Hours below the contract', 'h per year', 'Hours in which less is delivered than promised, however little is missing.', x => `at most ${x} h a year below the contract`),
    row('times', 'Times below the contract', 'per year', 'How often a delivery falls short, however briefly.', x => `at most ${x} times a year below the contract`, { missingWhy: 'The outage simulation does not count single outages yet.' }),
  ],
})

// ── Grid checks ──
const AC = 'AC load flow'
const checks = (o: { grid: boolean; carries?: string; noIsland?: boolean; unbalance?: [string, string]; ka: string; kaHigh: string; adds: string; last?: number }) => (s: RunState, i: number): Check[] => {
  const fails = s === 'check_fails' && i === (o.last ?? 0), early = i < (o.last ?? 0)
  return [
    { name: `${o.carries ?? 'Transformer'} loading, highest hour`, value: early ? '52 %' : '78 %', limit: 'at most 100 %', state: 'pass', engine: AC },
    { name: 'Voltage at every busbar', value: '0.97 to 1.03 pu', guided: ['97 to 103 % of nominal', '95 to 105 %'], limit: '0.95 to 1.05 pu', state: 'pass', engine: AC },
    ...(o.grid ? [{ name: 'Reactive power at the grid connection', value: 'power factor 0.98', limit: 'at least 0.95', state: 'pass' as const, engine: AC }] : []),
    fails
      ? { name: 'Fault level at the main switchgear', value: `${o.kaHigh} kA`, limit: 'at most 25 kA', state: 'fail', engine: 'Short-circuit calculation', why: `${o.adds} The switchgear is rated for 25 kA.`, fix: 'Switchgear ratings' }
      : { name: 'Fault level at the main switchgear', value: `${o.ka} kA`, limit: 'at most 25 kA', state: 'pass', engine: 'Short-circuit calculation' },
    o.noIsland && s !== 'validated' ? { name: 'Lowest frequency after the grid is lost', value: '', limit: 'at least 47.5 Hz', state: 'not_checked', engine: 'Frequency simulation', why: 'The project has no data for island operation.', fix: 'Island data' } :
    { name: o.grid ? 'Lowest frequency after the grid is lost' : 'Lowest frequency after the largest unit is lost', value: '48.9 Hz', limit: 'at least 47.5 Hz', state: 'pass', engine: 'Frequency simulation' },
    ...(o.grid ? [s === 'validated' || early
      ? { name: 'Voltage unbalance at the grid connection', value: '0.8 %', limit: 'at most 2 %', state: 'pass' as const, engine: AC }
      : { name: 'Voltage unbalance at the grid connection', value: '', limit: 'at most 2 %', state: 'not_checked' as const, engine: AC, why: o.unbalance?.[0] ?? 'The load has no figure for its unbalance.', fix: o.unbalance?.[1] ?? 'Load data' }]
      : s === 'validated' ? [] : [{ name: 'Fault level with one generator running', value: '', limit: 'enough for the protection', state: 'not_checked' as const, engine: 'Short-circuit calculation', why: 'The relays have no settings yet.', fix: 'Protection settings' }]),
  ]
}

// ── The hours of the model, and the effects of known size ──
const gapText = (covers: string, share = false, other = 'Other weeks') => `The model covers ${covers}. ${other} can have more load or less wind and sun, so the real ${share ? 'delivery' : 'shortfall'} can be higher or lower.`
const YEAR: Site['time'] = { source: 'every hour of the year' }
const WEEK: Site['time'] = { source: 'one week of hours, repeated for the year', gap: gapText('one week and repeats it for the whole year') }
const WEEK_SHARE: Site['time'] = { ...WEEK, gap: gapText('one week and repeats it for the whole year', true) }
const LIBRARY = 'Assumed, library value'
/** Every connection of every board 0.103 h/yr, every breaker that alone feeds a load 0.30 h/yr (issue 01, condition 9 of the spec). */
const gear = (hours: number, per: Buy = {}): Sized => ({ label: 'Switchgear faults', switchgear: true, hours, per, source: LIBRARY })
const sized = (branches: number, gears: Sized, more: Sized[] = [], boards = 1): Sized[] => [gears,
  { label: `Breaker that fails to open (${branches} branches)`, hours: Math.round(branches * 0.79) / 1000, source: LIBRARY },
  { label: `Protection that trips without a fault (${boards} source busbar${boards === 1 ? '' : 's'})`, hours: boards * 0.1, source: LIBRARY }, ...more]

// ── Values still missing ──
const kindOf = (unit: string): GoalRow['kind'] => (unit.startsWith('€') ? 'Prices' : unit === 'km' ? 'Lengths and ratings' : unit === 'minutes' ? 'Limits' : 'Failure rates and repair times')
const LIB = 'Defaults library, 2026'
const missing = (rows: [string, string, string, string, string?][]) => (): GoalRow[] => rows.map(([id, label, unit, value, source]) => ({ id, label, unit, value, kind: kindOf(unit), short: id === 'short' ? 'Longest short interruption' : undefined, on: true, hint: '', source: source ?? (value === '' ? '' : unit.startsWith('€') ? 'Technology catalogue, 2026' : LIB) }))
const SHORT: [string, string, string, string, string] = ['short', 'Interruptions count as short up to', 'minutes', '3', 'EN 50160']
const GRID_OUT: [string, string, string, string, string] = ['gridout', 'Grid connection: share of the year without supply', '%', '0.21', 'Published data, 2026: one 110 kV breaker and one transformer']

const grid2 = (a: string, na: number, b: string, nb: number): Buy[][] => {
  const all: Buy[][] = []
  for (let i = 0; i <= na; i++) for (let j = 0; j <= nb; j++) all.push([{ [a]: i, [b]: j }])
  return all
}
const f = (v: number, lo: number, hi: number): Fig => ({ v, lo, hi })
const NOTHING_MORE = 'Nothing had to be added for that.'

// ── Campus diagrams ──
const dcCampus: OneLineCampus = {
  buses: [{ id: 'P', name: 'Grid connection', kv: 33 }, { id: 'A', name: 'Main board A', kv: 11 }, { id: 'B', name: 'Main board B', kv: 11 }, { id: 'I', name: 'IT board', kv: 11 }],
  sources: [{ id: 'grid', name: 'Grid', bus: 'P', glyph: 'grid', rating: '40 MW' }, { id: 'g', name: 'Generators', bus: 'A', glyph: 'thermal', rating: '10 MW each' }, { id: 'b', name: 'Battery', bus: 'B', glyph: 'battery', rating: '5 MW' }],
  loads: [{ id: 'aux', name: 'Offices', bus: 'A', rating: '2 MW' }, { id: 'cool', name: 'Cooling', bus: 'B', rating: '10 MW' }, { id: 'it', name: 'IT load', bus: 'I', rating: '28 MW', ups: true }],
  branches: [{ id: 'T1', name: 'T1', kind: 'transformer', from: 'P', to: 'A', rating: '50 MVA' }, { id: 'T2', name: 'T2', kind: 'transformer', from: 'P', to: 'B', rating: '50 MVA' }],
  switches: [{ id: 'BC', name: 'Coupler A–B', a: 'A', b: 'B', normal: 'open', control: 'remote' }, { id: 'TS', name: 'Transfer switch', a: 'A', b: 'B', to: 'I', normal: 'B', control: 'remote' }],
}
const UPS: OneLineState['elements'][string] = { status: 'in_service', word: 'UPS carries it' }
const dcOutages: Site['outages'] = [
  { id: 't2', label: 'Transformer T2 out',
    before: { elements: { T2: { status: 'out' }, B: { status: 'no_supply' }, I: { status: 'no_supply' }, it: UPS, cool: { status: 'not_served' }, b: { status: 'no_supply', word: 'waits' } } },
    after: { elements: { T2: { status: 'out' }, T1: { status: 'in_service', word: '82 %' }, it: UPS, cool: { status: 'interrupted', word: 'off for 0.1 s' } }, positions: { BC: 'closed', TS: 'A' } } },
  { id: 't2b', label: 'T2, fans of T1 and generators out', note: 'Switched over, T1 would carry 41 MVA. Without its fans it may carry only 36 MVA, so this position does not hold and gives no relief: cooling counts as not served.',
    before: { elements: { T2: { status: 'out' }, g: { status: 'out' }, B: { status: 'no_supply' }, I: { status: 'no_supply' }, it: UPS, cool: { status: 'not_served' }, b: { status: 'no_supply', word: 'waits' } } },
    after: { elements: { T2: { status: 'out' }, g: { status: 'out' }, T1: { status: 'overloaded', word: '112 %, overloaded' }, it: UPS, cool: { status: 'not_served' } }, positions: { BC: 'closed', TS: 'A' }, noRelief: true } },
  { id: 'grid', label: 'Grid connection out',
    before: { elements: { grid: { status: 'out' }, P: { status: 'no_supply' }, T1: { status: 'no_supply' }, T2: { status: 'no_supply' }, B: { status: 'no_supply' }, I: { status: 'no_supply' }, b: { status: 'no_supply', word: 'waits' }, cool: { status: 'not_served' }, aux: { status: 'interrupted', word: 'off for 20 s' }, it: UPS } },
    after: { elements: { grid: { status: 'out' }, P: { status: 'no_supply' }, T1: { status: 'no_supply' }, T2: { status: 'no_supply' }, cool: { status: 'interrupted', word: 'off for 20 s' }, aux: { status: 'interrupted', word: 'off for 20 s' }, it: UPS }, positions: { BC: 'closed', TS: 'A' } } },
]
const islandCampus: OneLineCampus = {
  buses: [{ id: 'M', name: 'Power station', kv: 11 }, { id: 'H', name: 'Hospital board', kv: 11 }, { id: 'V', name: 'Village board', kv: 11 }],
  sources: [{ id: 'sea', name: 'Sea cable', bus: 'M', glyph: 'grid', rating: 'not used' }, { id: 'd', name: 'Diesel sets', bus: 'M', glyph: 'thermal', rating: '3 MW each' }, { id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '6 MW' }, { id: 'pv', name: 'Solar', bus: 'V', glyph: 'sun', rating: '12 MW' }],
  loads: [{ id: 'hosp', name: 'Hospital', bus: 'H', rating: '2 MW' }, { id: 'home', name: 'Homes', bus: 'V', rating: '6 MW' }],
  branches: [{ id: 'C1', name: 'Hospital cable', kind: 'cable', from: 'M', to: 'H', rating: '1 km' }, { id: 'C2', name: 'Village cable', kind: 'cable', from: 'M', to: 'V', rating: '3 km' }],
  switches: [],
}
const SEA: OneLineState['elements'] = { sea: { status: 'no_supply', word: 'does not deliver' } }
const islandOutages: Site['outages'] = [
  { id: 'c1', label: 'Hospital cable out', before: { elements: { ...SEA, C1: { status: 'out' }, H: { status: 'no_supply' }, hosp: { status: 'not_served' } } } },
]
const townCampus: OneLineCampus = {
  ...islandCampus,
  buses: [...islandCampus.buses, { id: 'W', name: 'Waterworks', kv: 11 }],
  loads: [...islandCampus.loads, { id: 'water', name: 'Pumps', bus: 'W', rating: '1 MW' }],
  branches: [...islandCampus.branches, { id: 'C3', name: 'Water cable', kind: 'cable', from: 'V', to: 'W', rating: '2 km' }],
  switches: [{ id: 'TIE', name: 'Ring cable', a: 'H', b: 'W', normal: 'open', control: 'manual' }],
}
const townOutages: Site['outages'] = [
  { id: 'c1', label: 'Hospital cable out', before: { elements: { ...SEA, C1: { status: 'out' }, H: { status: 'no_supply' }, hosp: { status: 'not_served' } } },
    after: { elements: { ...SEA, C1: { status: 'out' }, hosp: { status: 'interrupted', word: 'off for 60 min' } }, positions: { TIE: 'closed' } } },
]
const plant = (o: { board: string; kv: number; sources: OneLineCampus['sources']; loads: OneLineCampus['loads']; mva?: string }): OneLineCampus => ({
  buses: [{ id: 'P', name: 'Grid connection', kv: 110 }, { id: 'M', name: o.board, kv: o.kv }],
  sources: [{ id: 'grid', name: 'Grid', bus: 'P', glyph: 'grid' }, ...o.sources], loads: o.loads,
  branches: [{ id: 'T1', name: 'T1', kind: 'transformer', from: 'P', to: 'M', rating: o.mva ?? '120 MVA' }], switches: [],
})
const plantOutage = (dead: string[], words: Record<string, string> = {}): Site['outages'] => [{ id: 't1', label: 'Transformer T1 out',
  before: { elements: { T1: { status: 'out' }, ...Object.fromEntries(dead.map(d => [d, { status: 'not_served' as const, word: words[d] }])) } } }]
const NO_SWITCH = 'This campus has no switches, so nothing can be switched over.'
const millCampus: OneLineCampus = {
  buses: [{ id: 'P', name: 'Grid connection', kv: 110 }, { id: 'G', name: 'Grinding board', kv: 11 }, { id: 'F', name: 'Flotation board', kv: 11 }, { id: 'W', name: 'Water board', kv: 11 }],
  sources: [{ id: 'grid', name: 'Grid', bus: 'P', glyph: 'grid', rating: '35 MW' }, { id: 'b', name: 'Batteries', bus: 'F', glyph: 'battery', rating: '15 MW' }],
  loads: [{ id: 'm', name: 'Mills', bus: 'G', rating: '18 MW' }, { id: 'x', name: 'Flotation', bus: 'F', rating: '5 MW' }, { id: 'p', name: 'Pumps', bus: 'W', rating: '3 MW' }],
  branches: [{ id: 'T1', name: 'T1', kind: 'transformer', from: 'P', to: 'G', rating: '40 MVA' }],
  switches: [{ id: 'R1', name: 'Ring G–F', a: 'G', b: 'F', normal: 'closed', control: 'remote' }, { id: 'R2', name: 'Ring F–W', a: 'F', b: 'W', normal: 'closed', control: 'remote' }, { id: 'R3', name: 'Ring W–G', a: 'W', b: 'G', normal: 'open', control: 'remote' }],
}
const millOutages: Site['outages'] = [
  { id: 'r2', label: 'Ring cable F–W out', before: { elements: { W: { status: 'no_supply' }, p: { status: 'not_served' } }, positions: { R2: 'open' } }, after: { elements: { p: { status: 'interrupted', word: 'off for 0.1 s' } }, positions: { R2: 'open', R3: 'closed' } } },
  { id: 't1', label: 'Transformer T1 out', before: { elements: { T1: { status: 'out' }, m: { status: 'not_served', word: 'stopped' } } } },
]

// ── Data centre ──
const dcSets = ([[0, 0, f(36.6, 36.2, 37), f(18.3, 17.9, 18.7)], [1, 0, f(20.7, 20.6, 20.8), f(2.7, 2.6, 2.8)], [1, 1, f(20.6, 20.5, 20.7), f(2.5, 2.5, 2.6)], [2, 0, f(18.3, 18.2, 18.4), f(0.28, 0.26, 0.3)],
  [1, 2, f(20.1, 20, 20.2), f(2.1, 2, 2.1)], [3, 0, f(18.1, 18, 18.2), f(0.06, 0.05, 0.06)], [4, 0, f(18.1, 18, 18.2), f(0.04, 0.04, 0.05)]] as [number, number, Fig, Fig][])
  .flatMap(([gen, bat, one, two]) => [{ buy: [{ gen, bat, tr: 0 }], figs: { lole: [one] } }, { buy: [{ gen, bat, tr: 1 }], figs: { lole: [two] } }])
const dc: Site = {
  id: 'dc', label: 'Data centre', siteType: 'Weak grid', figures: CALC, targets: [allLoad({ tight: 3 })], grid: 'connected', gridText: 'a grid connection of 40 MW',
  periods: [{ year: 2027, weight: 1, note: '', grow: 1 }],
  units: [{ id: 'gen', one: 'generator', many: 'generators', size: '10 MW each', price: [5.815] }, { id: 'bat', one: 'battery', many: 'batteries', size: '5 MW / 20 MWh each', price: [4.867] }, { id: 'tr', one: 'second transformer', many: 'transformers', size: '50 MVA', price: [1.76], single: true }],
  sets: dcSets, net: 0.5, unjudged: 18.4, time: WEEK, mustStay: true, maintenance: true, noFailure: { units: 'rooftop solar', one: true }, sized: sized(19, gear(2.342, { gen: 0.103, bat: 0.103 }), [{ label: 'Cooling, two of three units out', hours: 0.2, source: LIBRARY }]),
  rule: { words: 'Island limits in the optimisation', where: 'Solver settings', keeps: h => (h.gen ?? 0) >= 4 },
  offer: { not_reached: h => !h.tr, rule_only: h => (h.gen ?? 0) <= 3 },
  leftOver: 'What is left comes almost only from the one transformer: 18.1 h/yr. More generators or batteries do not help there, a second transformer does.',
  dimensioning: { text: NOTHING_MORE, capex: 0 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { times: 2.4 } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 6.4, short: 1.1, shortHours: 0.006, critical: 'critical load' }) }],
  co2: 41200, has: 'Grid connection 40 MW · 1 transformer of 50 MVA · 4 generators of 10 MW · UPS 40 MW for 10 min · rooftop solar', causesTitle: 'Which outages cause the shortfall',
  causes: [{ label: 'Transformer', base: 50, after: 12, fixed: h => (h.tr ? null : 18.1) }, { label: 'Grid connection', base: 28, after: 20 }, { label: 'Grid connection + generator', base: 15, after: 20 }, { label: 'Common cause: all generators', common: true, base: 3, after: 20 }, { label: 'Planned maintenance + grid connection', base: 2, after: 8 }, { label: 'Generators do not start in time', base: 1, after: 10 }, { label: 'Switching over', base: 1, after: 10 }],
  open: [{ label: 'Not judged', text: '0.1 h/yr: faults of the coupler itself', hours: 0.1 }, { label: 'Not checked', text: '0.2 h/yr: 38 rare outage states', hours: 0.2 }],
  checks: checks({ grid: true, ka: '22.4', kaHigh: '26.1', adds: 'The new generators add 3.7 kA.' }),
  control: [{ unit: 'Battery', does: 'Grid-forming (droop): it holds voltage and frequency when the grid is lost.' }, { unit: 'UPS', does: 'Grid-following with voltage control: it carries the critical load until the generators run.' }, { unit: 'Generators', does: 'Start when the grid is lost and share the load in proportion to their size.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: GB3, critical: true }) }],
  missing: missing([SHORT, ['mttf', 'Generator: failures', 'per year', '4'], ['mttr', 'Generator: repair time', 'hours', '48'], GRID_OUT, ['gen', 'Generator, 10 MW: price', '€ m each', '5.8'], ['tr', 'Second transformer, 50 MVA, with its bays: price', '€ m', '1.76'], ['solar', 'Rooftop solar: failures', 'per year', '']]),
  staleText: 'The critical load changed from 38 to 42 MW after this run. These figures are for 38 MW.', campus: dcCampus, outages: dcOutages,
}
const dcStaged: Site = {
  ...dc, id: 'dc_staged', label: 'Data centre, staged', figures: FAKE, gridText: 'a grid connection of 15 MW in 2027 and 55 MW from 2030', targets: [allLoad({ tight: 0.5 })], rule: undefined, offer: undefined, sets: undefined, net: 0, unjudged: 18.4,
  periods: [{ year: 2027, weight: 3, note: 'IT 12 MW · 15 MW from the grid', grow: 1.4 }, { year: 2030, weight: 5, note: 'IT 24 MW · 55 MW from the grid', grow: 0.6 }, { year: 2035, weight: 10, note: 'IT 36 MW · 55 MW from the grid', grow: 2.2 }],
  units: [{ ...dc.units[0], price: [5.8, 5.8, 5.8], factor: 0.45 }, { ...dc.units[1], price: [4.9, 4.1, 3.5], factor: 0.72 }],
  model: { base: 13, floor: 0.3, plans: [[{}, {}, {}], [{ gen: 1 }, {}, {}], [{ gen: 2 }, {}, {}], [{ gen: 2 }, {}, { bat: 1 }], [{ gen: 3 }, {}, {}], [{ gen: 3 }, {}, { bat: 1 }], [{ gen: 3 }, {}, { gen: 1 }], [{ gen: 3 }, {}, { gen: 1, bat: 1 }], [{ gen: 2, bat: 2 }, {}, { bat: 1 }]] },
  leftOver: 'What is left comes mostly from the transformers. More generators or batteries do not help there.',
  dimensioning: { text: 'Added for that: 1 generator of 10 MW in 2027: the grid connection is still too small for the load.', capex: 5.8 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1.9 }, bare: { times: 3.4 } },
  checks: checks({ grid: true, ka: '22.4', kaHigh: '26.1', adds: 'The new generators add 3.7 kA.', last: 2 }),
  causes: dc.causes.map(c => ({ ...c, fixed: undefined })), campus: { ...dcCampus, sources: dcCampus.sources.map(x => (x.id === 'grid' ? { ...x, rating: '55 MW' } : x)), loads: dcCampus.loads.map(x => (x.id === 'it' ? { ...x, rating: '36 MW' } : x)) },
  has: 'Grid connection 55 MW from 2030 · 2 transformers of 50 MVA · 4 generators of 10 MW · UPS 40 MW for 10 min · rooftop solar',
}

// ── Microgrid ──
/** With the failure of the shared fuel store. All load is calculated. The hospital's own figure lies between its cable alone and all load; it is invented. */
const mgSets = ([[0, 0, f(7.9, 7.6, 8.2), f(5.9, 5.6, 6.3)], [1, 0, f(2.7, 2.7, 2.8), f(0.8, 0.7, 0.9)], [0, 1, f(3.5, 3.3, 3.7), f(1.6, 1.4, 1.7)], [2, 0, f(2.4, 2.4, 2.5), f(0.5, 0.5, 0.5)]] as [number, number, Fig, Fig][])
  .flatMap(([gen, bat, one, two]) => [[one, 0], [two, 1]].map(([all, feed]) => {
    const a = all as Fig, wire = feed ? 0 : 1.95, part = (x: number) => wire + Math.max(x - wire, 0) * 0.4
    return { buy: [{ gen, bat, feed: feed as number }], figs: { lole: [a], crit: [f(part(a.v), part(a.lo), part(a.hi))] } }
  }))
const microgrid: Site = {
  ...dc, id: 'microgrid', label: 'Microgrid', siteType: 'Off-grid', figures: `${CALC.replace('Everything else', 'The hospital’s own shortfall and everything else')}`, grid: 'absent', gridText: 'no grid connection',
  targets: [allLoad({ tight: 3 }), hospital(1)], rule: undefined, unjudged: undefined, net: 0, noFailure: { units: 'solar and wind' }, mustStay: undefined, maintenance: undefined, complete: undefined, sized: sized(8, gear(2.333, { gen: 0.103, bat: 0.103, feed: -0.394 })),
  units: [{ id: 'gen', one: 'diesel set', many: 'diesel sets', size: '3 MW each', price: [1.4] }, { id: 'bat', one: 'battery', many: 'batteries', size: '3 MW / 12 MWh each', price: [2.9] }, { id: 'feed', one: 'second hospital cable', many: 'cables', size: '1 km', single: true }],
  sets: mgSets, offer: { not_reached: h => !h.feed },
  restsOn: { text: 'This rests on an assumed cable of 1 km to the hospital. At 2 km the cable alone gives 3.9 h/yr, and only a second one helps.', unless: 'feed' },
  leftOver: 'What is left for the hospital comes from its one cable: 1.95 h/yr. More diesel sets or batteries do not help there, a second cable does.',
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without its own units nothing supplies this site, so every hour would be a shortfall.' } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 1.7, short: 2.3, shortHours: 0.013, crit: true }) }],
  co2: 18600, has: '3 diesel sets of 3 MW · wind 6 MW · solar 12 MW. The sea cable is taken as not delivering.',
  causes: [{ label: 'Hospital cable', base: 26, after: 10, fixed: h => (h.feed ? null : 1.95) }, { label: 'Diesel set', base: 30, after: 4 }, { label: 'Diesel set + diesel set', base: 16, after: 4 }, { label: 'No wind and no sun + diesel set', base: 16, after: 4 }, { label: 'Common cause: shared fuel store', common: true, base: 8, after: 6, fixed: () => 0.46 }, { label: 'Diesel sets do not start in time', base: 4, after: 4 }],
  open: [{ label: 'Not judged', text: 'none' }, { label: 'Not checked', text: '< 0.1 h/yr: 12 rare outage states', hours: 0.05 }],
  checks: checks({ grid: false, carries: 'Cable', ka: '9.8', kaHigh: '26.4', adds: 'The new diesel set adds 2.1 kA.' }),
  notApplicable: { names: 'Reactive power and voltage unbalance at the grid connection', why: 'this site has no grid connection' },
  control: [{ unit: 'Diesel sets', does: 'Hold voltage and frequency (droop) and share the load in proportion to their size.' }, { unit: 'Wind and solar', does: 'Follow the voltage and reduce output when frequency rises.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: GB3, hospital: true }) }],
  missing: missing([SHORT, ['mttf', 'Diesel set: failures', 'per year', '4'], ['mttr', 'Diesel set: repair time', 'hours', '48'], ['fuel', 'Shared fuel store: failures', 'per year', '0.05'], ['fuelr', 'Shared fuel store: repair time', 'hours', '24'], ['solar', 'Solar and wind: failures', 'per year', ''], ['cable', 'Hospital cable: length', 'km', '1', 'Assumed, not measured'], ['gen', 'Diesel set, 3 MW: price', '€ m each', '1.4'], ['feed', 'Second hospital cable: price', '€ m', '']]),
  staleText: 'The load of the homes changed from 6 to 7 MW after this run. These figures are for 6 MW.', campus: islandCampus, outages: islandOutages, switchNote: NO_SWITCH,
}
const microgridStaged: Site = {
  ...microgrid, id: 'microgrid_staged', label: 'Microgrid, staged', figures: FAKE, sets: undefined, net: 0,
  targets: [allLoad({ tight: 3 }), hospital(1)], offer: { not_reached: h => !h.feed },
  periods: [{ year: 2027, weight: 3, note: '8 MW of load', grow: 1 }, { year: 2030, weight: 5, note: '10 MW of load', grow: 1.4 }, { year: 2035, weight: 10, note: '13 MW of load · new waterworks', grow: 2 }],
  units: [{ ...microgrid.units[0], price: [1.4, 1.4, 1.4], factor: 0.3 }, { ...microgrid.units[1], price: [2.9, 2.5, 2.1], factor: 0.5 }, microgrid.units[2]],
  model: {
    base: 5.4, floor: 0, fixed: h => (h.feed ? 0 : 1.95), also: { crit: (x, h) => { const wire = h.feed ? 0 : 1.95; return wire + (x - wire) * 0.4 } },
    plans: [[{}, {}, {}], [{ gen: 1 }, {}, {}], [{ gen: 1 }, {}, { gen: 1 }], [{ gen: 1 }, {}, { gen: 2 }], [{ gen: 1 }, {}, { bat: 1 }], [{ gen: 2 }, {}, { bat: 1 }], [{ gen: 1, feed: 1 }, {}, { gen: 1 }], [{ gen: 1, feed: 1 }, {}, {}]],
  },
  dimensioning: { text: 'Added for that: 1 diesel set of 3 MW in 2030 and 1 in 2035, as the load grows.', capex: 2.8 },
  baselines: { dimensioned: { times: 1 }, today: { why: 'From 2030 the load is larger than the units of today, so it is not served even without an outage.' }, bare: { why: 'Without its own units nothing supplies this site, so every hour would be a shortfall.' } },
  causes: microgrid.causes.map(c => (c.common ? { ...c, fixed: undefined } : c)), checks: checks({ grid: false, carries: 'Cable', ka: '12.6', kaHigh: '26.4', adds: 'The new diesel sets add 4.2 kA.', last: 2 }),
  has: '3 diesel sets of 3 MW · wind 6 MW · solar 12 MW. The sea cable is taken as not delivering.', campus: townCampus, outages: townOutages, switchNote: undefined,
}

// ── Hydrogen ──
const H2: Fig = f(99.4, 99.2, 99.6)
const hydrogen: Site = {
  ...dc, id: 'hydrogen', label: 'Hydrogen', siteType: 'Strong grid', gridText: 'a grid connection of 200 MW', targets: [contract('Hydrogen', 't', [4000], 99.8)], rule: undefined, net: 0.1, unjudged: undefined, time: WEEK_SHARE, noFailure: { units: 'wind and solar' }, mustStay: undefined, sized: sized(12, gear(2.1)),
  figures: 'Hydrogen delivered per set: calculated on 22 December, without load flow, on a plan that changes with the interest rate. Everything else on this page is invented.',
  units: [{ id: 'store', one: 'hydrogen store', many: 'hydrogen stores', size: 'twice as large as today', price: [2.6] }, { id: 'ely', one: 'electrolyser as 4 × 15 MW', many: '', size: 'instead of 1 × 60 MW', price: [8.4], single: true }, { id: 'conn', one: 'second grid connection', many: '', size: '200 MW', price: [11.5], single: true }],
  sets: [{ buy: [{}], figs: { share: [H2] } }, { buy: [{ store: 1 }], figs: { share: [f(99.9, 99.8, 100)] } }, { buy: [{ ely: 1 }], figs: { share: [{ ...f(100, 100, 100), none: true }] } }, { buy: [{ conn: 1 }], figs: { share: [H2] } }],
  offer: { not_reached: h => !h.store && !h.ely }, leftOver: 'What is left comes from the one electrolyser. A second grid connection changes nothing there; smaller electrolysers or a larger store would.',
  dimensioning: { text: NOTHING_MORE, capex: 0 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without an electrolyser this site makes no hydrogen.' } },
  tables: [{ title: 'Hydrogen', rows: productRows('Hydrogen', 't', [4000], 0.46) }, { title: 'Electric load', rows: loadRows({ mw: 40, short: 0.9, shortHours: 0.004, hours: v => 0.4 + v, counted: false }) }],
  co2: 27400, has: 'Grid connection 200 MW · 1 transformer of 120 MVA · electrolyser 60 MW · wind 120 MW · solar 80 MW · hydrogen store', causesTitle: 'Which outages cost hydrogen',
  causes: [{ label: 'Electrolyser', base: 62, after: 62 }, { label: 'Grid connection, little wind and sun', base: 14, after: 14 }, { label: 'Electrolyser + grid connection', base: 6, after: 6 }, { label: 'Transformer', base: 9, after: 9 }, { label: 'Planned maintenance', base: 6, after: 6 }, { label: 'Electrolyser restarts after an outage', base: 3, after: 3 }],
  open: [{ label: 'Not judged', text: '1 t/yr: how fast the electrolyser follows a voltage dip', amount: 1 }, { label: 'Not checked', text: '2 t/yr: 21 rare outage states', amount: 2 }],
  checks: checks({ grid: true, ka: '19.6', kaHigh: '25.8', adds: 'The electrolyser adds 1.4 kA.' }),
  control: [{ unit: 'Batteries', does: 'Grid-forming (droop): they carry the process load when the grid is lost.' }, { unit: 'Electrolyser', does: 'Reduces its power first, so that the process load stays supplied.' }],
  goalGroups: () => [productGoals('Hydrogen', '4,000 t a year'), { title: 'Electric load', intro: 'The process load of this site, 40 MW.', rows: loadGoals() }],
  missing: missing([SHORT, ['ely', 'Electrolyser: share of the year out', '%', '4'], ['elyr', 'Electrolyser: repair time', 'hours', '48'], GRID_OUT, ['solar', 'Wind and solar: failures', 'per year', ''], ['st', 'Hydrogen store: price', '€ m each', '2.6']]),
  staleText: 'The hydrogen contract changed from 4,000 to 4,400 t a year after this run. These figures are for 4,000 t.',
  campus: plant({ board: 'Main board', kv: 33, sources: [{ id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '120 MW' }, { id: 'pv', name: 'Solar', bus: 'M', glyph: 'sun', rating: '80 MW' }, { id: 'b', name: 'Battery', bus: 'M', glyph: 'battery', rating: '10 MW' }], loads: [{ id: 'e', name: 'Electrolyser', bus: 'M', glyph: 'electrolyzer', rating: '60 MW' }, { id: 'p', name: 'Process', bus: 'M', rating: '40 MW' }] }),
  outages: plantOutage(['e'], { e: '24 of 60 MW' }), switchNote: NO_SWITCH,
}
const h2Years = [2000, 4000, 6000]
const hydrogenStaged: Site = {
  ...hydrogen, id: 'hydrogen_staged', label: 'Hydrogen, staged', figures: FAKE, sets: undefined, offer: undefined, net: 0, targets: [contract('Hydrogen', 't', h2Years, 99.9)],
  periods: [{ year: 2027, weight: 3, note: 'contract 2,000 t a year', grow: 0.8 }, { year: 2030, weight: 5, note: 'contract 4,000 t a year', grow: 1 }, { year: 2035, weight: 10, note: 'contract 6,000 t a year', grow: 1.6 }],
  units: [{ id: 'ely', one: 'electrolyser', many: 'electrolysers', size: '15 MW each', price: [14.2, 12.9, 11.6], factor: 0.55 }, { id: 'store', one: 'hydrogen store', many: 'hydrogen stores', size: '5 t each', price: [2.6, 2.6, 2.6], factor: 0.6 }],
  model: { base: 1.3, floor: 0.05, plans: [[{}, {}, {}], [{ store: 1 }, {}, {}], [{ store: 1 }, {}, { store: 1 }], [{ store: 1 }, {}, { ely: 1 }], [{ store: 1 }, { ely: 1 }, {}], [{ store: 1 }, {}, { ely: 1, store: 1 }], [{ ely: 1 }, {}, { store: 1 }]] },
  leftOver: 'What is left comes mostly from the only transformer. More electrolysers or stores do not help there.',
  dimensioning: { text: 'Added for that: 2 electrolysers of 15 MW in 2035 and a store of 10 t in 2027, as the contract grows.', capex: 28.4 },
  baselines: { dimensioned: { times: 1 }, today: { why: 'Without a store the contract is not met from 2030, even without an outage.' }, bare: { why: 'Without an electrolyser this site makes no hydrogen.' } },
  tables: [{ title: 'Hydrogen', rows: productRows('Hydrogen', 't', h2Years, 0.46) }, hydrogen.tables[1]],
  causes: [{ label: 'Electrolyser', base: 52, after: 34 }, { label: 'Grid connection, little wind and sun', base: 20, after: 18 }, { label: 'Electrolyser + grid connection', base: 6, after: 6 }, { label: 'Transformer', base: 12, after: 28 }, { label: 'Planned maintenance', base: 7, after: 9 }, { label: 'Electrolyser restarts after an outage', base: 3, after: 5 }],
  checks: checks({ grid: true, ka: '19.6', kaHigh: '25.8', adds: 'The new units add 1.4 kA.', last: 2 }),
  goalGroups: () => [productGoals('Hydrogen', '2,000 t a year from 2027, 4,000 t from 2030, 6,000 t from 2035'), { title: 'Electric load', intro: 'The process load of this site, 40 MW.', rows: loadGoals() }],
  staleText: 'The hydrogen contract for 2035 changed from 6,000 to 6,600 t a year after this run. These figures are for 6,000 t.',
}

// ── Hybrid plant ──
const EXPORT = 165000
const hybrid: Site = {
  ...dc, id: 'hybrid', label: 'Hybrid plant', siteType: 'Strong grid', figures: FAKE, grid: 'export', gridText: 'a grid connection of 70 MW for export', sets: undefined, rule: undefined, offer: undefined, net: 0, unjudged: undefined, time: YEAR, noFailure: { units: 'wind and solar' }, mustStay: undefined, sized: sized(6, gear(0.7)),
  targets: [{ id: 'share', name: 'Export', counted: { ...share('Export', 'the failure-free export'), label: 'Export delivered' }, limit: 97, tight: 99.7, of: { unit: 'MWh', amount: [EXPORT], text: 'what the plant as first dimensioned would deliver without failures' } }],
  units: [{ id: 'tr', one: 'spare transformer', many: 'spare transformers', size: '70 MVA', price: [2.3], factor: 0.35 }, { id: 'bat', one: 'battery', many: 'batteries', size: '10 MW / 20 MWh each', price: [6.1], factor: 0.7 }],
  model: { plans: grid2('tr', 1, 'bat', 2), base: 5.2, floor: 0.4 },
  leftOver: 'What is left comes mostly from the grid connection. Nothing the site can buy helps there.',
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without wind and solar this site has nothing to export.' } },
  tables: [{ title: 'Export', rows: [{ id: 'share', label: 'Export delivered', engine: SIM, target: 'share' }, { id: 'got', label: 'Delivered', sub: true, engine: SIM, cell: v => `${n0((1 - v / 100) * EXPORT)} MWh/yr` }, { id: 'out', label: 'Hours with the export connection out', engine: SIM, cell: v => `${n0(v * 40)} h/yr` }, { id: 'times', label: 'Times the export stops', engine: SIM, firstWhy: NO_FREQ, cell: v => `${n1(0.6 + v)} a year` }] }],
  co2: 0, has: 'Grid connection 70 MW · wind 60 MW · solar 50 MWp · battery 10 MW', causesTitle: 'Which outages cost export',
  causes: [{ label: 'Transformer', base: 58, after: 22 }, { label: 'Grid connection', base: 24, after: 46 }, { label: 'Collector cable', base: 14, after: 25 }, { label: 'Planned maintenance', base: 4, after: 7 }],
  open: [{ label: 'Not judged', text: 'outages of wind turbines and solar inverters: no failure data' }, { label: 'Not checked', text: '40 MWh/yr: 9 rare outage states', amount: 40 }],
  checks: checks({ grid: true, unbalance: ['Wind and solar have no figure for their unbalance.', 'Assets & sizing'], ka: '14.2', kaHigh: '25.3', adds: 'The new unit adds 0.9 kA.' }),
  control: [{ unit: 'Wind and solar', does: 'Grid-following with voltage control at the grid connection.' }, { unit: 'Battery', does: 'Grid-following: it fills gaps in the export.' }],
  goalGroups: () => [{ title: 'Export', reference: { text: `Reference: ${n0(EXPORT)} MWh a year. That is what the plant as first dimensioned would deliver without failures, on the same weather. It is the same for every design, so a design with more units can pass 100 %.` }, rows: [
    row('share', 'Export delivered', '% of the failure-free export', 'Energy that reaches the grid, on average per year.', x => `at least ${x} % of the export of the plant as first dimensioned without failures`, { word: 'at least', value: '97', on: true, source: 'Contract guarantees of wind farms, about 97 % of the time (Sandia, 2013); here it counts energy' }),
    row('out', 'Hours with the export connection out', 'h per year', 'However much could have been exported in them.', x => `at most ${x} h a year without export`)] }],
  noMeaning: 'This site has no load of its own, so hours and energy of load not served do not apply.',
  missing: missing([['tr', 'Transformer: failures', 'per year', '0.015', 'Published data, 2026'], ['trr', 'Transformer: repair time', 'hours', '1178.5', 'Published data, 2026'], GRID_OUT, ['wind', 'Wind turbines: failures', 'per year', ''], ['solar', 'Solar inverters: failures', 'per year', ''], ['trp', 'Spare transformer, 70 MVA: price', '€ m each', '2.3']]),
  staleText: 'The wind power changed from 60 to 66 MW after this run. These figures are for 60 MW.',
  campus: plant({ board: 'Collector board', kv: 33, mva: '70 MVA', sources: [{ id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '60 MW' }, { id: 'pv', name: 'Solar', bus: 'M', glyph: 'sun', rating: '50 MWp' }, { id: 'b', name: 'Battery', bus: 'M', glyph: 'battery', rating: '10 MW' }], loads: [] }),
  outages: plantOutage(['M', 'w', 'pv', 'b'], { M: 'cut off', w: 'no export', pv: 'no export', b: 'no export' }), switchNote: NO_SWITCH,
}

// ── Ammonia ──
const nh3 = [18250, 36500, 54750]
const ammonia: Site = {
  ...hydrogen, id: 'ammonia', label: 'Ammonia, staged', figures: FAKE, targets: [contract('Ammonia', 't', nh3, 99.8)], sets: undefined, offer: undefined, net: 0, noFailure: { units: 'wind, solar, the synthesis unit, the hydrogen store and the ammonia tank' }, sized: sized(14, gear(2.4), [{ label: 'Plant controls, a pair', share: 0.01, source: LIBRARY }]),
  periods: [{ year: 2027, weight: 3, note: 'contract 50 t a day', grow: 0.4 }, { year: 2030, weight: 5, note: 'contract 100 t a day', grow: 0.8 }, { year: 2035, weight: 10, note: 'contract 150 t a day', grow: 1 }],
  units: [{ id: 'ely', one: 'electrolyser', many: 'electrolysers', size: '10 MW each', price: [9.5, 8.6, 7.7], factor: 0.5 }, { id: 'tank', one: 'ammonia tank', many: 'ammonia tanks', size: '2,000 t each', price: [4, 4, 4], factor: 0.5 }],
  model: { base: 3, floor: 0.2, plans: [[{}, {}, {}], [{ tank: 1 }, {}, {}], [{ tank: 1 }, {}, { tank: 1 }], [{ tank: 1 }, { ely: 1 }, {}], [{ tank: 1 }, { ely: 1 }, { tank: 1 }], [{ tank: 1 }, { ely: 1 }, { ely: 1 }], [{ tank: 1 }, { ely: 1 }, { ely: 1, tank: 1 }], [{ ely: 1 }, { ely: 1 }, {}]] },
  leftOver: 'What is left comes mostly from the only synthesis unit. More electrolysers or tanks do not help there.',
  dimensioning: { text: 'Added for that: a hydrogen store of 20 t and an ammonia tank of 5,000 t in 2027.', capex: 18.2 },
  baselines: { dimensioned: { times: 1 }, today: { why: 'Without a store and a tank the contract is not met, even without an outage.' }, bare: { why: 'Without an electrolyser this site makes no ammonia.' } },
  tables: [{ title: 'Ammonia', rows: [...productRows('Ammonia', 't', nh3, 6.2), { id: 'bought', label: 'Bought in, not counted as delivered', engine: 'Cost optimisation', cell: (v, _j, i) => `${n0(v / 100 * nh3[i])} t/yr` }] }, { title: 'Electric load', rows: loadRows({ mw: 40, short: 0.9, shortHours: 0.004, hours: v => 0.4 + v * 0.2, counted: false }) }],
  has: 'Grid connection 200 MW · 1 transformer of 120 MVA · electrolysers 60 MW · synthesis unit 160 t a day', causesTitle: 'Which outages cost ammonia',
  causes: [{ label: 'Synthesis unit', base: 30, after: 46 }, { label: 'Electrolyser', base: 34, after: 20 }, { label: 'Grid connection, little wind and sun', base: 18, after: 12 }, { label: 'Electrolyser + synthesis unit', base: 6, after: 5 }, { label: 'Transformer', base: 6, after: 9 }, { label: 'Synthesis unit restarts after an outage', base: 6, after: 8 }],
  open: [{ label: 'Not judged', text: '4 t/yr: island operation, the project has no data for it', amount: 4 }, { label: 'Not checked', text: '6 t/yr: 21 rare outage states', amount: 6 }],
  checks: checks({ grid: true, noIsland: true, ka: '19.6', kaHigh: '25.8', adds: 'The new units add 1.4 kA.', last: 2 }),
  goalGroups: () => [productGoals('Ammonia', '50 t a day from 2027, 100 t from 2030, 150 t from 2035'), { title: 'Electric load', intro: 'The process load of this site, 40 MW.', rows: loadGoals() }],
  missing: missing([SHORT, ['syn', 'Synthesis unit: failures', 'per year', ''], GRID_OUT, ['elyp', 'Electrolyser, 10 MW: price in 2027', '€ m each', '9.5'], ['tank', 'Ammonia tank, 2,000 t: price', '€ m each', '4']]),
  staleText: 'The ammonia contract for 2035 changed from 150 to 160 t a day after this run. These figures are for 150 t.',
}

// ── Concentrator ──
const ore = [160000, 200000, 240000]
const concentrator: Site = {
  ...dc, id: 'concentrator', label: 'Concentrator, staged', figures: FAKE, gridText: 'a grid connection of 25 MW, and 35 MW from 2035', sets: undefined, rule: undefined, offer: undefined, net: 0, unjudged: undefined, noFailure: { units: 'crushers, mills, flotation and solar' }, mustStay: undefined, maintenance: undefined, sized: sized(15, gear(0.4, { bat: 0.1 })),
  time: { source: '1,030 hours in a row, scaled to the year', gap: gapText('1,030 hours in a row and scales them to the whole year', false, 'Other times of the year') },
  targets: [allLoad({ tight: 0.5 }), { ...contract('Concentrate', 't', ore, 99.5) }],
  periods: [{ year: 2027, weight: 3, note: '800 t of ore an hour · grid not firm', grow: 1 }, { year: 2030, weight: 5, note: '1,000 t of ore an hour', grow: 0.5 }, { year: 2035, weight: 10, note: '1,200 t of ore an hour', grow: 1.6 }],
  units: [{ id: 'bat', one: 'battery', many: 'batteries', size: '5 MW / 20 MWh each', price: [4.9, 4.1, 3.5], factor: 0.35 }, { id: 'pile', one: 'stockpile extension', many: 'stockpile extensions', size: '20,000 t', price: [1.8, 1.8, 1.8], factor: 0.9 }],
  model: { base: 14, floor: 0.3, also: { share: x => 0.05 + x * 0.05 }, plans: [[{}, {}, {}], [{ bat: 1 }, {}, {}], [{ bat: 1 }, {}, { bat: 1 }], [{ bat: 2 }, {}, {}], [{ bat: 2 }, {}, { pile: 1 }], [{ bat: 2 }, {}, { bat: 1 }], [{ bat: 2 }, { pile: 1 }, { bat: 1 }], [{ bat: 3 }, {}, {}]] },
  leftOver: 'What is left comes mostly from the only transformer. More batteries do not help there.',
  dimensioning: { text: NOTHING_MORE, capex: 0 }, baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { times: 2.2 } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 21, short: 1.4, shortHours: 0.008 }) }, { title: 'Concentrate', rows: [{ id: 'share', label: 'Concentrate delivered', engine: SIM, target: 'share' }, { id: 'conc', label: 'Not delivered', sub: true, engine: SIM, cell: (v, _j, i) => `${n0((0.05 + v * 0.05) / 100 * ore[i])} t/yr` }] }],
  co2: 52300, has: 'Grid connection 25 MW, 35 MW from 2035 · 1 transformer of 40 MVA · 2 mill lines, 3 from 2035 · ore stockpile 60,000 t',
  causes: [{ label: 'Grid connection', base: 55, after: 28 }, { label: 'Grid curtailed, as the connection is not firm', base: 25, after: 14 }, { label: 'Transformer', base: 9, after: 38 }, { label: 'Grid connection + battery', base: 6, after: 11 }, { label: 'Mills restart after an outage', base: 5, after: 9 }],
  open: [{ label: 'Not judged', text: '0.1 h/yr: island operation, the project has no data for it', hours: 0.1 }, { label: 'Not checked', text: '0.1 h/yr: 17 rare outage states', hours: 0.1 }],
  checks: checks({ grid: true, noIsland: true, ka: '16.9', kaHigh: '25.6', adds: 'The new batteries add 0.8 kA.', last: 2 }),
  control: [{ unit: 'Batteries', does: 'Grid-forming (droop): they carry pumps and thickeners when the grid is lost.' }, { unit: 'Mills', does: 'Stop first and restart one after the other.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: GB3 }) }, productGoals('Concentrate', '160,000 t a year from 2027, 200,000 t from 2030, 240,000 t from 2035')],
  missing: missing([SHORT, ['mill', 'Crushers and mills: failures', 'per year', ''], ['tr', 'Transformer: repair time', 'hours', '1178.5', 'Published data, 2026'], GRID_OUT, ['bat', 'Battery, 5 MW / 20 MWh: price in 2027', '€ m each', '4.9'], ['pile', 'Stockpile extension: price', '€ m each', '1.8']]),
  staleText: 'The ore feed for 2035 changed from 1,200 to 1,300 t an hour after this run. These figures are for 1,200 t.', campus: millCampus, outages: millOutages,
}
// ── The one example that may say “Validated” (VALIDATED-1). Set last, so that no other site takes it over. ──
dc.assumes = [{ kind: 'Failure rates and repair times', label: 'Transformer: failures', value: '0.015 per year', source: 'Published data, 2026' }, { kind: 'Failure rates and repair times', label: 'Transformer: repair time', value: '1178.5 hours', source: 'Published data, 2026' }]
dc.completeNote = 'This example has failure data for rooftop solar, and switchboards in two sections. As shipped, no template reads “reached”: each has units without failure data.'
dc.complete = {
  figures: 'An example with made-up additions. The shortfall of each set was calculated on 22 December, without load flow; everything else is invented.', noFailure: undefined,
  sized: dc.sized.map(x => (x.switchgear ? { ...x, label: 'Switchgear faults, boards in two sections', hours: 0.5, per: { gen: 0.05, bat: 0.05 } } : x)),
  missing: () => dc.missing().map(q => (q.id === 'solar' ? { ...q, value: '0.1', source: LIB } : q)),
}
dc.exampleNote = 'None of the nine templates gets this word as it is shipped, mainly because most of them calculate one week and repeat it for the year. This example has a full year, failure data for every unit, and switchboards in two sections.'
dc.example = {
  ...dc.complete, figures: 'An example with made-up additions, to show the word once. No template reaches it as shipped.', time: YEAR, unjudged: undefined,
  open: [{ label: 'Not judged', text: 'none' }, { label: 'Not checked', text: 'none' }],
  assumes: [...dc.assumes, { kind: 'Load', label: 'Load in every hour of the year', value: '8,760 hours', source: 'Made up for this example' }, { kind: 'Weather', label: 'Sun and temperature in every hour of the year', value: '8,760 hours', source: 'Made up for this example' }],
}
export const SITES: Site[] = [dc, dcStaged, microgrid, microgridStaged, hydrogen, hydrogenStaged, hybrid, ammonia, concentrator]
export const siteById = (id: string) => SITES.find(s => s.id === id) ?? dc
