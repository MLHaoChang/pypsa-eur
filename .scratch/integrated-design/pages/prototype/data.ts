// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The shapes the screens read, and the arithmetic that keeps the figures consistent.
// No site type is named here: the screens ask a Site for facts. The sites are in sites.ts.
import type { OneLineCampus, OneLineState } from './oneline'

export type Version = 'first' | 'full'
export type RunState =
  | 'reached' | 'goal_reached' | 'validated' | 'undecided' | 'not_needed' | 'rule_only' | 'check_fails' | 'not_reached' | 'quick'
  | 'running' | 'running_old' | 'stopped' | 'failed' | 'stale' | 'empty' | 'no_goal'
/** The second mark, in one place. When it may be shown: owner decision VALIDATED-1. */
export const MARK = { yes: 'Validated', no: 'Not validated', word: 'validated' }
/** No run counts these and none has a known size. The same for every project, in the words of the stored result; a run cannot add to it. */
export const NOT_COVERED_TITLE = 'Not covered by this result:'
export const notModelled = (o: { cause: boolean; mustStay?: boolean; season: boolean }) => [
  'Voltage dips during a fault in the grid or on the site',
  'Wrong protection settings that cut off more than the faulty part',
  'Operating errors',
  'Events that the failure data do not include, such as a flood or a storm',
  o.cause ? 'Common causes other than the ones counted in this run' : 'One cause that takes out several units at the same time: units are taken to fail independently',
  // Only where the study has such a bus, or maintenance windows on hours that stand for the whole year.
  ...(o.mustStay ? ['What a must-stay-on bus sends back to the hub is not limited by the size of its feeders', 'In the simulation, power can flow both ways through a feeder of a must-stay-on bus, even if the feeder runs one way only'] : []),
  ...(o.season ? ['The modelled hours have no season, so a maintenance window has none either'] : []),
]
export const STATES: { id: RunState; label: string; only?: Version; rule?: boolean; example?: boolean; complete?: boolean }[] = [
  { id: 'reached', label: 'Finished' },
  { id: 'goal_reached', label: 'Goal reached (example)', complete: true },
  { id: 'validated', label: `${MARK.yes} (example)`, only: 'full', example: true },
  { id: 'undecided', label: 'Not decided' },
  { id: 'not_needed', label: 'No upgrade needed', complete: true },
  { id: 'rule_only', label: 'Only sets that break a rule', rule: true, complete: true },
  { id: 'check_fails', label: 'A grid check fails' },
  { id: 'not_reached', label: 'Goal not reached' },
  { id: 'quick', label: 'Quick estimate', only: 'full' },
  { id: 'running', label: 'Running, first run' },
  { id: 'running_old', label: 'Running, earlier result' },
  { id: 'stopped', label: 'Cancelled' },
  { id: 'failed', label: 'Run failed' },
  { id: 'stale', label: 'Out of date' },
  { id: 'empty', label: 'Not run yet' },
  { id: 'no_goal', label: 'No goal set' },
]

// ── Facts of a site ──
/** What a goal counts, in the words every screen uses. */
export interface Counted {
  label: string      // Expected shortfall
  noun: string       // the shortfall
  unit: string       // h/yr
  long: string       // h a year
  digits: number
  better: 'lower' | 'higher'
}
/** One reliability goal. A site can hold several, and they can end differently. */
export interface Target {
  id: string; name: string; counted: Counted; limit: number
  /** The limit of the "not reached" state. */
  tight: number
  /** What a share is a share of, per period, and in which unit. */
  of?: { unit: string; amount: number[]; text: string }
  /** Its short hours are part of this other goal's hours, so it asks for more only with a stricter limit. */
  within?: string
}
/** One offered unit. `price` per purchase period, in € m each; none = no price yet. `single`: "a second transformer". */
export interface Unit { id: string; one: string; many: string; size: string; price?: number[]; factor?: number; single?: boolean }
export interface Period { year: number; weight: number; note: string; grow: number }
/** A figure in one period with its 95 % range. `none`: no loss was seen, and there is no range yet. */
export interface Fig { v: number; lo: number; hi: number; none?: boolean }
export type Buy = Record<string, number>
/** One simulated set of units: what is bought and what is left, per period. */
export interface Point { id: string; buy: Buy[]; figs: Record<string, Fig[]>; capex: number; unpriced: Unit[]; yearly: number; breaks: boolean }

