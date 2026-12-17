/**
 * DC chain 46b: every word the power-quality card shows, named once (review-ux ah), so the chip, the key and
 * any later chat or workbook copy read the same status words.
 */
import type { PowerQualityCheck, PqLimitRow } from '../../api/studyChain'

export const PQ_TITLE = 'Power quality at the connection'
export const PQ_HINT = 'Harmonics, current distortion and flicker of the data-centre load, against the study basis'

/** The status chip: one short word, never the sentence beside it (review-ux bg). */
export const PQ_VERDICT_WORDS: Record<PowerQualityCheck['verdict'], string> = {
  pass: 'Pass', fail: 'Fail', incomplete: 'Incomplete',
}
export const PQ_ROW_WORDS: Record<PqLimitRow['verdict'], string> = {
  pass: 'Pass', fail: 'Fail', unknown: 'Not judged',
}
/** The sentence beside the chip. */
export const PQ_HEADLINE: Record<PowerQualityCheck['verdict'], string> = {
  pass: 'Every judged limit is met at the connection point.',
  fail: 'At least one limit is exceeded at the connection point.',
  incomplete: 'No limit is exceeded, but some cannot be judged until the missing inputs below are supplied.',
}
/** The chip key (#1199): what each chip means, shown under the verdict. */
export const PQ_CHIP_KEY = 'Pass: every limit met · Fail: a limit exceeded · Incomplete: a limit cannot be judged yet'

export const PQ_INDICATIVE_CHIP = 'Indicative'
export const pqIndicativeKey = (units: number) =>
  `Indicative: ${units === 1 ? 'one stage uses' : `${units} stages use`} a generic demo current spectrum, ` +
  'not a supplier\'s. Supply each spectrum to firm up the result.'

export const PQ_MARGIN_KEY = 'Margin is the share of the limit left; a negative margin means the limit is exceeded.'

/** Flicker needs the sub-second load profile (issue 06), made in Load smoothing above. */
export const PQ_WINDOWS_STALE =
  'Out of date: the load inputs changed after the sub-second load profile was generated. ' +
  'Generate it again in Load smoothing, above, to judge flicker.'
export const PQ_WINDOWS_NONE =
  'The sub-second load profile has not run yet. Generate it in Load smoothing, above, to judge flicker.'

export const PQ_NOT_OPEN = 'Open the project to check its power quality.'
export const PQ_UNAVAILABLE = 'The power-quality check could not be read. Try again in a moment.'
export const PQ_READING = 'Reading the power-quality check…'

export const pqGapsSummary = (n: number) => `${n} missing ${n === 1 ? 'input' : 'inputs'}`
export const pqMore = (n: number) => `(${n} more) Show all`
export const PQ_SHOW_FEWER = 'Show fewer'
export const PQ_GAPS_FOLD = 5

const fmt = (v: number | null | undefined) =>
  v == null || !Number.isFinite(v) ? '—' : Number(v.toPrecision(3)).toString()

/** The margin as a share of the limit, signed: negative when the limit is exceeded. */
export function marginPct(row: Pick<PqLimitRow, 'margin' | 'limit'>): string {
  if (row.margin == null || row.limit == null || row.limit === 0) return '—'
  const pct = (row.margin / row.limit) * 100
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(0)} %`
}

/** One unit form per figure: "%", "% of I_L", or the index name (Pst, Plt) before the figure. */
export function withUnit(v: number | null | undefined, unit: string): string {
  if (v == null || !Number.isFinite(v)) return '—'
  return unit.startsWith('%') ? `${fmt(v)} ${unit}` : `${unit} ${fmt(v)}`
}

/** "Total harmonic distortion 1 % · limit 3 % · margin +67 %" (review-ux ak). */
export function worstLine(w: NonNullable<PowerQualityCheck['worst']>): string {
  return `${w.label} ${withUnit(w.value, w.unit)} · limit ${withUnit(w.limit, w.unit)} · margin ${marginPct(w)}`
}

export { fmt as pqFigure }
