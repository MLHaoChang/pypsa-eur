// The study basis (DC chain 40b) in words: Expert's labels and Guided's plain
// sentences. The ids and labels follow `services/study_chain/basis.py` CRITERIA.
import type { PassRule, StudyBoundary, StudyCriterion } from '../../api/studyChain'

/** The order both views list the criteria in (`basis.CRITERIA`). */
export const CRITERION_ORDER = [
  'availability', 'poc_ramp', 'thd', 'pst', 'unbalance',
  'frequency_band', 'voltage_band', 'co2', 'cfe', 'cost_basis',
] as const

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
  cost_basis: 'Costs',
}

export const PASS_RULE_WORDS: Record<PassRule, string> = {
  '<=': 'at most',
  '>=': 'at least',
  within: 'within',
  reported: 'reported, not judged',
}

export const GRID_ROLE_WORDS: Record<StudyBoundary['grid_role'], string> = {
  island: 'Runs as an island, with no grid',
  grid_connected: 'Connected to the grid',
  both: 'Connected to the grid and able to run as an island',
}

/** A number as typed: no trailing zeros, no exponent for ordinary values. */
function num(v: number): string {
  return String(Number(v.toPrecision(12)))
}

/** The value with its unit, as Expert's table shows it ("—" when none is set). */
export function valueText(c: StudyCriterion): string {
  if (c.value === null) return '—'
  if (Array.isArray(c.value)) return `${num(c.value[0])}–${num(c.value[1])} ${c.unit}`
  return `${num(c.value)} ${c.unit}`
}

/** The unit as Guided's sentence reads it. */
function plainUnit(unit: string): string {
  if (unit === 'h/yr') return 'h a year'
  if (unit === 't/yr') return 't a year'
  if (unit === 'Pst') return ''
  return unit
}

/** Guided's sentence for one criterion: "Hours without power: at most 3 h a year (LOLE)". */
export function plainSentence(id: string, c: StudyCriterion): string {
  const name = PLAIN[id] ?? CRITERION_LABEL[id] ?? id
  if (id === 'cost_basis') {
    const currency = c.unit.replace(/ money year$/, '')
    return c.value === null ? `${name}: money year not set` : `${name} in ${currency} of ${num(c.value as number)}`
  }
  if (c.value === null || c.pass_rule === 'reported') {
    return `${name}: reported, no target`
  }
  const metric = c.metric ? ` (${c.metric})` : ''
  if (Array.isArray(c.value)) {
    return `${name} kept within ${num(c.value[0])}–${num(c.value[1])} ${plainUnit(c.unit)}`.trimEnd()
  }
  return `${name}: ${PASS_RULE_WORDS[c.pass_rule]} ${num(c.value)} ${plainUnit(c.unit)}`.trimEnd() + metric
}

/** "Point of connection: grid_import at bus grid", or null when the boundary names none. */
export function pocText(b: StudyBoundary): string | null {
  if (!b.poc || (!b.poc.bus && !b.poc.link)) return null
  if (b.poc.link && b.poc.bus) return `${b.poc.link} at bus ${b.poc.bus}`
  return (b.poc.link ?? b.poc.bus) as string
}

/** Where a criterion comes from: the cite for a code, the note for a user choice. */
export function sourceText(c: StudyCriterion): string {
  return (c.source === 'code' ? c.cite : c.note) ?? ''
}

export const ASSUMED_TITLE = 'Assumed: a user choice, not a cited code. Replace it with your own value when you have one.'
export const BASIS_PROBLEM_LEAD = 'The study basis cannot be read'
