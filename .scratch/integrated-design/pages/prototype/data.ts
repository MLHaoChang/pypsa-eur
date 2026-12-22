// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Every figure here is invented. They only have to agree with each other.
export type Version = 'first' | 'full'
export type RunState =
  | 'reached' | 'validated' | 'check_fails' | 'not_reached' | 'quick' | 'running' | 'stopped' | 'failed' | 'stale' | 'empty'

export const STATES: { id: RunState; label: string; only?: Version }[] = [
  { id: 'reached', label: 'Goal reached, not validated' },
  { id: 'validated', label: 'Validated', only: 'full' },
  { id: 'check_fails', label: 'A grid check fails' },
  { id: 'not_reached', label: 'Goal not reached' },
  { id: 'quick', label: 'Quick estimate', only: 'full' },
  { id: 'running', label: 'Running' },
  { id: 'stopped', label: 'Cancelled' },
  { id: 'failed', label: 'Run failed' },
  { id: 'stale', label: 'Out of date' },
  { id: 'empty', label: 'Not run yet' },
]

/** One set of upgrades the search simulated. capex in € m, shortfall in h/yr with its 95 % range. */
export interface Point {
  id: string; gens: number; bats: number; capex: number; yearly: number
  lole: number; lo: number; hi: number; ens: number; co2: number
  /** false: another set costs no more and is more reliable. */
  front: boolean
}
const p = (gens: number, bats: number, lole: number, lo: number, hi: number, ens: number, front = true): Point => {
  const capex = Math.round((gens * 4.1 + bats * 3.6) * 10) / 10
  return { id: `g${gens}b${bats}`, gens, bats, capex, yearly: Math.round(capex * 0.102 * 10) / 10, lole, lo, hi, ens, co2: 41200 + gens * 60, front }
}
export const POINTS: Point[] = [
  p(0, 0, 14.8, 13.1, 16.5, 96),
  p(0, 1, 10.9, 9.5, 12.3, 70),
  p(1, 0, 7.2, 6.1, 8.3, 41),
  p(0, 2, 8.8, 7.6, 10.0, 55, false),
  p(1, 1, 5.0, 4.2, 5.8, 27),
  p(2, 0, 3.4, 2.7, 4.1, 17),
  p(2, 1, 2.4, 1.8, 2.9, 11),
  p(3, 0, 1.7, 1.2, 2.2, 8),
  p(3, 1, 1.0, 0.6, 1.4, 4),
]
export const byId = (id: string) => POINTS.find(q => q.id === id) as Point
export const BASE = byId('g0b0')
export const CHOSEN = byId('g2b1')
export const BEST = byId('g3b1')

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
export const unitsText = (q: Point) =>
  q.gens + q.bats === 0 ? 'No upgrade'
    : [q.gens ? plural(q.gens, 'generator', 'generators') : '', q.bats ? plural(q.bats, 'battery', 'batteries') : ''].filter(Boolean).join(' + ')

/** Shortfall hours by the outage that started them. Each column adds up to its design's shortfall. */
export const SHARES: { cause: string; base: number; chosen: number; best: number }[] = [
  { cause: 'Grid connection out, too little generation on site', base: 9.6, chosen: 0.9, best: 0.1 },
  { cause: 'Generator fails while the grid is out', base: 2.3, chosen: 0.3, best: 0.1 },
  { cause: 'Transformer or cable', base: 1.7, chosen: 0.7, best: 0.6 },
  { cause: 'One cause takes out several units', base: 0.8, chosen: 0.4, best: 0.2 },
  { cause: 'Planned maintenance', base: 0.4, chosen: 0.1, best: 0 },
]

