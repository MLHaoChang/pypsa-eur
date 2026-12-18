// The study basis (DC chain 40b) in words: Expert's labels and Guided's plain
// sentences. The ids and labels follow `services/study_chain/basis.py` CRITERIA.
import type { PassRule, StudyBoundary, StudyCriterion } from '../../api/studyChain'
import { displayName } from '../../utils/displayName'
import { SYMBOL } from '../../utils/money'
import { siteTypeShort } from '../reliabilityGoal/SiteTypeSelect'
import type { EhArchetype } from '../../api/simulation'

/** The order both views list the criteria in (`basis.CRITERIA`). */
export const CRITERION_ORDER = [
  'availability', 'poc_ramp', 'thd', 'pst', 'unbalance',
  'frequency_band', 'voltage_band', 'co2', 'cfe', 'cost_basis',
] as const

/** The goals the Goal card edits (reliability goal, CO2 limit, CFE target):
 *  Guided does not repeat them under their own fields (UX 43), and Expert names Goal as their source. */
export const GOAL_CRITERIA: readonly string[] = ['availability', 'co2', 'cfe']
export const GOALS_ABOVE = 'Plus the goals above'

/** Expert's label per criterion (`basis.CRITERIA[id].label`). */
export const CRITERION_LABEL: Record<string, string> = {
  // The goal rows take the Goal card's own field labels (UX 43).
  availability: 'Allowed shortfall',
  poc_ramp: 'Ramp limit at the point of connection',
  thd: 'Voltage THD at the point of connection',
  pst: 'Short-term flicker severity',
  unbalance: 'Voltage unbalance (negative sequence)',
  frequency_band: 'Frequency band, continuous operation',
  voltage_band: 'Voltage band at the point of connection',
  co2: 'CO₂ limit',
  cfe: 'Carbon-free energy target',
  cost_basis: 'Cost basis (money year)',
}

/** Guided's plain name per criterion, for the sentence. */
const PLAIN: Record<string, string> = {
  poc_ramp: 'Ramp at the connection',
  thd: 'Voltage distortion (THD)',
  pst: 'Flicker (Pst)',
  unbalance: 'Voltage unbalance',
  frequency_band: 'Frequency',
  voltage_band: 'Voltage',
}

export const PASS_RULE_WORDS: Record<PassRule, string> = {
  '<=': 'at most',
  '>=': 'at least',
  within: 'between',
  reported: 'reported, not judged',
}

export const GRID_ROLE_WORDS: Record<StudyBoundary['grid_role'], string> = {
  island: 'Runs as an island, with no grid',
  grid_connected: 'Connected to the grid',
  both: 'Connected to the grid and able to run as an island',
}

/** The cost basis year as words: "2025 money (€)", or null when none is set. A year, not an
 *  amount, so it does not go through `money()`; the currency symbol is `money.ts`'s. */
export function costYearText(c: StudyCriterion): string | null {
  if (c.value === null) return null
  const code = c.unit.replace(/ money year$/, '')
  return `${num(c.value as number)} money (${SYMBOL[code] ?? code})`
}

/** A number as typed: no trailing zeros, no float noise. */
function num(v: number): string {
  return String(Number(v.toPrecision(12)))
}

const UNIT_WORDS: Record<string, string> = {
  'h/yr': 'hours a year',
  'MW/min': 'MW per minute',
  't/yr': 't a year',
  pu: 'per unit',
  Pst: '',
}

/** A unit in words ("hours a year", "MW per minute"); a unit with no words stays as it is. */
export function unitWords(unit: string): string {
  return UNIT_WORDS[unit] ?? unit
}

/** The value with its unit, as Expert's table shows it ("—" when none is set). */
export function valueText(c: StudyCriterion): string {
  if (c.value === null) return '—'
  if (/ money year$/.test(c.unit)) return costYearText(c) as string
  if (Array.isArray(c.value)) return `${num(c.value[0])} to ${num(c.value[1])} ${unitWords(c.unit)}`.trimEnd()
  return `${num(c.value)} ${unitWords(c.unit)}`.trimEnd()
}