export type Meaning = 'dimensioned' | 'today' | 'bare'
export const MEANINGS: Record<Meaning, { label: string; text: string }> = {
  dimensioned: { label: 'As first dimensioned', text: 'What the site has, plus what it needs to serve everything when nothing fails.' },
  today: { label: 'Exactly as it is today', text: 'Only what the site has, even where that is too little without any outage.' },
  bare: { label: 'Bare site', text: 'What the site must serve and its grid connection, with none of its own units.' },
}
/** `times`: shortfall against the first dimensioning; or why there is no figure. */
export type Baseline = { times: number } | { why: string }

/** A row of "Before and after": the figure of a target, or one worked out from the first target's loss. */
export interface TableRow {
  id: string; label: string; sub?: boolean; engine: string; target?: string
  cell?: (loss: number, judged: boolean, period: number) => string
  /** Not judged in the first slice, with the reason. Never a 0. */
  firstWhy?: string
  firstLabel?: string
}
/** Shares of the loss, or `fixed`: an amount that no other unit changes, while the set does not replace it. */
export interface Cause { label: string; common?: boolean; base: number; after: number; fixed?: (have: Buy) => number | null }

export type CheckState = 'pass' | 'fail' | 'not_checked'
export interface Check { name: string; value: string; guided?: [string, string]; limit: string; state: CheckState; engine: string; why?: string; fix?: string }

/** The kinds of assumed inputs, in the order the page names them. */
export const KINDS = ['Failure rates and repair times', 'Prices', 'Lengths and ratings', 'Load', 'Weather', 'Limits', 'Goal'] as const
export type Kind = typeof KINDS[number]
/** An effect that is not simulated but whose size is known: h/yr, or points of the share delivered. A size for one is no size for the other. */
export interface Sized { label: string; /** A switchgear fault: named beside the answer. `per`: what one more unit adds. */ switchgear?: boolean; per?: Buy; hours?: number; share?: number; source: string }

export interface GoalRow {
  kind?: Kind
  /** Its name in a list, where the label is half a sentence. */
  short?: string
  id: string; label: string; unit: string; value: string; on: boolean; source: string; hint: string
  word?: 'at least' | 'at most' | ''; typed?: boolean; kept?: boolean
  /** The goal sentence's words for it. */
  say?: (v: string) => string
  /** Not available yet, with the reason. */
  missingWhy?: string
  /** Another goal of the same page whose hours contain this one's. */
  within?: string
  /** The value is edited elsewhere: shown here, with a link. */
  home?: string
}
export interface GoalGroup {
  title: string; intro?: string; rows: GoalRow[]
  /** What a share is a share of, and where that is set (none: the run works it out). */
  reference?: { text: string; set?: string }
  makeUp?: GoalRow
}