export type CheckState = 'pass' | 'fail' | 'not_checked'
export interface Check { name: string; value: string; limit: string; state: CheckState; engine: string; why?: string; fix?: string }
export const checks = (s: RunState): Check[] => [
  { name: 'Transformer loading, highest hour', value: '78 %', limit: 'at most 100 %', state: 'pass', engine: 'AC load flow' },
  { name: 'Voltage at every busbar', value: '0.97 to 1.03 pu', limit: '0.95 to 1.05 pu', state: 'pass', engine: 'AC load flow' },
  { name: 'Reactive power at the grid connection', value: 'power factor 0.98', limit: 'at least 0.95', state: 'pass', engine: 'AC load flow' },
  s === 'check_fails'
    ? { name: 'Fault level at the main switchgear', value: '26.1 kA', limit: 'at most 25 kA', state: 'fail', engine: 'Short-circuit calculation',
        why: 'The two new generators add 3.7 kA. The switchgear is rated for 25 kA.', fix: 'Switchgear ratings' }
    : { name: 'Fault level at the main switchgear', value: '22.4 kA', limit: 'at most 25 kA', state: 'pass', engine: 'Short-circuit calculation' },
  { name: 'Lowest frequency after the grid is lost', value: '48.9 Hz', limit: 'at least 47.5 Hz', state: 'pass', engine: 'Frequency simulation' },
  s === 'validated'
    ? { name: 'Voltage unbalance at the grid connection', value: '0.8 %', limit: 'at most 2 %', state: 'pass', engine: 'AC load flow' }
    : { name: 'Voltage unbalance at the grid connection', value: '', limit: 'at most 2 %', state: 'not_checked', engine: 'AC load flow',
        why: 'The load has no figure for its unbalance.', fix: 'Load data' },
]

export const CONTROL: { unit: string; does: string }[] = [
  { unit: 'Battery', does: 'Grid-forming (droop): it holds voltage and frequency when the grid is lost.' },
  { unit: 'UPS', does: 'Grid-following with voltage control: it carries the critical load until the generators run.' },
  { unit: 'Generators', does: 'Start when the grid is lost and share the load in proportion to their size.' },
]

export interface Step { name: string; does: string; engine: string; took?: string; left?: string; count?: string; share?: number }
export const STEPS: Record<Version, Step[]> = {
  first: [
    { name: 'Baseline', does: 'Shortfall of the site as first dimensioned', engine: 'Outage simulation', took: '0 min 48 s' },
    { name: 'Upgrades', does: 'The cheapest set of units that reaches the goal', engine: 'Cost optimisation and outage simulation', count: '5 sets simulated', share: 0.45, left: 'about 3 min' },
    { name: 'Grid checks', does: 'The campus study on exactly that design', engine: 'AC load flow and short-circuit calculation', left: 'about 2 min' },
  ],
  full: [
    { name: 'Baseline', does: 'Shortfall of the site as first dimensioned', engine: 'Outage simulation with AC load flow', took: '52 min' },
    { name: 'Upgrade search', does: 'Which sets of units could be the cheapest', engine: 'Cost optimisation and outage simulation', took: '38 min' },
    { name: 'Full outage simulation', does: 'Every set still in the running, with AC load flow of each outage state', engine: 'Outage simulation with AC load flow', count: '2 of 6 sets · 1,140 of 3,300 outage states', share: 0.35, left: 'about 2 h 50 min' },
    { name: 'Grid checks', does: 'The final design with its control strategy', engine: 'AC load flow, short circuit, frequency', left: 'about 25 min' },
  ],
}

