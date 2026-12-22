// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The shapes the two screens read, and the arithmetic that keeps the invented figures consistent.
// No site type is named here: the screens ask a Site for facts. The sites are in sites.ts.
import type { OneLineCampus, OneLineState } from './oneline'

export type Version = 'first' | 'full'
export type RunState =
  | 'reached' | 'validated' | 'undecided' | 'check_fails' | 'not_reached' | 'quick' | 'running' | 'stopped' | 'failed' | 'stale' | 'empty'
export const STATES: { id: RunState; label: string; only?: Version }[] = [
  { id: 'reached', label: 'Finished' },
  { id: 'validated', label: 'Validated', only: 'full' },
  { id: 'undecided', label: 'Range crosses the goal', only: 'full' },
  { id: 'check_fails', label: 'A grid check fails' },
  { id: 'not_reached', label: 'Goal not reached' },
  { id: 'quick', label: 'Quick estimate', only: 'full' },
  { id: 'running', label: 'Running' },
  { id: 'stopped', label: 'Cancelled' },
  { id: 'failed', label: 'Run failed' },
  { id: 'stale', label: 'Out of date' },
  { id: 'empty', label: 'Not run yet' },
]

// ── Facts of a site ──
/** What the goal counts, in the words every screen uses. */
export interface Counted {
  label: string      // Expected shortfall
  noun: string       // the shortfall
  unit: string       // h/yr
  long: string       // h a year
  digits: number
  causes: string     // Which outages cause the shortfall
}
/** One offered unit. `price` per purchase period, in € m each. */
export interface Unit { id: string; one: string; many: string; size: string; price: number[]; factor: number }
export interface Period { year: number; weight: number; note: string; grow: number }
/** The figure the goal counts, in one period, with its 95 % range. */
export interface Fig { v: number; lo: number; hi: number }
export type Buy = Record<string, number>
/** One simulated set of units: what is bought in each period and what is left in each period. */
export interface Point { id: string; buy: Buy[]; figs: Fig[]; worst: number; capex: number; yearly: number; front: boolean }

export type Meaning = 'dimensioned' | 'today' | 'bare'
export const MEANINGS: Record<Meaning, { label: string; text: string }> = {
  dimensioned: { label: 'As first dimensioned', text: 'What the site has, plus what it needs to serve everything when nothing fails.' },
  today: { label: 'Exactly as it is today', text: 'Only what the site has, even where that is too little without any outage.' },
  bare: { label: 'Bare site', text: 'What the site must serve and its grid connection, with none of its own units.' },
}
/** A meaning is calculated (`times` the first dimensioning here) or names why not. */
export type Baseline = { times: number } | { why: string }

/** A row of "Before and after". `cell` gets the counted figure of that period. */
export interface TableRow {
  id: string; label: string; sub?: boolean; engine: string; cell: (v: number, judged: boolean) => string
  /** Not judged in the first slice, with the reason. Never a 0. */
  firstWhy?: string
  firstLabel?: string
  /** Only shown once the later packages are in. */
  full?: boolean
}
export interface Cause { label: string; base: number; after: number; state?: string }

export type CheckState = 'pass' | 'fail' | 'not_checked'
export interface Check { name: string; value: string; limit: string; state: CheckState; engine: string; why?: string; fix?: string }

export interface GoalRow {
  id: string; label: string; unit: string; value: string; on: boolean; source: string; hint: string
  word?: 'at least' | 'at most' | ''; typed?: boolean; kept?: boolean
  /** The goal sentence's words for it. */
  say?: (v: string) => string
  /** Not available in the first slice, with the reason. */
  missingWhy?: string
}
export interface GoalGroup { title: string; intro?: string; contract?: string; rows: GoalRow[] }

export interface Site {
  id: string; label: string; siteType: string
  counted: Counted
  grid: 'connected' | 'export' | 'absent'; gridText: string
  periods: Period[]
  units: Unit[]; plans: Buy[][]
  /** The counted figure without upgrades, and what no offered unit can take away. */
  base: number; floor: number
  /** The run's goal, and the one of the "not reached" state. */
  goal: number; tight: number
  leftOver: string
  dimensioning: { text: string; capex: number }
  baselines: Record<Meaning, Baseline>
  /** Tables by subject: the counted subject first. */
  tables: { title: string; rows: TableRow[] }[]
  co2: number
  has: string
  causes: Cause[]
  /** Hours in the upper end of the range only. */
  open: { label: string; text: string }[]
  checks: (s: RunState) => Check[]
  notApplicable?: { names: string; why: string }
  control: { unit: string; does: string }[]
  goalGroups: () => GoalGroup[]
  /** Reliability goals that have no meaning here. */
  noMeaning?: string
  co2Row: string
  missing: () => GoalRow[]
  staleText: string
  campus: OneLineCampus
  outages: { id: string; label: string; before: OneLineState; after?: OneLineState; note?: string }[]
  switchNote?: string
}

