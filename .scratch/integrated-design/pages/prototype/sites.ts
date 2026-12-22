// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The example sites, one per site type. EVERY FIGURE HERE IS INVENTED; they only agree with each other.
// This file is the only one that names a site type (GENERIC-1). In the app these facts come from the project.
import type { OneLineCampus, OneLineState } from './oneline'
import type { Buy, Check, Counted, GoalGroup, GoalRow, RunState, Site, TableRow } from './data'

const n1 = (x: number) => x.toFixed(1)
const n0 = (x: number) => Math.round(x).toLocaleString('en')
const small = (x: number) => (x < 0.005 ? '< 0.01' : x.toFixed(2))

// ── What the goal counts ──
const LOAD: Counted = { label: 'Expected shortfall', noun: 'the shortfall', unit: 'h/yr', long: 'h a year', digits: 1, causes: 'Which outages cause the shortfall' }
const lost = (what: string, unit = 't'): Counted => ({ label: `${what} not delivered`, noun: `the ${what.toLowerCase()} not delivered`, unit: `${unit}/yr`, long: `${unit} a year`, digits: 0, causes: `Which outages cost ${what.toLowerCase()}` })

// ── Rows of "Before and after" ──
const SIM = 'Outage simulation'
const NO_SHORT = 'not judged: the simulation works in steps of one hour'
const NO_FREQ = 'not judged: single outages are not counted yet'
/** Long and short interruptions stand apart, never only as a sum (SWITCHING-3). */
const loadRows = (o: { mw: number; short: number; shortHours: number; critical?: string; hours?: (v: number) => number }): TableRow[] => {
  const h = o.hours ?? ((v: number) => v)
  return [
    { id: 'lole', label: 'Expected shortfall', engine: SIM, cell: v => `${n1(h(v))} h/yr` },
    { id: 'long', label: 'interruptions longer than 3 min', sub: true, engine: SIM, firstLabel: 'interruptions longer than 3 min, number not counted yet', cell: (v, judged) => `${n1(h(v) - Math.min(o.shortHours, h(v)))} h/yr${judged ? ` · ${n1(0.2 + h(v) * 0.17)} a year` : ''}` },
    { id: 'short', label: 'interruptions up to 3 min', sub: true, engine: SIM, firstWhy: NO_SHORT, cell: () => `${small(o.shortHours)} h/yr · ${n1(o.short)} a year` },
    { id: 'ens', label: 'Energy not supplied', engine: SIM, cell: v => `${n0(h(v) * o.mw)} MWh/yr` },
    ...(o.critical ? [{ id: 'crit', label: `Outage hours: ${o.critical}`, engine: SIM, firstWhy: 'not judged: critical load is not reported on its own yet', cell: (v: number) => `${n1(h(v) * 0.33)} h/yr` }] : []),
  ]
}
const productRows = (what: string, unit: string, contract: number, perHour: number): TableRow[] => [
  { id: 'lost', label: `${what} not delivered`, engine: SIM, cell: v => `${n0(v)} ${unit}/yr` },
  { id: 'share', label: 'share of the contract', sub: true, engine: SIM, cell: v => `${n1((100 * v) / contract)} %` },
  { id: 'below', label: 'Hours below the contract', engine: SIM, cell: v => `${n0(v / perHour)} h/yr` },
  { id: 'times', label: 'Times below the contract', engine: SIM, firstWhy: NO_FREQ, cell: v => `${n1(1 + v / perHour / 14)} a year` },
]

// ── Goal rows ──
const row = (id: string, label: string, unit: string, hint: string, say: (v: string) => string, more: Partial<GoalRow> = {}): GoalRow => ({ id, label, unit, hint, say, value: '', on: false, source: '', ...more })
const typed = (value: string): Partial<GoalRow> => ({ value, on: true, typed: true })
const loadGoals = (o: { lole?: Partial<GoalRow>; critical?: string } = {}): GoalRow[] => [
  row('lole', 'Allowed shortfall', 'hours per year', 'Hours in which some of the load is not served, on average per year. Long and short interruptions both count.', x => `at most ${x} h of shortfall a year`, o.lole),
  row('ens', 'Energy not supplied', '‱ of demand', 'How much energy is missing, not only for how long.', x => `at most ${x} ‱ of the energy not supplied`),
  row('freq', 'Outages', 'per year', 'How often the supply is interrupted. Interruptions up to 3 min and longer ones are counted apart.', x => `at most ${x} outages a year`, { missingWhy: 'The outage simulation does not count single outages yet.' }),
  ...(o.critical ? [row('crit', `Outage hours: ${o.critical}`, 'hours per year', 'Only the load marked critical counts, after UPS and batteries.', x => `at most ${x} outage hours a year for the ${o.critical}`, { missingWhy: 'The outage simulation does not report the critical load on its own yet.' })] : []),
]
const GB3: Partial<GoalRow> = { value: '3', on: true, source: 'Site type: 3 h/yr, as in Great Britain’s supply standard' }
const productGoals = (what: string, unit: string, value: string): GoalRow[] => [
  row('lost', `${what} not delivered`, `${unit} per year`, `How much less ${what.toLowerCase()} than the contract asks for, on average per year.`, x => `at most ${Number(x).toLocaleString('en')} ${unit} of ${what.toLowerCase()} a year not delivered`, typed(value)),
  row('below', 'Hours below the contract', 'hours per year', 'Hours in which less is delivered than promised, however little is missing.', x => `at most ${x} h a year below the contract`),
  row('times', 'Times below the contract', 'per year', 'How often a delivery falls short, however briefly.', x => `at most ${x} times a year below the contract`, { missingWhy: 'The outage simulation does not count single outages yet.' }),
]