export interface Site {
  id: string; label: string; siteType: string
  /** Where the figures of this example come from. */
  figures: string
  targets: Target[]
  grid: 'connected' | 'export' | 'absent'; gridText: string
  periods: Period[]
  units: Unit[]
  /** Calculated figures per set ... */
  sets?: { buy: Buy[]; figs: Record<string, Fig[]> }[]
  /** ... or invented ones: loss without upgrades, what no unit can take away, and each target's loss. */
  model?: { plans: Buy[][]; base: number; floor: number; fixed?: (have: Buy) => number; also?: Record<string, (loss: number, have: Buy) => number> }
  /** What the load flow of the outage states adds in the full version. */
  net: number
  /** A project rule that some sets break. */
  rule?: { words: string; where: string; keeps: (have: Buy) => boolean }
  /** Units on offer in a state that needs fewer of them. */
  offer?: Partial<Record<RunState, (have: Buy) => boolean>>
  /** The hours the model covers. `gap`: why they may not stand for the year; without it they do. */
  time: { source: string; gap?: string }
  /** Units that never fail in the run, because nobody has failure data for them. While there is one, no goal counts as
   *  reached (as in P0's records). */
  noFailure?: { units: string; one?: boolean }
  sized: Sized[]
  /** Assumed inputs that no field of the goal page holds. */
  assumes?: { kind: Kind; label: string; value: string; source: string }[]
  /** What must be different for “Validated”. Shown once, marked as an example. */
  example?: Partial<Site>; exampleNote?: string
  /** What the states need that no template can reach as shipped, because units have no failure data. */
  complete?: Partial<Site>; completeNote?: string
  /** The study has a bus that must stay on. */
  mustStay?: boolean; maintenance?: boolean
  /** Hours with the grid out that nobody can judge without island data. */
  unjudged?: number
  /** An assumption the answer rests on. */
  restsOn?: { text: string; unless: string }
  leftOver: string
  dimensioning: { text: string; capex: number }
  baselines: Record<Meaning, Baseline>
  tables: { title: string; rows: TableRow[] }[]
  co2: number
  has: string
  causes: Cause[]; causesTitle: string
  /** In the end of the range only, never in the figure. */
  open: { label: string; text: string; hours?: number; amount?: number }[]
  checks: (s: RunState, period: number) => Check[]
  notApplicable?: { names: string; why: string }
  control: { unit: string; does: string }[]
  goalGroups: () => GoalGroup[]
  /** Reliability goals that have no meaning here. */
  noMeaning?: string
  missing: () => GoalRow[]
  staleText: string
  campus: OneLineCampus
  outages: { id: string; label: string; before: OneLineState; after?: OneLineState; note?: string }[]
  switchNote?: string
}

// ── Words for figures ──
const r = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d
export const plain = (v: number) => v.toLocaleString('en')
const fixed = (v: number, d: number) => v.toLocaleString('en', { minimumFractionDigits: d, maximumFractionDigits: d })
/** Never a 0 for something that is only small, never more digits than the source has. */
export const show = (c: Counted, v: number) => (c.better === 'lower' && v > 0 && v < 10 ** -c.digits ? `< ${10 ** -c.digits}` : fixed(v, c.digits))
export const figText = (c: Counted, f: Fig) => (f.none ? 'no loss seen' : show(c, f.v))
export const rangeText = (c: Counted, f: Fig) => {
  const small = 10 ** -c.digits
  if (f.none) return 'no range yet'
  if (c.better === 'lower' && f.lo < small) return f.hi < small ? `below ${small}` : `up to ${show(c, f.hi)}`
  return `${show(c, f.lo)} to ${show(c, f.hi)}`
}
export const limitWord = (c: Counted) => (c.better === 'lower' ? 'at most' : 'at least')
/** What is missing: hours, or 100 % less the share. */
export const loss = (c: Counted, v: number) => (c.better === 'lower' ? v : 100 - v)
const beats = (c: Counted, a: number, b: number) => (c.better === 'lower' ? a < b : a > b)

// ── Simulated sets ──
const total = (buy: Buy[]) => buy.reduce<Buy>((all, b) => { for (const k in b) all[k] = (all[k] ?? 0) + b[k]; return all }, {})
export const have = (p: Point) => total(p.buy)
export const boughtBy = (p: Point, period: number) => total(p.buy.slice(0, period + 1))
const spread = (c: Counted, x: number, sure = 0): Fig => {
  const m = x - sure, [a, b] = [sure + m * 0.8, sure + m * 1.2]
  return c.better === 'lower' ? { v: x, lo: a, hi: b } : { v: 100 - x, lo: 100 - b, hi: 100 - a }
}
const add = (c: Counted, f: Fig, x: number): Fig => (c.better === 'lower' ? { ...f, v: f.v + x, lo: f.lo + x, hi: f.hi + x } : f.none ? f : { ...f, v: f.v - x, lo: f.lo - x, hi: f.hi - x })