// ── Arithmetic on a site ──
const r1 = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d
export const plain = (v: number) => v.toLocaleString('en')
export const show = (s: Site, v: number) => v.toLocaleString('en', { minimumFractionDigits: s.counted.digits, maximumFractionDigits: s.counted.digits })
const range = (s: Site, v: number): Fig => ({ v: r1(v, s.counted.digits), lo: r1(v * 0.8, s.counted.digits), hi: r1(v * 1.2, s.counted.digits) })

const simulated = (s: Site, buy: Buy[]): Point => {
  const have: Buy = {}
  let capex = 0
  const figs = s.periods.map((p, i) => {
    for (const u of s.units) { const n = buy[i]?.[u.id] ?? 0; have[u.id] = (have[u.id] ?? 0) + n; capex += n * u.price[Math.min(i, u.price.length - 1)] }
    const left = s.units.reduce((x, u) => x * u.factor ** have[u.id], 1)
    return range(s, s.floor + (s.base * p.grow - s.floor) * left)
  })
  const worst = figs.reduce((w, f, i) => (f.v > figs[w].v ? i : w), 0)
  return { id: JSON.stringify(buy), buy, figs, worst, capex: r1(capex, 1), yearly: r1(capex * 0.102, 1), front: true }
}
const cache = new Map<string, Point[]>()
/** Every simulated set, cheapest first. */
export function points(s: Site): Point[] {
  const known = cache.get(s.id)
  if (known) return known
  const all = s.plans.map(b => simulated(s, b)).sort((a, b) => a.capex - b.capex)
  for (const p of all) p.front = !all.some(q => q !== p && q.capex <= p.capex && atWorst(q).v < atWorst(p).v)
  cache.set(s.id, all)
  return all
}
export const atWorst = (p: Point) => p.figs[p.worst]
export const noUpgrade = (s: Site) => points(s)[0]
/** The cheapest set whose whole range is within the goal in every period. */
export const chosenFor = (s: Site) => points(s).find(p => p.figs.every(f => f.hi <= s.goal)) as Point
/** The set that comes nearest. */
export const closest = (s: Site) => points(s).reduce((a, b) => (atWorst(b).v < atWorst(a).v ? b : a))
/** The goal the shown state was run with. */
export const goalFor = (s: Site, state: RunState) => state === 'not_reached' ? s.tight
  : state === 'undecided' ? r1((atWorst(chosenFor(s)).v + atWorst(chosenFor(s)).hi) / 2, s.counted.digits) : s.goal
export const baseFigs = (s: Site, m: Meaning): Fig[] | null => {
  const b = s.baselines[m]
  return 'why' in b ? null : noUpgrade(s).figs.map(f => range(s, f.v * b.times))
}

/** Whole range within the goal, whole range above it, or neither. The first slice has no load flow of the
 *  outage states, so there nothing is reached yet. */
export type Outcome = 'reached' | 'not_reached' | 'not_decided'
export const OUTCOME: Record<Outcome, string> = { reached: 'reached', not_reached: 'not reached', not_decided: 'not decided yet' }
export const outcome = (f: Fig, goal: number, v: Version): Outcome => f.lo > goal ? 'not_reached' : f.hi <= goal && v === 'full' ? 'reached' : 'not_decided'

const count = (n: number, u: Unit) => `${n} ${n === 1 ? u.one : u.many}`
export const total = (p: Point, id: string) => p.buy.reduce((n, b) => n + (b[id] ?? 0), 0)
export const unitsText = (s: Site, p: Point) => s.units.filter(u => total(p, u.id)).map(u => count(total(p, u.id), u)).join(' + ') || 'No upgrade'
export interface Bought { unit: Unit; n: number; stage: number; cost: number; without?: Point }
/** One line per unit and purchase period, with the simulated set that has one fewer. */
export const bought = (s: Site, p: Point): Bought[] => p.buy.flatMap((b, i) => s.units.filter(u => b[u.id]).map(u => {
  const less = p.buy.map((x, j) => (j === i ? { ...x, [u.id]: x[u.id] - 1 } : x))
  const same = (q: Point) => q.buy.every((x, j) => s.units.every(w => (x[w.id] ?? 0) === (less[j][w.id] ?? 0)))
  return { unit: u, n: b[u.id], stage: i, cost: r1(b[u.id] * u.price[Math.min(i, u.price.length - 1)], 1), without: points(s).find(same) }
}))
export const unitCount = (b: Bought) => count(b.n, b.unit)