// ── Grid checks ──
const AC = 'AC load flow'
const checks = (o: { grid: boolean; carries?: string; noIsland?: boolean; unbalance?: [string, string]; ka: string; kaHigh: string; adds: string }) => (s: RunState): Check[] => [
  { name: `${o.carries ?? 'Transformer'} loading, highest hour`, value: '78 %', limit: 'at most 100 %', state: 'pass', engine: AC },
  { name: 'Voltage at every busbar', value: '0.97 to 1.03 pu', limit: '0.95 to 1.05 pu', state: 'pass', engine: AC },
  ...(o.grid ? [{ name: 'Reactive power at the grid connection', value: 'power factor 0.98', limit: 'at least 0.95', state: 'pass' as const, engine: AC }] : []),
  s === 'check_fails'
    ? { name: 'Fault level at the main switchgear', value: `${o.kaHigh} kA`, limit: 'at most 25 kA', state: 'fail', engine: 'Short-circuit calculation', why: `${o.adds} The switchgear is rated for 25 kA.`, fix: 'Switchgear ratings' }
    : { name: 'Fault level at the main switchgear', value: `${o.ka} kA`, limit: 'at most 25 kA', state: 'pass', engine: 'Short-circuit calculation' },
  o.noIsland && s !== 'validated' ? { name: 'Lowest frequency after the grid is lost', value: '', limit: 'at least 47.5 Hz', state: 'not_checked', engine: 'Frequency simulation', why: 'The project has no data for island operation.', fix: 'Connection & grid' } :
  { name: o.grid ? 'Lowest frequency after the grid is lost' : 'Lowest frequency after the largest unit is lost', value: '48.9 Hz', limit: 'at least 47.5 Hz', state: 'pass', engine: 'Frequency simulation' },
  ...(o.grid ? [s === 'validated'
    ? { name: 'Voltage unbalance at the grid connection', value: '0.8 %', limit: 'at most 2 %', state: 'pass' as const, engine: AC }
    : { name: 'Voltage unbalance at the grid connection', value: '', limit: 'at most 2 %', state: 'not_checked' as const, engine: AC, why: o.unbalance?.[0] ?? 'The load has no figure for its unbalance.', fix: o.unbalance?.[1] ?? 'Load data' }]
    : s === 'validated' ? [] : [{ name: 'Fault level with one generator running', value: '', limit: 'enough for the protection', state: 'not_checked' as const, engine: 'Short-circuit calculation', why: 'The relays have no settings yet.', fix: 'Protection settings' }]),
]

// ── Values still missing ──
const LIB = 'Defaults library, 2026'
const missing = (rows: [string, string, string, string][]) => (): GoalRow[] => rows.map(([id, label, unit, value]) => ({ id, label, unit, value, on: true, hint: '', source: id === 'short' ? 'EN 50160' : unit.startsWith('€') ? 'Technology catalogue, 2026' : LIB }))
const SHORT: [string, string, string, string] = ['short', 'Interruptions count as short up to', 'minutes', '3']
const GRID_OUT: [string, string, string, string] = ['gridout', 'Grid connection: outages', 'per year', '0.8']

const grid2 = (a: string, na: number, b: string, nb: number): Buy[][] => {
  const all: Buy[][] = []
  for (let i = 0; i <= na; i++) for (let j = 0; j <= nb; j++) all.push([{ [a]: i, [b]: j }])
  return all
}
const NOTHING_MORE = 'Nothing had to be added for that.'