// ── The goal ──
export type Minimise = 'capex' | 'lifetime'
export interface Row { id: string; label: string; unit: string; value: string; on: boolean; source: string; typed?: boolean; hint: string; needsFull?: boolean; missingWhy?: string }
export interface Goal { minimise: Minimise; siteType: SiteType; reliability: Row[]; sustain: Row[]; limits: Row[]; missing: (Row & { kept?: boolean })[] }
export type SiteType = 'dc' | 'island' | 'strong'
/** Proposed values per site type; null: no proposal. Only the 3 h/yr rows exist in the app today. */
export const SITE: Record<SiteType, { label: string; lole: string | null; ens: string | null; freq: string | null; crit: string | null }> = {
  dc: { label: 'Data centre', lole: '3', ens: '1', freq: '0.5', crit: '1.6' },
  island: { label: 'Island microgrid', lole: '3', ens: '1', freq: '2', crit: '1.6' },
  strong: { label: 'Strong grid, no critical load', lole: null, ens: null, freq: null, crit: null },
}
export const NO_PROPOSAL = 'No proposed value for this site type. Type your own.'
export const relRows = (t: SiteType): Row[] => {
  const s = SITE[t]
  const src = (v: string | null, text: string) => (v === null ? '' : text)
  return [
    { id: 'lole', label: 'Allowed shortfall', unit: 'hours per year', value: s.lole ?? '', on: s.lole !== null,
      source: src(s.lole, 'Site type: 3 h/yr, as in Great Britain’s supply standard'), hint: 'Hours in which some of the load is not served, on average per year.' },
    { id: 'ens', label: 'Energy not supplied', unit: '‱ of demand', value: s.ens ?? '', on: false,
      source: src(s.ens, 'Site type: 1 ‱ is about 35 MWh a year here'), hint: 'How much energy is missing, not only for how long.' },
    { id: 'freq', label: 'Outages', unit: 'per year', value: s.freq ?? '', on: false, needsFull: true,
      source: src(s.freq, 'Site type: no public source, please check'), hint: 'How often the supply is interrupted, however short.',
      missingWhy: 'The outage simulation does not count single outages yet.' },
    { id: 'crit', label: 'Outage hours of the critical load', unit: 'hours per year', value: s.crit ?? '', on: false, needsFull: true,
      source: src(s.crit, 'Site type: 99.982 % availability, often quoted for Tier III sites'), hint: 'Only the load marked critical counts, after UPS and batteries.',
      missingWhy: 'The outage simulation does not report the critical load on its own yet.' },
  ]
}
export const initialGoal = (): Goal => ({
  minimise: 'capex', siteType: 'dc', reliability: relRows('dc'),
  sustain: [
    { id: 'co2', label: 'CO₂ limit', unit: 't CO₂/yr', value: '40000', on: false, source: 'Site type: today’s emissions of the baseline, less 3 %', hint: 'The most CO₂ the campus may emit in a year.' },
    { id: 'price', label: 'Carbon price', unit: '€/t CO₂', value: '80', on: false, source: 'Defaults pack, 2026', hint: 'Emissions cost money, but there is no fixed limit.' },
    { id: 'ren', label: 'Renewable share', unit: '% of yearly use', value: '60', on: false, source: 'Site type: no public source, please check', hint: 'Counted over the whole year.' },
    { id: 'cfe', label: 'Carbon-free energy target', unit: '% of use, hour by hour', value: '80', on: false, source: 'Site type: no public source, please check', hint: 'Supply and use must match in the same hour. Harder to reach than a yearly share.' },
  ],
  limits: [
    { id: 'budget', label: 'Budget', unit: '€ m', value: '', on: false, source: '', hint: 'The most the upgrades may cost to buy.' },
    { id: 'grid', label: 'Grid connection', unit: 'MW', value: '60', on: true, source: 'Set in Connection & grid', hint: 'The most the site may draw from the grid.' },
  ],
  missing: [
    { id: 'mttf', label: 'Generator: failures', unit: 'per year', value: '4', on: true, source: 'Defaults library, 2026: standby diesel sets', hint: '' },
    { id: 'mttr', label: 'Generator: repair time', unit: 'hours', value: '48', on: true, source: 'Defaults library, 2026: standby diesel sets', hint: '' },
    { id: 'gridout', label: 'Grid connection: outages', unit: 'per year', value: '0.8', on: true, source: 'Generic public figure, not for this site', hint: '' },
    { id: 'gen', label: 'Generator, 5 MW: price', unit: '€ m each', value: '4.1', on: true, source: 'Technology catalogue, 2026', hint: '' },
    { id: 'bat', label: 'Battery, 5 MW / 10 MWh: price', unit: '€ m each', value: '3.6', on: true, source: 'Technology catalogue, 2026', hint: '' },
  ],
})

/** The goal in one sentence: the same words on the goal screen, at the run and on the result. */
export function goalSentence(g: Goal, v: Version): string {
  const on = (r: Row) => r.on && r.value.trim() !== '' && (v === 'full' || !r.needsFull)
  const rel: Record<string, (x: string) => string> = {
    lole: x => `at most ${x} h of shortfall a year`, ens: x => `at most ${x} ‱ of the energy not supplied`,
    freq: x => `at most ${x} outages a year`, crit: x => `at most ${x} outage hours a year for the critical load`,
    co2: x => `at most ${Number(x).toLocaleString('en')} t of CO₂ a year`, price: x => `a carbon price of € ${x} per t`,
    ren: x => `at least ${x} % renewable over the year`, cfe: x => `at least ${x} % carbon-free, hour by hour`,
    budget: x => `a budget of € ${x} m`, grid: x => `a grid connection of ${x} MW`,
  }
  const parts = [...g.reliability, ...g.sustain, ...g.limits].filter(on).map(r => rel[r.id](r.value))
  const lead = g.minimise === 'capex' ? 'Lowest investment' : 'Lowest lifetime cost'
  if (!parts.length) return `${lead}, with no other goal.`
  return `${lead} with ${parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]}.`
}
