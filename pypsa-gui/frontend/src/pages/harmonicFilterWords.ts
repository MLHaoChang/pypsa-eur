// The harmonic filter design in the user's words (DC review 08 PR3, UX (55) note 1): every reason the block
// shows goes through here, so no engine key, note string or exception text reaches the screen. An unknown key
// or sentence falls back to a generic sentence, never the raw text.
import type { HarmonicFilterFreshness, HarmonicFilterRow } from '../api/campusElectrical'

export const FILTER_GENERIC_NOT_EVALUATED = 'the filter design could not be evaluated for this run'
export const FILTER_GENERIC_STALE = 'the inputs it was designed with'
export const FILTER_GENERIC_UNKNOWN = 'its inputs could not be compared with this run'
export const FILTER_FAILED = 'The harmonic filter design could not run for this campus. The checks above still stand.'
export const FILTER_UNKNOWN_ROW = 'Indicative: the resonance is cleared, but IEEE 519 and the harmonic duty are not evaluated (no harmonic spectrum).'

export const FILTER_RESONANCE_OPEN_ROW = 'Indicative: a resonance is too close, but a source without inputs can still move it.'
export const FILTER_LEVEL_OPEN_ROW = 'Not judged: over a limit at the fault level in the Campus file, but that level is only assumed.'
export const FILTER_OPEN_ROW = 'Indicative: nothing fails as far as known, but not every limit could be judged.'

/** A status row's note ("not evaluated: …") in words; matched on the engine's stable sentence starts. */
const NOT_EVALUATED_WORDS: ReadonlyArray<[RegExp, string]> = [
  [/background alone is over/i, 'the background alone is over the harmonic voltage limit, and no filter is sized for that'],
  [/amplified by the site/i, 'the site’s own capacitor banks and cables lift the background over the harmonic voltage limit, and no filter is sized for that'],
  [/passes and no resonance flags as far as known/i, 'nothing fails as far as known, but not every limit could be judged'],
  [/IEEE 519 is unknown/i, 'IEEE 519 is unknown (no harmonic spectrum) and no resonance is flagged'],
  [/no load behind the PoC/i, 'the campus has no load at the connection point to size a filter against'],
  [/no short-circuit level/i, 'the connection point has no short-circuit level'],
  [/did not complete/i, 'the harmonic scan of this run did not complete, so no filter is designed'],
]

/** The line for a run without a filter because two links may be one connection; the scan above it gives the reason. */
export const FILTER_OPEN_CONNECTION = 'Not judged: two links may be one connection, so no filter is designed.'

/** The engine's own sentences (`harmonic_filter.NO_SK_MAX` and so on), so the schedule and this block ask alike. */
export const FILTER_NO_SK_MAX = "The highest fault level is not known: the number in the Campus file is only assumed. Enter your grid operator's figure there, under “Maximum short-circuit power (MVA)”."
export const FILTER_NO_SK_MIN = "The lowest fault level is not known: the number in the Campus file is only assumed. Enter your grid operator's figure there, under “Minimum short-circuit power (MVA)”."
export const FILTER_NO_SK_BOTH = "The lowest and the highest fault level are not known: the numbers in the Campus file are only assumed. Enter your grid operator's figures there, under “Minimum short-circuit power (MVA)” and “Maximum short-circuit power (MVA)”."
export const FILTER_NO_U_LIMITS = "The grid code states no harmonic voltage limits, so the harmonic voltage is not judged. Enter them in the grid code, or choose a grid code that has them."

/** Beside a pass: the limits hold for everything at the connection point, and the background is not known. */
export const FILTER_NO_BACKGROUND = "No background harmonics are entered, so only the site's own emission was judged against the harmonic voltage limits. Confirm it with a measurement at the connection point."
export const lacksBackground = (rows: readonly HarmonicFilterRow[]): boolean =>
  rows.some(r => r.verdict !== 'reject' && (r.note ?? '').includes(FILTER_NO_BACKGROUND))