/** The effects of known size that belong to this goal's figure, and the ones that have a size in hours only. */
export const amount = (t: Target, x: Sized, h: Buy = {}) => (t.counted.better === 'higher' ? x.share : x.hours === undefined ? undefined : r(Object.entries(x.per ?? {}).reduce((a, [id, n]) => a + n * (h[id] ?? 0), x.hours), 3))
export const sizedFor = (s: Site, t: Target) => s.sized.filter(x => amount(t, x) !== undefined)
export const hoursOnly = (s: Site, t: Target) => s.sized.filter(x => amount(t, x) === undefined)
/** Outage states that were not judged or not checked: hours, or an amount not delivered as points of the share. */
export const leftOpen = (s: Site, t: Target, i: number) => s.open.reduce((a, o) => a + (t.counted.better === 'lower' ? o.hours ?? 0 : t.of && o.amount ? (o.amount / t.of.amount[i]) * 100 : 0), 0)
/** Both move only the end of the range that is worse for the goal. */
const worsen = (s: Site, t: Target, f: Fig, i: number, judged: boolean, h: Buy): Fig => {
  const x = sizedFor(s, t).reduce((a, e) => a + (amount(t, e, h) as number), 0) + (judged ? leftOpen(s, t, i) : 0)
  return f.none ? f : t.counted.better === 'lower' ? { ...f, hi: f.hi + x } : { ...f, lo: f.lo - x }
}
/** As many digits as it takes to see on which side of the limit a figure lies. */
export const tell = (v: number, limit: number, digits: number): string => (digits < 6 && v !== limit && r(v, digits) === limit ? tell(v, limit, digits + 1) : fixed(v, digits))

function simulated(s: Site): { buy: Buy[]; figs: Record<string, Fig[]> }[] {
  if (s.sets) return s.sets
  const m = s.model as NonNullable<Site['model']>
  return m.plans.map(buy => {
    const figs: Record<string, Fig[]> = Object.fromEntries(s.targets.map(t => [t.id, []]))
    s.periods.forEach((p, i) => {
      const h = total(buy.slice(0, i + 1)), sure = m.fixed?.(h) ?? 0
      const left = s.units.reduce((x, u) => x * (u.factor ?? 1) ** (h[u.id] ?? 0), 1)
      const x = m.floor + (m.base * p.grow - m.floor) * left + sure
      for (const t of s.targets) figs[t.id].push(m.also?.[t.id] ? spread(t.counted, m.also[t.id](x, h), 0) : spread(t.counted, x, sure))
    })
    return { buy, figs }
  })
}

// ── Whether a goal is reached ──
export type Outcome = 'reached' | 'not_reached' | 'not_decided'
export const OUTCOME: Record<Outcome, string> = { reached: 'reached', not_reached: 'not reached', not_decided: 'not decided' }
/** Reached when the whole range is within the goal, equal included; not reached when the whole range is outside. */
export const outcome = (t: Target, f: Fig, limit: number): Outcome => {
  const low = t.counted.better === 'lower', best = low ? f.lo : f.hi, last = low ? f.hi : f.lo
  if (f.none) return 'not_decided'
  if (low ? best > limit : best < limit) return 'not_reached'
  return (low ? last <= limit : last >= limit) ? 'reached' : 'not_decided'
}
const join = (all: Outcome[]): Outcome => (all.includes('not_reached') ? 'not_reached' : all.includes('not_decided') ? 'not_decided' : 'reached')

/** The period in which a set is furthest from this goal. Sets can differ in it. */
export const worstPeriod = (t: Target, p: Point) => p.figs[t.id].reduce((w, f, i, all) => (beats(t.counted, all[w].v, f.v) ? i : w), 0)
/** The sets no other one beats: none costs no more, needs no more unpriced units and is at least as reliable, and better in one of the two. */
export const frontOf = (points: Point[], t: Target): Set<string> => {
  const v = (p: Point) => p.figs[t.id][worstPeriod(t, p)].v, c = t.counted
  return new Set(points.filter(p => !points.some(q => q !== p && q.capex <= p.capex && q.unpriced.length <= p.unpriced.length && !beats(c, v(p), v(q)) && (beats(c, v(q), v(p)) || q.capex < p.capex))).map(p => p.id))
}

