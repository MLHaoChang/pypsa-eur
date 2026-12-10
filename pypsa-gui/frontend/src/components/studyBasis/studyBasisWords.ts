// The study basis (DC chain 40b) in words: Expert's labels and Guided's plain
// sentences. The ids and labels follow `services/study_chain/basis.py` CRITERIA.
import type { PassRule, StudyBoundary, StudyCriterion } from '../../api/studyChain'
import { displayName } from '../../utils/displayName'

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
  availability: 'Availability target',
  poc_ramp: 'Ramp limit at the point of connection',
  thd: 'Voltage THD at the point of connection',
  pst: 'Short-term flicker severity',
  unbalance: 'Voltage unbalance (negative sequence)',
  frequency_band: 'Frequency band, continuous operation',
  voltage_band: 'Voltage band at the point of connection',
  co2: 'CO2 cap',
  cfe: 'Carbon-free energy share',
  cost_basis: 'Cost basis (money year)',
}

/** Guided's plain name per criterion, for the sentence. */
const PLAIN: Record<string, string> = {
  availability: 'Hours without power',
  poc_ramp: 'Ramp at the connection',
  thd: 'Voltage distortion (THD)',
  pst: 'Flicker (Pst)',
  unbalance: 'Voltage unbalance',
  frequency_band: 'Frequency',
  voltage_band: 'Voltage',
  co2: 'CO2',
  cfe: 'Carbon-free energy',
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
  if (Array.isArray(c.value)) return `${num(c.value[0])} to ${num(c.value[1])} ${unitWords(c.unit)}`.trimEnd()
  return `${num(c.value)} ${unitWords(c.unit)}`.trimEnd()
}

/** Guided's sentence for one criterion: "Ramp at the connection: at most 4 MW per minute". */
export function plainSentence(id: string, c: StudyCriterion): string {
  if (id === 'cost_basis') {
    const currency = c.unit.replace(/ money year$/, '')
    return c.value === null ? 'Prices: money year not set' : `Prices in ${num(c.value as number)} money (${currency})`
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

/** Expert's source column, a closed set (UX 43). The template default and a stored
 *  basis are told apart for the whole basis here; per criterion once overrides land (40b S2). */
export type SourceKind = 'goal' | 'finance' | 'code' | 'default' | 'user'
export function sourceKind(id: string, c: StudyCriterion, isDefault: boolean): SourceKind {
  if (GOAL_CRITERIA.includes(id)) return 'goal'
  if (id === 'cost_basis') return 'finance'
  if (c.source === 'code') return 'code'
  return isDefault ? 'default' : 'user'
}
export const SOURCE_WORDS: Record<SourceKind, string> = {
  goal: 'Set in Goal',
  finance: 'Set in finance settings',
  code: 'Grid code',
  default: 'Template default',
  user: 'Set by you',
}

/** Where a criterion comes from: the cite for a code, the note for a user choice. */
export function sourceText(c: StudyCriterion): string {
  return (c.source === 'code' ? c.cite : c.note) ?? ''
}

export const BASIS_PROBLEM_LEAD = 'The study basis cannot be read'
export const SEE_FULL_BASIS = 'See the full study basis'