/** Why IEEE 519 is not judged; matched on the engine's reason. */
const NO_TDD_WORDS: ReadonlyArray<[RegExp, string]> = [
  [/names no current-distortion standard/i, 'the grid code names no current-distortion standard. Choose a grid code that names one.'],
  [/no short-circuit level/i, 'the connection point has no short-circuit level. Enter it in the Campus file.'],
  [/no load behind/i, 'the site has no load behind the connection point.'],
  [/no voltage at/i, 'the connection point has no voltage. Enter it in the Campus file.'],
  [/outside the possible range/i, 'the distortion is outside the possible range. Check the fault level and the load.'],
  [/no harmonic source/i, 'the site has no harmonic source.'],
  [/no input for/i, 'harmonic sources of the site have no inputs.'],
]

const plural = (list: string) => list.includes(',')

/** "23, 25" as "orders 23 and 25", "23" as "order 23". */
const ordersWords = (list: string) => (plural(list) ? `orders ${list.replace(/, (\d+)$/, ' and $1')}` : `order ${list}`)

/** What the design could not judge, so that no set can be chosen; matched on the engine's stable words, with the
 *  orders and the names it gives. */
const NOT_JUDGED_WORDS: ReadonlyArray<[RegExp, (m: RegExpMatchArray) => string]> = [
  [/lowest and the highest fault level are not known/i, () => FILTER_NO_SK_BOTH],
  [/highest fault level is not known/i, () => FILTER_NO_SK_MAX],
  [/lowest fault level is not known/i, () => FILTER_NO_SK_MIN],
  [/no harmonic voltage limit for orders that the site emits \(([\d, ]+)\)/i, m =>
    `The grid code states no harmonic voltage limit for ${ordersWords(m[1])}. Enter ${plural(m[1]) ? 'these limits' : 'this limit'} in the grid code, or choose a grid code that has ${plural(m[1]) ? 'them' : 'it'}.`],
  [/IEEE 519 unknown before the filter \((.*?)\), so/i, m =>
    `IEEE 519 is not judged for this site: ${NO_TDD_WORDS.find(([re]) => re.test(m[1]))?.[1] ?? 'its inputs are not complete.'}`],
  [/no harmonic voltage limits/i, () => FILTER_NO_U_LIMITS],
  [/measured background leaves out orders that the site emits \(([\d, ]+)\)/i, m =>
    `The measured background leaves out ${ordersWords(m[1])}, so the harmonic voltage is not judged. Measure ${plural(m[1]) ? 'these orders' : 'this order'} and add ${plural(m[1]) ? 'them' : 'it'} to the background harmonics.`],
  [/(?:covers the known harmonic sources only|no harmonic source has inputs)[^:;]*: no input for ([^;]+)/i, m =>
    `Harmonic sources of the site have no inputs yet: ${m[1].trim()}. Enter the harmonic spectrum of each one in the asset form.`],
  [/too close to call/i, () => 'A limit is too close to call over the range of fault levels.'],
]

/** The reasons in words, each once, from the rows an answer can still change: a rejected set fails whatever it is. */
export function notJudgedReasons(rows: readonly HarmonicFilterRow[]): string[] {
  const text = rows.filter(r => r.verdict !== 'reject').map(r => `${r.note ?? ''}; ${r.not_judged ?? ''}`).join('; ')
  return NOT_JUDGED_WORDS.flatMap(([re, words]) => {
    const m = text.match(re)
    return m ? [words(m)] : []
  })
}

const FAILS_WORDS: ReadonlyArray<[keyof HarmonicFilterRow, string, string]> = [
  ['tdd_verdict', 'fail', 'the current distortion is over the IEEE 519 limit'],
  ['voltage_verdict', 'fail', 'the harmonic voltage is over its limit'],
  ['resonance_verdict', 'flag', 'a resonance is too close to an order the site emits'],
  ['duty_verdict', 'fail', 'a capacitor is over its duty limit'],
]

/** Which limits a rejected set fails, in words and without figures; null when the run does not say. */
export function failsWords(row: HarmonicFilterRow): string | null {
  const fails = FAILS_WORDS.filter(([key, bad]) => row[key] === bad).map(([, , words]) => words)
  return fails.length ? `Fails: ${fails.join('; ')}.` : null
}