/** Everything the result page needs of one run. */
export interface Run {
  site: Site; version: Version; state: RunState; staged: boolean; judged: boolean
  points: Point[]; base: Point; shown: Point; name: 'proposed' | 'closest'
  limits: Record<string, number>
  result: Outcome
  /** The ranges alone would reach the goal: only missing failure data stands against it. */
  free: boolean
  /** The goal and the period furthest from their limit, on the shown design. */
  target: Target; period: number
  /** The cheapest set that reaches the goal but breaks the project's rule, when it is cheaper or the only one. */
  ruleBreaker?: Point
  /** Cheaper sets within the rules whose range still crosses the goal. */
  open: Point[]
  outcomeOf: (p: Point, t?: Target, period?: number) => Outcome
}
const OLD: Partial<Record<RunState, RunState>> = { running_old: 'reached', stopped: 'reached', failed: 'reached', running: 'reached', stale: 'reached' }
export function runOf(s: Site, version: Version, wanted: RunState): Run {
  const state = OLD[wanted] ?? wanted, net = version === 'full' && state !== 'quick' ? s.net : 0
  const offered = simulated(s).filter(x => s.offer?.[state]?.(total(x.buy)) ?? true)
  const points: Point[] = offered.map(({ buy, figs }) => {
    const h = total(buy)
    const capex = r(buy.reduce((sum, b, i) => sum + s.units.reduce((a, u) => a + (b[u.id] ?? 0) * (u.price?.[Math.min(i, u.price.length - 1)] ?? 0), 0), 0), 1)
    return {
      id: JSON.stringify(buy), buy, capex, yearly: r(capex * 0.102, 1),
      unpriced: s.units.filter(u => !u.price && h[u.id]), breaks: !!s.rule && Object.values(h).some(n => n > 0) && !s.rule.keeps(h),
      figs: Object.fromEntries(s.targets.map(t => [t.id, figs[t.id].map((f, i) => { const g = add(t.counted, f, net); return state === 'quick' ? g : worsen(s, t, g, i, version === 'full', total(buy.slice(0, i + 1))) })])),
    }
  }).sort((a, b) => a.capex - b.capex || a.unpriced.length - b.unpriced.length)
  const base = points[0], first = s.targets[0]
  const far = worstPeriod
  const limits = Object.fromEntries(s.targets.map(t => {
    const f = base.figs[t.id][far(t, base)]
    return [t.id, state === 'not_reached' ? t.tight : state === 'not_needed' ? (t.counted.better === 'lower' ? Math.ceil(f.hi) : Math.floor(f.lo)) : t.limit]
  }))
  /** `free`: without the rule on missing failure data, to find the set the page shows. */
  const at = (t: Target, p: Point, i: number, free = false): Outcome => {
    const f = p.figs[t.id][i], o = outcome(t, f, limits[t.id])
    return !free && o === 'reached' && s.noFailure ? 'not_decided' : o
  }
  const all = (p: Point, free = false) => join(s.targets.flatMap(t => s.periods.map((_, i) => at(t, p, i, free))))
  const fine = points.filter(p => all(p, true) === 'reached'), kept = fine.find(p => !p.breaks)
  const allowed = points.filter(p => !p.breaks)
  const score = (p: Point) => s.targets.reduce((x, t) => x + loss(t.counted, p.figs[t.id][far(t, p)].v) / Math.max(loss(t.counted, limits[t.id]), 0.1), 0)
  const shown = kept ?? (allowed.length ? allowed : points).reduce((a, b) => (score(b) < score(a) - 1e-9 ? b : a))
  if (state === 'undecided' && (!s.noFailure || s.unjudged)) {
    const i = far(first, shown), f = shown.figs[first.id][i]
    if (s.unjudged) for (const p of points) for (const t of s.targets) p.figs[t.id] = p.figs[t.id].map(q => (t.counted.better === 'lower' ? { ...q, hi: q.hi + (s.unjudged as number) } : { ...q, lo: q.lo - (s.unjudged as number) }))
    else limits[first.id] = r(f.v, 1)
  }
  const result = all(shown), target = s.targets.find(t => join(s.periods.map((_, i) => at(t, shown, i))) === result) ?? first
  const breaker = fine.find(p => p.breaks)
  return {
    site: s, version, state: wanted, staged: s.periods.length > 1, judged: version === 'full' && state !== 'quick', points, base, shown, limits, result, free: all(shown, true) === 'reached', target, period: far(target, shown),
    name: result === 'not_reached' ? 'closest' : 'proposed',
    ruleBreaker: breaker && (!kept || breaker.capex < kept.capex) ? breaker : undefined,
    open: state === 'undecided' ? [] : points.filter(p => !p.breaks && p.capex < shown.capex && all(p, true) === 'not_decided'),
    outcomeOf: (p, t, i) => join((t ? [t] : s.targets).flatMap(x => (i === undefined ? s.periods.map((_, k) => k) : [i]).map(k => at(x, p, k)))),
  }
}
export const baseFigs = (run: Run, m: Meaning, t: Target): Fig[] | null => {
  const b = run.site.baselines[m]
  if ('why' in b) return null
  if (b.times === 1) return run.base.figs[t.id]
  return run.base.figs[t.id].map(f => spread(t.counted, loss(t.counted, f.v) * b.times))
}