// ── Campus diagrams ──
const dcCampus: OneLineCampus = {
  buses: [{ id: 'P', name: 'Grid connection', kv: 110 }, { id: 'A', name: 'Main board A', kv: 20 }, { id: 'B', name: 'Main board B', kv: 20 }],
  sources: [{ id: 'grid', name: 'Grid', bus: 'P', glyph: 'grid', rating: '60 MW' }, { id: 'g', name: 'Generators', bus: 'A', glyph: 'thermal', rating: '6 × 5 MW' }, { id: 'b', name: 'Battery', bus: 'B', glyph: 'battery', rating: '5 MW' }],
  loads: [{ id: 'it', name: 'IT load', bus: 'A', rating: '28 MW', ups: true }, { id: 'aux', name: 'Offices', bus: 'A', rating: '2 MW' }, { id: 'cool', name: 'Cooling', bus: 'B', rating: '10 MW' }],
  branches: [{ id: 'T1', name: 'T1', kind: 'transformer', from: 'P', to: 'A', rating: '40 MVA' }, { id: 'T2', name: 'T2', kind: 'transformer', from: 'P', to: 'B', rating: '40 MVA' }],
  switches: [{ id: 'BC', name: 'Coupler A–B', a: 'A', b: 'B', normal: 'open', control: 'remote' }],
}
const dcOutages: Site['outages'] = [
  { id: 't2', label: 'Transformer T2 out',
    before: { elements: { T2: { status: 'out' }, B: { status: 'no_supply' }, cool: { status: 'not_served', word: 'not served' }, b: { status: 'no_supply', word: 'waits for the grid' } } },
    after: { elements: { T2: { status: 'out' }, T1: { status: 'in_service', word: '98 %' }, cool: { status: 'interrupted', word: 'interrupted 0.1 s' } }, positions: { BC: 'closed' } } },
  { id: 't2b', label: 'Transformer T2 + battery out', note: 'Switched over, T1 would carry more than its rating. This position does not hold, so it gives no relief: cooling is not served.',
    before: { elements: { T2: { status: 'out' }, B: { status: 'no_supply' }, cool: { status: 'not_served' }, b: { status: 'out' } } },
    after: { elements: { T2: { status: 'out' }, b: { status: 'out' }, T1: { status: 'overloaded', word: '112 %: overloaded' }, cool: { status: 'not_served', word: 'not counted as served' } }, positions: { BC: 'closed' } } },
  { id: 'grid', label: 'Grid connection out',
    before: { elements: { grid: { status: 'out' }, P: { status: 'no_supply' }, T1: { status: 'no_supply' }, T2: { status: 'no_supply' }, B: { status: 'no_supply' }, b: { status: 'no_supply', word: 'waits for a supply' }, cool: { status: 'not_served' }, aux: { status: 'interrupted', word: 'interrupted 20 s' }, it: { status: 'in_service', word: 'UPS carries it' } } },
    after: { elements: { grid: { status: 'out' }, P: { status: 'no_supply' }, T1: { status: 'no_supply' }, T2: { status: 'no_supply' }, cool: { status: 'interrupted', word: 'interrupted 20 s' }, aux: { status: 'interrupted', word: 'interrupted 20 s' }, it: { status: 'in_service', word: 'UPS carries it' } }, positions: { BC: 'closed' } } },
]
const islandCampus: OneLineCampus = {
  buses: [{ id: 'M', name: 'Power station board', kv: 20 }, { id: 'H', name: 'Hospital board', kv: 20 }, { id: 'V', name: 'Village board', kv: 20 }],
  sources: [{ id: 'sea', name: 'Sea cable', bus: 'M', glyph: 'grid', rating: 'not used' }, { id: 'd', name: 'Diesel sets', bus: 'M', glyph: 'thermal', rating: '5 × 2 MW' }, { id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '6 MW' }, { id: 'pv', name: 'Solar', bus: 'V', glyph: 'sun', rating: '4 MW' }, { id: 'b', name: 'Battery', bus: 'H', glyph: 'battery', rating: '2 MW' }],
  loads: [{ id: 'hosp', name: 'Hospital', bus: 'H', rating: '2 MW' }, { id: 'home', name: 'Homes', bus: 'V', rating: '6 MW' }],
  branches: [{ id: 'C1', name: 'Cable 1', kind: 'cable', from: 'M', to: 'H', rating: '12 MVA' }, { id: 'C2', name: 'Cable 2', kind: 'cable', from: 'M', to: 'V', rating: '12 MVA' }],
  switches: [{ id: 'TIE', name: 'Ring cable', a: 'H', b: 'V', normal: 'open', control: 'manual' }],
}
const SEA: OneLineState['elements'] = { sea: { status: 'no_supply', word: 'does not deliver' } }
const islandOutages: Site['outages'] = [
  { id: 'c2', label: 'Cable 2 out',
    before: { elements: { ...SEA, C2: { status: 'out' }, V: { status: 'no_supply' }, home: { status: 'not_served' }, pv: { status: 'no_supply', word: 'stops with the board' } } },
    after: { elements: { ...SEA, C2: { status: 'out' }, home: { status: 'interrupted', word: 'interrupted 60 min' } }, positions: { TIE: 'closed' } } },
]
const plant = (o: { board: string; kv: number; sources: OneLineCampus['sources']; loads: OneLineCampus['loads']; mva?: string }): OneLineCampus => ({
  buses: [{ id: 'P', name: 'Grid connection', kv: 110 }, { id: 'M', name: o.board, kv: o.kv }],
  sources: [{ id: 'grid', name: 'Grid', bus: 'P', glyph: 'grid' }, ...o.sources], loads: o.loads,
  branches: [{ id: 'T1', name: 'T1', kind: 'transformer', from: 'P', to: 'M', rating: o.mva ?? '120 MVA' }], switches: [],
})
const plantOutage = (dead: string[], words: Record<string, string> = {}): Site['outages'] => [{ id: 't1', label: 'Transformer T1 out',
  before: { elements: { T1: { status: 'out' }, ...Object.fromEntries(dead.map(d => [d, { status: 'not_served' as const, word: words[d] }])) } } }]