export function notEvaluatedWords(note: string | null | undefined): string {
  const hit = NOT_EVALUATED_WORDS.find(([re]) => re.test(note ?? ''))
  return hit ? hit[1] : FILTER_GENERIC_NOT_EVALUATED
}

/** What changed since the run, by the basis key `harmonic_filter_freshness` names; an unknown key is generic. */
const CHANGED_WORDS: Record<string, string> = {
  record: 'the stored filter record',
  outputs: 'the stored filter tables',
  inputs: 'the grid and load inputs',
}

export function changedWords(changed: readonly string[] | undefined): string {
  const words = [...new Set((changed ?? []).map(k => CHANGED_WORDS[k] ?? FILTER_GENERIC_STALE))]
  return words.length ? words.join(' and ') : FILTER_GENERIC_STALE
}

const UNKNOWN_WORDS: ReadonlyArray<[RegExp, string]> = [
  [/run changed while it was read/i, 'the run changed while it was read'],
  [/project changed while it was checked/i, 'the project changed while it was checked'],
  [/kept no grid-code record/i, 'the run kept no grid-code record'],
  [/grid-code record does not read/i, 'the run’s grid-code record does not read'],
  [/project network is gone/i, 'the project network is gone'],
  [/grid code no longer loads/i, 'the run’s grid code no longer loads'],
]

export function unknownWords(reason: string | null | undefined): string {
  const hit = UNKNOWN_WORDS.find(([re]) => re.test(reason ?? ''))
  return hit ? hit[1] : FILTER_GENERIC_UNKNOWN
}

/** The freshness line, or null when the design is up to date (fresh, or a record the backend did not check). */
export function freshnessLine(
  freshness: HarmonicFilterFreshness | undefined, changed?: readonly string[], reason?: string | null,
): { tone: 'warn' | 'neutral'; chip: string; text: string } | null {
  if (freshness === 'stale') {
    return { tone: 'warn', chip: 'Out of date',
      text: `Out of date: ${changedWords(changed)} changed after this run. Run the grid checks again.` }
  }
  if (freshness === 'unknown') {
    return { tone: 'neutral', chip: 'Not checked', text: `Could not be checked: ${unknownWords(reason)}.` }
  }
  return null
}

const KIND_WORDS: Record<string, string> = { 'single-tuned': 'Single-tuned', 'c-type': 'C-type' }

/** "single-tuned + single-tuned + c-type" as "Single-tuned ×2 + C-type". */
export function kindWords(kind: string | null | undefined): string {
  if (!kind) return '—'
  const counts = new Map<string, number>()
  for (const k of kind.split(' + ')) counts.set(k, (counts.get(k) ?? 0) + 1)
  return [...counts].map(([k, n]) => `${KIND_WORDS[k] ?? 'Filter'}${n > 1 ? ` ×${n}` : ''}`).join(' + ')
}

/** A re-scan row's verdict in words ("filter notch" is the filter's own tuning, not a network resonance). */
export const SCAN_VERDICT_WORDS: Record<string, string> = {
  clear: 'Clear', flag: 'Inside the clearance', 'filter notch': 'Filter’s own notch',
}
export const scanVerdictWords = (v: string): string => SCAN_VERDICT_WORDS[v] ?? 'Not judged'

export const PASS_FAIL_WORDS: Record<string, string> = { pass: 'Passes', fail: 'Fails', clear: 'Clear', flag: 'Flagged', unknown: 'Unknown' }
export const passFailWords = (v: string | null | undefined): string => (v ? PASS_FAIL_WORDS[v] : null) ?? '—'

/** A row's own note, in words: the limits a rejected set fails, or the indicative sentence (W1: notes, no figures). */
export function rowNoteWords(row: HarmonicFilterRow): string | null {
  if (row.verdict === 'reject') return failsWords(row)
  if (row.verdict !== 'unknown') return null
  if (/over a limit at the fault level in the Campus file/i.test(row.note ?? '')) return FILTER_LEVEL_OPEN_ROW
  if (/resonance is too close, but a source without inputs/i.test(row.note ?? '')) return FILTER_RESONANCE_OPEN_ROW
  if (row.spectrum === 'none' || !notJudgedReasons([row]).length) return FILTER_UNKNOWN_ROW
  return FILTER_OPEN_ROW
}