const count = (n: number, u: Unit) => (u.single ? u.one : `${n} ${n === 1 ? u.one : u.many}`)
const setText = (s: Site, h: Buy) => s.units.filter(u => h[u.id]).map(u => count(h[u.id], u)).join(' + ')
/** "2 batteries in 2027 + 1 battery in 2035"; `short` leaves the years out. */
export const unitsText = (s: Site, p: Point, short = false) => (short || s.periods.length === 1 ? setText(s, have(p))
  : p.buy.map((b, i) => [setText(s, b), s.periods[i].year] as const).filter(([x]) => x).map(([x, y]) => `${x} in ${y}`).join(' + ')) || 'No upgrade'
export interface Bought { unit: Unit; n: number; stage: number; cost: number | null; without?: Point }
/** One line per unit and purchase period, with the simulated set that has one fewer. */
export const bought = (run: Run, p: Point): Bought[] => p.buy.flatMap((b, i) => run.site.units.filter(u => b[u.id]).map(u => {
  const less = p.buy.map((x, j) => (j === i ? { ...x, [u.id]: x[u.id] - 1 } : x))
  const same = (q: Point) => q.buy.every((x, j) => run.site.units.every(w => (x[w.id] ?? 0) === (less[j][w.id] ?? 0)))
  return { unit: u, n: b[u.id], stage: i, cost: u.price ? r(b[u.id] * u.price[Math.min(i, u.price.length - 1)], 1) : null, without: run.points.find(same) }
}))
export const unitCount = (b: Bought) => count(b.n, b.unit)

/** The weight of each cause in a loss of `v`; a fixed amount first, the others share the rest. */
export const causeWeights = (causes: Cause[], h: Buy, v: number, key: 'base' | 'after'): number[] => {
  const sure = causes.map(c => c.fixed?.(h) ?? null), left = Math.max(v - sure.reduce<number>((a, x) => a + (x ?? 0), 0), 0)
  const rest = causes.reduce((a, c, i) => a + (sure[i] === null ? c[key] : 0), 0)
  return causes.map((c, i) => sure[i] ?? (left * c[key]) / rest)
}

/** Shares of `v` that add up to it exactly at the shown digits. */
export function split(digits: number, v: number, weights: number[]): number[] {
  const f = 10 ** digits, all = weights.reduce((a, b) => a + b, 0), goal = Math.round(v * f)
  const raw = weights.map(w => (goal * w) / all), out = raw.map(Math.floor)
  const order = raw.map((x, i) => [x - out[i], i]).sort((a, b) => b[0] - a[0])
  for (let k = 0, miss = goal - out.reduce((a, b) => a + b, 0); k < miss; k++) out[order[k][1]] += 1
  return out.map(x => x / f)
}

// ── A run in progress ──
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
/** The first slice serves one period only. */
export const covered = (s: Site, v: Version) => v === 'full' || s.periods.length === 1
export const NOT_COVERED = 'The integrated design does not cover projects with investment periods yet.'