/** Shares of `v` that add up to it exactly at the shown digits. */
export function split(s: Site, v: number, weights: number[]): number[] {
  const f = 10 ** s.counted.digits, all = weights.reduce((a, b) => a + b, 0), goal = Math.round(v * f)
  const raw = weights.map(w => (goal * w) / all), out = raw.map(Math.floor)
  const order = raw.map((x, i) => [x - out[i], i]).sort((a, b) => b[0] - a[0])
  for (let k = 0, miss = goal - out.reduce((a, b) => a + b, 0); k < miss; k++) out[order[k][1]] += 1
  return out.map(x => x / f)
}

// ── A run ──
export interface Step { name: string; does: string; engine: string; took?: string; left?: string; count?: string; share?: number }
export const STEPS: Record<Version, Step[]> = {
  first: [
    { name: 'Baseline', does: 'What is missing without upgrades', engine: 'Outage simulation', took: '0 min 48 s' },
    { name: 'Upgrades', does: 'The cheapest set of units that reaches the goal', engine: 'Cost optimisation and outage simulation', count: '5 sets simulated', share: 0.45, left: 'about 3 min' },
    { name: 'Grid checks', does: 'The campus study on exactly that design', engine: 'AC load flow and short-circuit calculation', left: 'about 2 min' },
  ],
  full: [
    { name: 'Baseline', does: 'What is missing without upgrades', engine: 'Outage simulation with AC load flow', took: '52 min' },
    { name: 'Upgrade search', does: 'Which sets of units could be the cheapest', engine: 'Cost optimisation and outage simulation', took: '38 min' },
    { name: 'Full outage simulation', does: 'Every set still in the running, with AC load flow of each outage state', engine: 'Outage simulation with AC load flow', count: '2 of 6 sets · 1,140 of 3,300 outage states', share: 0.35, left: 'about 2 h 50 min' },
    { name: 'Grid checks', does: 'The final design with its control strategy', engine: 'AC load flow, short circuit, frequency', left: 'about 25 min' },
  ],
}

// ── The goal ──
export interface Goal { minimise: 'capex' | 'lifetime'; reliability: GoalGroup[]; fromStore: boolean; sustain: GoalRow[]; limits: GoalRow[]; missing: GoalRow[] }
export const NO_PROPOSAL = 'No proposal for this site type. Type your own value.'
export const initialGoal = (s: Site): Goal => ({
  minimise: 'capex', reliability: s.goalGroups(), fromStore: true,
  sustain: [
    { id: 'co2', label: 'CO₂ limit', unit: 't CO₂/yr', value: '', on: false, source: '', hint: `The most CO₂ the campus may emit in a year. Without upgrades it emits ${s.co2Row}.`, say: x => `at most ${Number(x).toLocaleString('en')} t of CO₂ a year` },
    { id: 'price', label: 'Carbon price', unit: '€/t CO₂', value: '', on: false, source: '', word: '', hint: 'Emissions cost money, but there is no fixed limit.', say: x => `a carbon price of € ${x} per t` },
    { id: 'ren', label: 'Renewable share', unit: '% of yearly use', value: '', on: false, source: '', word: 'at least', hint: 'Counted over the whole year.', say: x => `at least ${x} % renewable over the year` },
    { id: 'cfe', label: 'Carbon-free energy target', unit: '% of use, hour by hour', value: '', on: false, source: '', word: 'at least', hint: 'Supply and use must match in the same hour. Harder to reach than a yearly share.', say: x => `at least ${x} % carbon-free, hour by hour` },
  ],
  limits: [{ id: 'budget', label: 'Budget', unit: '€ m', value: '', on: false, source: '', hint: 'The most the upgrades may cost to buy, all purchase years together.', say: x => `a budget of € ${x} m` }],
  missing: s.missing(),
})
export const goalRows = (g: Goal) => [...g.reliability.flatMap(x => x.rows), ...g.sustain, ...g.limits]

/** The goal in one sentence: the same words on the goal screen, at the run and on the result. */
export function goalSentence(s: Site, g: Goal, v: Version, counted?: number): string {
  const first = g.reliability[0].rows[0].id
  const parts = goalRows(g).filter(r => r.on && r.value.trim() !== '' && (v === 'full' || !r.missingWhy))
    .map(r => (r.say as (x: string) => string)(r.id === first && counted !== undefined ? String(counted) : r.value))
  parts.push(s.gridText)
  const lead = g.minimise === 'capex' ? 'Lowest investment' : 'Lowest lifetime cost'
  const years = s.periods.map(p => p.year)
  const each = years.length > 1 ? ` This holds in each of ${years.slice(0, -1).join(', ')} and ${years[years.length - 1]}.` : ''
  return `${lead} with ${parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]}.${each}`
}