const dc: Site = {
  id: 'dc', label: 'Data centre', siteType: 'Weak grid', counted: LOAD, grid: 'connected', gridText: 'a grid connection of 60 MW',
  periods: [{ year: 2027, weight: 1, note: '', grow: 1 }],
  units: [{ id: 'gen', one: 'generator', many: 'generators', size: '5 MW each', price: [4.1], factor: 0.45 }, { id: 'bat', one: 'battery', many: 'batteries', size: '5 MW / 10 MWh each', price: [3.6], factor: 0.72 }],
  plans: grid2('gen', 3, 'bat', 2).filter(([b]) => !(b.gen === 3 && b.bat === 2)), base: 14.8, floor: 0.3, goal: 3, tight: 0.5,
  leftOver: 'What is left comes mostly from the transformers. More generators or batteries do not help there.',
  dimensioning: { text: NOTHING_MORE, capex: 0 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { times: 3.1 } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 6.4, short: 1.1, shortHours: 0.006, critical: 'critical load' }) }],
  co2: 41200, co2Row: '41,200 t', has: 'Grid connection 60 MW · 2 transformers of 40 MVA · 4 generators of 5 MW · UPS 40 MW for 10 min',
  causes: [{ label: 'Grid connection', base: 62, after: 33, state: 'grid' }, { label: 'Grid connection + generator', base: 15, after: 13 }, { label: 'Transformer', base: 10, after: 25, state: 't2' }, { label: 'Common cause: all generators', base: 5, after: 13 }, { label: 'Planned maintenance + grid connection', base: 3, after: 4 }, { label: 'Generators do not start in time', base: 4, after: 9 }, { label: 'Switching over', base: 1, after: 2 }],
  open: [{ label: 'Not judged', text: '0.1 h/yr: faults of the coupler itself' }, { label: 'Not checked', text: '0.2 h/yr: 38 rare outage states' }],
  checks: checks({ grid: true, ka: '22.4', kaHigh: '26.1', adds: 'The two new generators add 3.7 kA.' }),
  control: [{ unit: 'Battery', does: 'Grid-forming (droop): it holds voltage and frequency when the grid is lost.' }, { unit: 'UPS', does: 'Grid-following with voltage control: it carries the critical load until the generators run.' }, { unit: 'Generators', does: 'Start when the grid is lost and share the load in proportion to their size.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: GB3, critical: 'critical load' }) }],
  missing: missing([SHORT, ['mttf', 'Generator: failures', 'per year', '4'], ['mttr', 'Generator: repair time', 'hours', '48'], GRID_OUT, ['gen', 'Generator, 5 MW: price', '€ m each', '4.1'], ['bat', 'Battery, 5 MW / 10 MWh: price', '€ m each', '3.6']]),
  staleText: 'The critical load changed from 38 to 42 MW after this run. These figures are for 38 MW.', campus: dcCampus, outages: dcOutages,
}
const dcStaged: Site = {
  ...dc, id: 'dc_staged', label: 'Data centre, staged', gridText: 'a grid connection of 15 MW in 2027 and 55 MW from 2030',
  periods: [{ year: 2027, weight: 3, note: 'IT 12 MW · 15 MW from the grid', grow: 1.4 }, { year: 2030, weight: 5, note: 'IT 24 MW · 55 MW from the grid', grow: 0.6 }, { year: 2035, weight: 10, note: 'IT 36 MW · 55 MW from the grid', grow: 2.2 }],
  units: [{ ...dc.units[0], price: [4.1, 4.1, 4.1] }, { ...dc.units[1], price: [3.6, 3.0, 2.5] }],
  plans: [[{}, {}, {}], [{ gen: 1 }, {}, {}], [{ gen: 2 }, {}, {}], [{ gen: 2 }, {}, { bat: 1 }], [{ gen: 3 }, {}, {}], [{ gen: 3 }, {}, { bat: 1 }], [{ gen: 3 }, {}, { gen: 1 }], [{ gen: 3 }, {}, { gen: 1, bat: 1 }], [{ gen: 2, bat: 2 }, {}, { bat: 1 }]],
  dimensioning: { text: 'Added for that: 1 generator of 5 MW in 2027: the grid connection is still too small for the load.', capex: 4.1 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1.9 }, bare: { times: 3.4 } },
  has: 'Grid connection 55 MW from 2030 · 2 transformers of 40 MVA · 4 generators of 5 MW · UPS 40 MW for 10 min',
}
const microgrid: Site = {
  ...dc, id: 'microgrid', label: 'Microgrid, off-grid', siteType: 'Off-grid', grid: 'absent', gridText: 'no grid connection',
  units: [{ id: 'gen', one: 'diesel set', many: 'diesel sets', size: '2 MW each', price: [1.4], factor: 0.42 }, { id: 'bat', one: 'battery', many: 'batteries', size: '2 MW / 8 MWh each', price: [2.2], factor: 0.6 }],
  plans: grid2('gen', 2, 'bat', 2), base: 9.6, floor: 0.4, goal: 3, tight: 0.6,
  leftOver: 'What is left comes mostly from the two cables. More diesel sets or batteries do not help there.',
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without its own units nothing supplies this site, so every hour would be a shortfall.' } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 1.7, short: 2.3, shortHours: 0.013, critical: 'hospital' }) }],
  co2: 18600, co2Row: '18,600 t', has: '3 diesel sets of 2 MW · wind 6 MW · solar 4 MW · battery 2 MW. The sea cable is taken as not delivering.',
  causes: [{ label: 'Diesel set', base: 34, after: 20 }, { label: 'Diesel set + diesel set', base: 24, after: 14 }, { label: 'No wind and no sun + diesel set', base: 20, after: 12 }, { label: 'Cable', base: 8, after: 28, state: 'c2' }, { label: 'Common cause: all diesel sets', base: 8, after: 12 }, { label: 'Diesel sets do not start in time', base: 3, after: 6 }, { label: 'Switching over', base: 3, after: 8 }],
  open: [{ label: 'Not judged', text: 'none' }, { label: 'Not checked', text: '0.1 h/yr: 12 rare outage states' }],
  checks: checks({ grid: false, carries: 'Cable', ka: '9.8', kaHigh: '26.4', adds: 'The new diesel sets add 2.1 kA.' }),
  notApplicable: { names: 'Reactive power and voltage unbalance at the grid connection', why: 'this site has no grid connection' },
  control: [{ unit: 'Diesel sets', does: 'Hold voltage and frequency (droop) and share the load in proportion to their size.' }, { unit: 'Battery', does: 'Grid-forming (droop): it takes over while a diesel set starts.' }, { unit: 'Wind and solar', does: 'Follow the voltage and reduce output when frequency rises.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: GB3, critical: 'hospital' }) }],
  missing: missing([SHORT, ['mttf', 'Diesel set: failures', 'per year', '4'], ['mttr', 'Diesel set: repair time', 'hours', '48'], ['cable', 'Cable: repair time', 'hours', '72'], ['gen', 'Diesel set, 2 MW: price', '€ m each', '1.4'], ['bat', 'Battery, 2 MW / 8 MWh: price', '€ m each', '2.2']]),
  staleText: 'The load of the homes changed from 6 to 7 MW after this run. These figures are for 6 MW.', campus: islandCampus, outages: islandOutages,
}
const hydrogen: Site = {
  ...dc, id: 'hydrogen', label: 'Hydrogen', siteType: 'Strong grid', counted: lost('Hydrogen'), gridText: 'a grid connection of 120 MW',
  units: [{ id: 'ely', one: 'electrolyser stack', many: 'electrolyser stacks', size: '10 MW each', price: [9.5], factor: 0.4 }, { id: 'store', one: 'hydrogen store', many: 'hydrogen stores', size: '5 t each', price: [2.6], factor: 0.55 }],
  plans: grid2('ely', 2, 'store', 3), base: 210, floor: 12, goal: 40, tight: 10,
  leftOver: 'What is left comes mostly from the only transformer. More electrolysers or stores do not help there.',
  dimensioning: { text: 'Added for that: 1 battery of 10 MW / 20 MWh: without it the contract is missed in 60 hours even when nothing fails.', capex: 5.8 },
  baselines: { dimensioned: { times: 1 }, today: { times: 1.7 }, bare: { why: 'Without an electrolyser this site makes no hydrogen.' } },
  tables: [{ title: 'Hydrogen', rows: productRows('Hydrogen', 't', 4000, 0.46) }, { title: 'Electric load', rows: loadRows({ mw: 40, short: 0.9, shortHours: 0.004, hours: v => 0.4 + v * 0.01 }) }],
  co2: 27400, co2Row: '27,400 t', has: 'Grid connection 120 MW · 1 transformer of 120 MVA · electrolyser 60 MW · wind 120 MW · solar 80 MW · hydrogen store 10 t',
  causes: [{ label: 'Electrolyser stack', base: 41, after: 28 }, { label: 'Grid connection, little wind and sun', base: 27, after: 20 }, { label: 'Electrolyser stack + compressor', base: 12, after: 10 }, { label: 'Transformer', base: 9, after: 30, state: 't1' }, { label: 'Planned maintenance', base: 8, after: 6 }, { label: 'Electrolyser restarts after an outage', base: 3, after: 6 }],
  open: [{ label: 'Not judged', text: '1 t/yr: how fast the electrolyser follows a voltage dip' }, { label: 'Not checked', text: '2 t/yr: 21 rare outage states' }],
  checks: checks({ grid: true, ka: '19.6', kaHigh: '25.8', adds: 'The new units add 1.4 kA.' }),
  control: [{ unit: 'Batteries', does: 'Grid-forming (droop): they carry the process load when the grid is lost.' }, { unit: 'Electrolyser', does: 'Reduces its power first, so that the process load stays supplied.' }],
  goalGroups: () => [{ title: 'Hydrogen', contract: '4,000 t a year', rows: productGoals('Hydrogen', 't', '40') }, { title: 'Electric load', intro: 'The process load of this site, 40 MW.', rows: loadGoals() }],
  missing: missing([SHORT, ['ely', 'Electrolyser stack: failures', 'per year', '1.5'], ['elyr', 'Electrolyser stack: repair time', 'hours', '120'], GRID_OUT, ['elyp', 'Electrolyser stack, 10 MW: price', '€ m each', '9.5'], ['st', 'Hydrogen store, 5 t: price', '€ m each', '2.6']]),
  staleText: 'The hydrogen contract changed from 4,000 to 4,400 t a year after this run. These figures are for 4,000 t.',
  campus: plant({ board: 'Main board', kv: 33, sources: [{ id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '120 MW' }, { id: 'pv', name: 'Solar', bus: 'M', glyph: 'sun', rating: '80 MW' }, { id: 'b', name: 'Battery', bus: 'M', glyph: 'battery', rating: '10 MW' }], loads: [{ id: 'e', name: 'Electrolyser', bus: 'M', glyph: 'electrolyzer', rating: '60 MW' }, { id: 'p', name: 'Process', bus: 'M', rating: '40 MW' }] }),
  outages: plantOutage(['e'], { e: '24 of 60 MW' }), switchNote: 'This campus has no switches, so nothing can be switched over.',
}
const hybrid: Site = {
  ...dc, id: 'hybrid', label: 'Hybrid plant', siteType: 'Strong grid', counted: lost('Export', 'MWh'), grid: 'export', gridText: 'a grid connection of 70 MW for export',
  units: [{ id: 'tr', one: 'spare transformer', many: 'spare transformers', size: '70 MVA', price: [2.3], factor: 0.35 }, { id: 'bat', one: 'battery', many: 'batteries', size: '10 MW / 20 MWh each', price: [6.1], factor: 0.7 }],
  plans: grid2('tr', 1, 'bat', 2), base: 3900, floor: 300, goal: 2000, tight: 400,
  leftOver: 'What is left comes mostly from the grid connection. Nothing the site can buy helps there.',
  baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without wind and solar this site has nothing to export.' } },
  tables: [{ title: 'Export', rows: [{ id: 'lost', label: 'Export not delivered', engine: SIM, cell: v => `${n0(v)} MWh/yr` }, { id: 'share', label: 'share of the promised export', sub: true, engine: SIM, cell: v => `${n1(v / 1650)} %` }, { id: 'below', label: 'Hours below the promised export', engine: SIM, cell: v => `${n0(v / 28)} h/yr` }, { id: 'times', label: 'Times below the promised export', engine: SIM, firstWhy: NO_FREQ, cell: v => `${n1(0.6 + v / 900)} a year` }] }],
  co2: 0, co2Row: '0 t', has: 'Grid connection 70 MW · wind 60 MW · solar 50 MWp · battery 10 MW',
  causes: [{ label: 'Transformer', base: 58, after: 22, state: 't1' }, { label: 'Grid connection', base: 20, after: 40 }, { label: 'Collector cable', base: 12, after: 22 }, { label: 'Wind turbines + solar inverter', base: 6, after: 10 }, { label: 'Planned maintenance', base: 3, after: 6 }],
  open: [{ label: 'Not judged', text: 'none' }, { label: 'Not checked', text: '40 MWh/yr: 9 rare outage states' }],
  checks: checks({ grid: true, unbalance: ['Wind and solar have no figure for their unbalance.', 'Assets & sizing'], ka: '14.2', kaHigh: '25.3', adds: 'The new unit adds 0.9 kA.' }),
  control: [{ unit: 'Wind and solar', does: 'Grid-following with voltage control at the grid connection.' }, { unit: 'Battery', does: 'Grid-following: it fills gaps in the promised export.' }],
  goalGroups: () => [{ title: 'Export', contract: '165,000 MWh a year', rows: [
    row('lost', 'Export not delivered', 'MWh per year', 'How much less than promised reaches the grid because something is out, on average per year.', x => `at most ${Number(x).toLocaleString('en')} MWh of export a year not delivered`, typed('2000')),
    row('below', 'Hours below the promised export', 'hours per year', 'Hours in which less is exported than promised, however little is missing.', x => `at most ${x} h a year below the promised export`)] }],
  noMeaning: 'This site has no load of its own, so hours and energy of load not served do not apply.',
  missing: missing([['tr', 'Transformer: failures', 'per year', '0.02'], ['trr', 'Transformer: repair time', 'hours', '2000'], GRID_OUT, ['trp', 'Spare transformer, 70 MVA: price', '€ m each', '2.3'], ['bat', 'Battery, 10 MW / 20 MWh: price', '€ m each', '6.1']]),
  staleText: 'The promised export changed from 165,000 to 172,000 MWh a year after this run. These figures are for 165,000 MWh.',
  campus: plant({ board: 'Collector board', kv: 33, mva: '70 MVA', sources: [{ id: 'w', name: 'Wind', bus: 'M', glyph: 'renewable', rating: '60 MW' }, { id: 'pv', name: 'Solar', bus: 'M', glyph: 'sun', rating: '50 MWp' }, { id: 'b', name: 'Battery', bus: 'M', glyph: 'battery', rating: '10 MW' }], loads: [] }),
  outages: plantOutage(['M', 'w', 'pv', 'b'], { M: 'cut off from the grid', w: 'no export', pv: 'no export', b: 'no export' }), switchNote: 'This campus has no switches, so nothing can be switched over.',
}
const ammonia: Site = {
  ...hydrogen, id: 'ammonia', label: 'Ammonia, staged', counted: lost('Ammonia'), gridText: 'a grid connection of 200 MW',
  periods: [{ year: 2027, weight: 3, note: 'contract 50 t a day', grow: 0.35 }, { year: 2030, weight: 5, note: 'contract 100 t a day', grow: 0.7 }, { year: 2035, weight: 10, note: 'contract 150 t a day', grow: 1 }],
  units: [{ id: 'ely', one: 'electrolyser stack', many: 'electrolyser stacks', size: '10 MW each', price: [9.5, 8.6, 7.7], factor: 0.5 }, { id: 'tank', one: 'ammonia tank', many: 'ammonia tanks', size: '2,000 t each', price: [4, 4, 4], factor: 0.6 }],
  plans: [[{}, {}, {}], [{ tank: 1 }, {}, {}], [{ tank: 1 }, {}, { tank: 1 }], [{ tank: 1 }, { ely: 1 }, {}], [{ tank: 1 }, { ely: 1 }, { tank: 1 }], [{ tank: 1 }, { ely: 1 }, { ely: 1 }], [{ tank: 1 }, { ely: 1 }, { ely: 1, tank: 1 }], [{ ely: 1 }, { ely: 1 }, {}]],
  base: 900, floor: 40, goal: 300, tight: 60, leftOver: 'What is left comes mostly from the only synthesis unit. More electrolysers or tanks do not help there.',
  dimensioning: { text: NOTHING_MORE, capex: 0 }, baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { why: 'Without an electrolyser this site makes no ammonia.' } },
  tables: [{ title: 'Ammonia', rows: productRows('Ammonia', 't', 54750, 6.2) }, { title: 'Electric load', rows: loadRows({ mw: 40, short: 0.9, shortHours: 0.004, hours: v => 0.4 + v * 0.002 }) }],
  has: 'Grid connection 200 MW · 1 transformer of 120 MVA · electrolysers 60 MW · synthesis unit 160 t a day · ammonia tank 5,000 t',
  causes: [{ label: 'Synthesis unit', base: 30, after: 46 }, { label: 'Electrolyser stack', base: 34, after: 20 }, { label: 'Grid connection, little wind and sun', base: 18, after: 12 }, { label: 'Electrolyser stack + synthesis unit', base: 6, after: 5 }, { label: 'Transformer', base: 6, after: 9, state: 't1' }, { label: 'Synthesis unit restarts after an outage', base: 6, after: 8 }],
  open: [{ label: 'Not judged', text: '4 t/yr: island operation, the project has no data for it' }, { label: 'Not checked', text: '6 t/yr: 21 rare outage states' }],
  checks: checks({ grid: true, noIsland: true, ka: '19.6', kaHigh: '25.8', adds: 'The new units add 1.4 kA.' }),
  goalGroups: () => [{ title: 'Ammonia', contract: '50, 100 and 150 t a day', rows: productGoals('Ammonia', 't', '300') }, { title: 'Electric load', intro: 'The process load of this site, 40 MW.', rows: loadGoals() }],
  missing: missing([SHORT, ['syn', 'Synthesis unit: failures', 'per year', '3'], ['synr', 'Synthesis unit: repair time', 'hours', '36'], GRID_OUT, ['elyp', 'Electrolyser stack, 10 MW: price in 2027', '€ m each', '9.5'], ['tank', 'Ammonia tank, 2,000 t: price', '€ m each', '4']]),
  staleText: 'The ammonia contract for 2035 changed from 150 to 160 t a day after this run. These figures are for 150 t.',
}
const concentrator: Site = {
  ...dc, id: 'concentrator', label: 'Concentrator, staged', gridText: 'a grid connection of 25 MW, and 35 MW from 2035',
  periods: [{ year: 2027, weight: 3, note: '800 t of ore an hour · grid not firm', grow: 1 }, { year: 2030, weight: 5, note: '1,000 t of ore an hour', grow: 0.5 }, { year: 2035, weight: 10, note: '1,200 t of ore an hour', grow: 1.6 }],
  units: [{ id: 'bat', one: 'battery', many: 'batteries', size: '5 MW / 20 MWh each', price: [4.9, 4.1, 3.5], factor: 0.35 }, { id: 'pile', one: 'stockpile extension', many: 'stockpile extensions', size: '20,000 t', price: [1.8, 1.8, 1.8], factor: 0.9 }],
  plans: [[{}, {}, {}], [{ bat: 1 }, {}, {}], [{ bat: 1 }, {}, { bat: 1 }], [{ bat: 2 }, {}, {}], [{ bat: 2 }, {}, { pile: 1 }], [{ bat: 2 }, {}, { bat: 1 }], [{ bat: 2 }, { pile: 1 }, { bat: 1 }], [{ bat: 3 }, {}, {}]],
  base: 14, floor: 0.3, goal: 3, tight: 0.5, leftOver: 'What is left comes mostly from the only transformer. More batteries do not help there.',
  dimensioning: { text: NOTHING_MORE, capex: 0 }, baselines: { dimensioned: { times: 1 }, today: { times: 1 }, bare: { times: 2.2 } },
  tables: [{ title: 'Electric load', rows: loadRows({ mw: 21, short: 1.4, shortHours: 0.008 }) }, { title: 'Concentrate', rows: [{ id: 'conc', label: 'Concentrate not produced', engine: SIM, cell: v => `${n0(v * 26)} t/yr` }, { id: 'ship', label: 'share of the yearly production', sub: true, engine: SIM, cell: v => `${n1(v * 0.012)} %` }] }],
  co2: 52300, co2Row: '52,300 t', has: 'Grid connection 25 MW, 35 MW from 2035 · 1 transformer of 40 MVA · 2 mill lines, 3 from 2035 · ore stockpile 60,000 t',
  causes: [{ label: 'Grid connection', base: 55, after: 28 }, { label: 'Grid curtailed, as the connection is not firm', base: 25, after: 14 }, { label: 'Transformer', base: 9, after: 38, state: 't1' }, { label: 'Grid connection + battery', base: 6, after: 11 }, { label: 'Mills restart after an outage', base: 5, after: 9 }],
  open: [{ label: 'Not judged', text: '0.1 h/yr: island operation, the project has no data for it' }, { label: 'Not checked', text: '0.1 h/yr: 17 rare outage states' }],
  checks: checks({ grid: true, noIsland: true, ka: '16.9', kaHigh: '25.6', adds: 'The new batteries add 0.8 kA.' }),
  control: [{ unit: 'Batteries', does: 'Grid-forming (droop): they carry pumps and thickeners when the grid is lost.' }, { unit: 'Mills', does: 'Stop first and restart one after the other.' }],
  goalGroups: () => [{ title: 'Electric load', rows: loadGoals({ lole: { value: '3', on: true, source: 'Site type: 3 h/yr, as in Great Britain’s supply standard' } }) }, { title: 'Concentrate', contract: 'one ship every 21 days', rows: [row('conc', 'Concentrate not produced', 't per year', 'What the mills miss and the ore stockpile cannot make good, on average per year.', x => `at most ${Number(x).toLocaleString('en')} t of concentrate a year not produced`)] }],
  missing: missing([SHORT, ['mill', 'Mill line: restart time', 'hours', '2'], ['tr', 'Transformer: repair time', 'hours', '2000'], GRID_OUT, ['bat', 'Battery, 5 MW / 20 MWh: price in 2027', '€ m each', '4.9'], ['pile', 'Stockpile extension: price', '€ m each', '1.8']]),
  staleText: 'The ore feed for 2035 changed from 1,200 to 1,300 t an hour after this run. These figures are for 1,200 t.',
  campus: plant({ board: 'Plant board', kv: 11, mva: '40 MVA', sources: [{ id: 'b', name: 'Battery', bus: 'M', glyph: 'battery', rating: '10 MW' }], loads: [{ id: 'm', name: 'Mills', bus: 'M', rating: '18 MW' }, { id: 'x', name: 'Flotation', bus: 'M', rating: '5 MW' }] }),
  outages: plantOutage(['m'], { m: 'stopped' }), switchNote: 'This campus has no switches, so nothing can be switched over.',
}
export const SITES: Site[] = [dc, dcStaged, microgrid, hydrogen, hybrid, ammonia, concentrator]
export const siteById = (id: string) => SITES.find(s => s.id === id) ?? dc