/** Guided's sentence for one criterion: "Ramp at the connection: at most 4 MW per minute". */
export function plainSentence(id: string, c: StudyCriterion): string {
  if (id === 'cost_basis') {
    const year = costYearText(c)
    return year === null ? 'Prices: money year not set' : `Prices in ${year}`
  }
  const name = PLAIN[id] ?? CRITERION_LABEL[id] ?? id
  if (c.value === null || c.pass_rule === 'reported') return `${name}: reported, no target`
  const metric = c.metric ? ` (${c.metric})` : ''
  if (Array.isArray(c.value)) {
    return `${name}: between ${num(c.value[0])} and ${num(c.value[1])} ${unitWords(c.unit)}`.trimEnd()
  }
  return `${name}: ${PASS_RULE_WORDS[c.pass_rule]} ${num(c.value)} ${unitWords(c.unit)}`.trimEnd() + metric
}

/** The point of connection by display name ("Grid import at bus Grid"), or null when none is named. */
export function pocText(b: StudyBoundary): string | null {
  if (!b.poc || (!b.poc.bus && !b.poc.link)) return null
  if (b.poc.link && b.poc.bus) return `${displayName(b.poc.link)} at bus ${displayName(b.poc.bus)}`
  return displayName((b.poc.link ?? b.poc.bus) as string)
}

/** Expert's source column, a closed set (UX 43), per criterion: a stored basis's
 *  criterion is "Set by you" only when it differs from the template default
 *  (`overridden`, 40b S2). */
export type SourceKind = 'goal' | 'finance' | 'code' | 'cited' | 'default' | 'user'
export function sourceKind(
  id: string, c: StudyCriterion, isDefault: boolean, overridden: readonly string[] = [],
  held: Readonly<Record<string, string>> = {},
): SourceKind {
  if (GOAL_CRITERIA.includes(id)) return 'goal'
  if (id === 'cost_basis') return 'finance'
  // "Grid code" is a limit the project's set grid code holds (DC-COH-D3, UX 44); a cited
  // template default stays overridable, so it reads as the template's.
  if (id in held) return 'code'
  if (c.source === 'code') return 'cited'
  return !isDefault && overridden.includes(id) ? 'user' : 'default'
}
/** The grid code's part of the basis view (DC-COH-D3): the criteria the set code states
 *  (id → the code's title), read from the code and changed there; the user's own value of
 *  each, set aside while the code holds it; and why a criterion stays the basis's own. */
export interface GridCodeView {
  held: Readonly<Record<string, string>>
  setAside: Readonly<Record<string, StudyCriterion>>
  notes: Readonly<Record<string, string>>
}
export function gridCodeView(data: unknown): GridCodeView {
  const d = data as {
    held_by_grid_code?: Record<string, string>, set_aside?: Record<string, StudyCriterion>,
    grid_code_notes?: Record<string, string>,
  } | undefined
  return { held: d?.held_by_grid_code ?? {}, setAside: d?.set_aside ?? {}, notes: d?.grid_code_notes ?? {} }
}

export const SOURCE_WORDS: Record<SourceKind, string> = {
  goal: 'Set in Goal',
  finance: 'Set in finance settings',
  code: 'Grid code',
  cited: 'Template default',
  default: 'Template default',
  user: 'Set by you',
}

const ARCHETYPE_ID = /\b(strong_grid|weak_flexible|off_grid)\b/g

/** Where a criterion comes from: the cite for a code, the note for a user choice;
 *  a site type id by its words, and a capital first letter. */
export function sourceText(c: StudyCriterion): string {
  const text = ((c.source === 'code' ? c.cite : c.note) ?? '').replace(ARCHETYPE_ID, a => siteTypeShort(a as EhArchetype))
  return text.charAt(0).toUpperCase() + text.slice(1)
}

const INVALID_LEAD = /^the stored study basis is invalid: /

/** The problem in plain words: a criterion by its label, one lead only (UX 43). */
export function problemText(problem: string | null): string {
  const raw = problem ?? 'no basis was returned'
  const named = raw.replace(/\bcriterion (\w+)/g, (m, id: string) => CRITERION_LABEL[id] ?? m)
  const lead = INVALID_LEAD.test(named) ? 'The stored study basis is invalid' : BASIS_PROBLEM_LEAD
  const rest = named.replace(INVALID_LEAD, '')
  return `${lead}: ${rest}.`
}

export const BASIS_PROBLEM_LEAD = 'The study basis cannot be read'
export const SEE_FULL_BASIS = 'See the full study basis'
