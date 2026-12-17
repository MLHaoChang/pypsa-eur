/**
 * DC chain 46b: every word the power-quality card shows, named once (review-ux ah), so the chip, the key and
 * any later chat or workbook copy read the same status words.
 */
import type { PowerQualityCheck, PqDataGap, PqEmissionRow, PqLimitRow, PqRecordState } from '../../api/studyChain'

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

export const PQ_MARGIN_KEY = 'Margin is the share of the limit left. A negative margin means the limit is exceeded.'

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

/** The engine's current-spectrum sources in words; the raw key stays in Expert's Source column (#1194). */
const TOPOLOGY_WORDS: Record<string, string> = {
  'active-front-end': 'active front end', '6-pulse': '6-pulse rectifier', '12-pulse': '12-pulse rectifier',
  '18-pulse': '18-pulse rectifier', 'phase-angle': 'phase-angle controller', 'thyristor-stack': 'thyristor stack',
  burst: 'burst-fired heater', linear: 'linear load',
}
export function spectrumWords(e: Pick<PqEmissionRow, 'spectrum_source' | 'harmonic_source'>): string {
  const src = e.spectrum_source ?? ''
  const demo = /^demo default \((.+)\)$/.exec(src)
  if (demo) return `Generic ${TOPOLOGY_WORDS[demo[1]] ?? 'drive'} shape`
  if (src === 'vendor') return 'Supplied spectrum'
  if (src === 'declared linear') return 'None (linear load)'
  return 'Not given'
}

/** A missing input's label and reason, one full sentence each, from the gap's key. Labels the engine builds
 *  per stage (spectrum, power factor) are already plain words; the fixed ones are named here. */
export const GAP_LABELS: Record<string, string> = {
  sk_mva: 'Fault level at the connection point',
  vn_kv: 'Voltage at the connection point',
  xr: 'X/R at the connection point',
  i_l: 'Maximum demand at the connection point',
  windows: 'Sub-second load profile',
  hysteresis: 'Smallest voltage change counted',
  flicker_meter: 'Flicker-meter study of the load steps',
  window: 'Part of a sub-second window',
}
export const GAP_REASONS: Record<string, string> = {
  sk_mva: 'No limit can be judged without the fault level.',
  vn_kv: 'The connection voltage picks the IEEE 519 limit table.',
  xr: 'Flicker uses a bound that does not need X/R until it is given.',
  i_l: 'Until the maximum demand is given, the stages\' rated current stands in for it.',
  spectrum: 'A generic demo shape stands in until the supplier\'s current spectrum is given.',
  emission: 'This stage has no topology or spectrum, so its harmonics are not judged.',
  unreadable: 'The spectrum or topology stored on this stage\'s load cannot be read, so its harmonics are not judged until it is corrected.',
  power_factor: 'An assumed power factor turns its MW into MVA.',
  windows: 'Flicker from fast load steps is judged on the sub-second load profile, generated in Load smoothing.',
  hysteresis: 'Voltage changes below a small assumed threshold are not counted.',
  flicker_meter: 'Some intervals fall outside the analytic flicker method. A flicker-meter study would judge them.',
  window: 'Part of a window falls outside the flicker method, so it is not judged and never scaled up.',
}
export const gapKind = (g: PqDataGap) => {
  const kind = g.key.replace(/^pq:/, '').split(':')[0]
  if (g.unreadable) return 'unreadable'
  return kind === 'spectrum' && !g.label.startsWith('Harmonic spectrum') ? 'emission' : kind
}
export const gapLabel = (g: PqDataGap) => GAP_LABELS[gapKind(g)] ?? g.label
export const gapReason = (g: PqDataGap): string | null => GAP_REASONS[gapKind(g)] ?? null

/** Units in words: "% of I_L" reads "% of demand current" (IEEE 519's I_L). */
export const unitWords = (unit: string) => unit.replace('I_L', 'demand current')

/** One unit form per figure: "%", "% of I_L", or the index name (Pst, Plt) before the figure. */
export function withUnit(v: number | null | undefined, unit: string): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const u = unitWords(unit)
  return u.startsWith('%') ? `${fmt(v)} ${u}` : `${u} ${fmt(v)}`
}

/** "Total harmonic distortion 1 % · limit 3 % · margin +67 %" (review-ux ak). */
export function worstLine(w: NonNullable<PowerQualityCheck['worst']>): string {
  return `${w.label} ${withUnit(w.value, w.unit)} · limit ${withUnit(w.limit, w.unit)} · margin ${marginPct(w)}`
}

export { fmt as pqFigure }

/** The check record's state (46c), as short status words; never "stale" (review-ux bg). */
export const PQ_RECORD_WORDS: Record<PqRecordState, string> = {
  none: 'Not recorded', current: 'Recorded', stale: 'Out of date', unknown: 'Not compared',
}
/** The chip key: what each state word means (review-ux line 53); "Not compared" only while it shows. */
export function pqRecordKey(state: PqRecordState): string {
  const meaning: Record<PqRecordState, string> = {
    none: 'no record of the check yet', current: 'the record matches the current inputs',
    stale: 'an input changed after the check was recorded',
    unknown: 'the record could not be compared with the current inputs',
  }
  const shown: PqRecordState[] = state === 'unknown' ? ['none', 'current', 'stale', 'unknown'] : ['none', 'current', 'stale']
  return shown.map((s) => `${PQ_RECORD_WORDS[s]}: ${meaning[s]}`).join(' · ')
}
/** The one sentence beside a state that is not Recorded: its cause and the next action that exists (bl). */
export const PQ_RECORD_NEXT: Record<Exclude<PqRecordState, 'current'>, string> = {
  none: 'Record the check to keep its verdict and missing inputs with the study.',
  stale: 'Out of date: the inputs changed after the check was recorded. Record the check again.',
  unknown: 'The record could not be compared with the current inputs. Record the check again.',
}
export const PQ_RECORD_ACTION = 'Record check'
export const PQ_RECORDING = 'Recording the check…'
export const PQ_RECORD_READ_ONLY = 'You can view this project but not change it, so the check cannot be recorded.'

/** The gap kinds whose input has its home elsewhere: the connection's fault level and voltage (Connection
 *  limits), and the PoC X/R (Project info). A unit's spectrum carries its own `fix` (its Load's field). */
export type PqGapHome = 'fault_level' | 'poc_xr' | 'fix' | null
export function pqGapHome(g: PqDataGap): PqGapHome {
  const kind = gapKind(g)
  if (kind === 'sk_mva' || kind === 'vn_kv') return 'fault_level'
  if (kind === 'xr') return 'poc_xr'
  return g.fix ? 'fix' : null
}