// ── The goal ──
export interface Goal { minimise: 'capex' | 'lifetime'; reliability: GoalGroup[]; sustain: GoalRow[]; limits: GoalRow[]; missing: GoalRow[] }
/** A part of the site with the same or a looser limit asks for nothing more than the whole site's goal. */
export const contained = (whole: number, part: number) => part >= whole
export const NO_PROPOSAL = 'No proposal: no source for this site type. Type your own value.'
export const initialGoal = (s: Site): Goal => ({
  minimise: 'capex', reliability: s.goalGroups(),
  sustain: [
    { id: 'co2', label: 'CO₂ limit', unit: 't CO₂/yr', value: '', on: false, source: '', hint: `The most CO₂ the campus may emit in a year. Without upgrades it emits ${s.co2.toLocaleString('en')} t.`, say: x => `at most ${Number(x).toLocaleString('en')} t of CO₂ a year` },
    { id: 'cfe', label: 'Carbon-free energy target', unit: '% of use, hour by hour', value: '', on: false, source: '', word: 'at least', hint: 'Supply and use must match in the same hour. Harder to reach than a yearly share.', say: x => `at least ${x} % carbon-free, hour by hour` },
    { id: 'price', label: 'CO₂ price', unit: '', value: '', on: false, source: '', hint: 'Emissions cost money, but there is no fixed limit.', home: 'Solver settings' },
    { id: 'ren', label: 'Minimum renewable share', unit: '', value: '', on: false, source: '', hint: 'Counted over the whole year.', home: 'Solver settings' },
  ],
  limits: [{ id: 'budget', label: 'Budget', unit: '€ m', value: '', on: false, source: '', hint: 'The most the upgrades may cost to buy.', ...(s.periods.length > 1 ? { home: 'Model horizon', hint: 'One budget per period.' } : {}), say: x => `a budget of € ${x} m` }],
  missing: s.missing(),
})
export const goalRows = (g: Goal) => [...g.reliability.flatMap(x => x.rows), ...g.sustain, ...g.limits]
/** Every value whose source is assumed or the library, by kind. A default the user keeps stays assumed. */
const assumedOf = (s: Site, g: Goal) => {
  const rows = [...g.missing, ...g.reliability.flatMap(x => [...x.rows.filter(q => q.on), ...(x.makeUp ? [x.makeUp] : [])])].filter(q => q.source && !q.typed)
  const all = [...rows.map(q => ({ kind: q.kind ?? 'Goal', label: q.short ?? q.label, value: q.unit.startsWith('€ m') ? `€ ${q.value} m${q.unit.slice(3)}` : `${q.value} ${q.unit}`, source: q.source })), ...(s.assumes ?? [])]
  return KINDS.map(kind => ({ kind, rows: all.filter(x => x.kind === kind) })).filter(x => x.rows.length)
}
export const assumedBy = (s: Site, g: Goal): { kind: Kind; labels: string[] }[] => assumedOf(s, g).map(k => ({ kind: k.kind, labels: k.rows.map(x => x.label) }))
/** For the report: input, value, source. */
export const assumedRows = (s: Site, g: Goal) => assumedOf(s, g).flatMap(k => k.rows.map(x => [x.label, x.value, x.source]))

/** The site with the limits the user typed. A goal that is not ticked is left out; the first one carries the tables and stays. */
export const withGoal = (s: Site, g: Goal): Site => {
  const rows = new Map(goalRows(g).map(q => [q.id, q]))
  return { ...s, targets: s.targets.filter((t, i) => i === 0 || rows.get(t.id)?.on !== false).map(t => {
    const q = rows.get(t.id), v = Number(q?.value)
    return q?.on && q.value.trim() !== '' && Number.isFinite(v) ? { ...t, limit: v } : t
  }) }
}

/** The goal in one sentence: the same words on the goal screen, at the run and on the result. */
export function goalSentence(s: Site, g: Goal, v: Version, limits?: Record<string, number>): string {
  const parts = goalRows(g).filter(q => q.on && q.value.trim() !== '' && (v === 'full' || !q.missingWhy))
    .map(q => (q.say as (x: string) => string)(limits?.[q.id] !== undefined ? String(limits[q.id]) : q.value))
  const days = g.reliability.find(x => x.makeUp)?.makeUp?.value
  parts.push(s.gridText)
  const empty = goalRows(g).filter(q => q.on && q.value.trim() === '' && (v === 'full' || !q.missingWhy)).map(q => ` ${q.label}: no value yet.`).join('')
  const lead = g.minimise === 'capex' ? 'Lowest investment' : 'Lowest lifetime cost'
  const years = s.periods.map(p => p.year)
  const late = days ? ` A missed delivery still counts when it is made up within ${days} days.` : ''
  const each = years.length > 1 ? ` This holds in each of ${years.slice(0, -1).join(', ')} and ${years[years.length - 1]}.` : ''
  return `${lead} with ${parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]}.${empty}${late}${each}`
}
