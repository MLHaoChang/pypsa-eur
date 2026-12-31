// The control-strategy proposal (DC 12) in plain words: one builder shared by the
// Grid-forming tab's section and the asset form's Controls block, so the two say the
// same thing about a unit (UX rule: one cause sentence per reason, pinned by a test).
// No engine terms here: the strength is "grid strength", the modes are words.
import type { ControlStrategyPoc, ControlStrategyRow, ControlStrategyState, LossVerdict } from '../api/campusElectrical'
import { controlModeLabel } from '../plainNames'

export const CONTROL_STRATEGY_KEY = (name: string) => ['campusElectrical', 'controlStrategy', name] as const

/** Guided's screening line. */
export const SCREENING_LINE = 'Screening only: confirm it in a detailed grid study.'
/** Expert's one screening line in its place: the same words, naming the study kind. */
export const SCREENING_LINE_EXPERT = 'Screening only: confirm it in a detailed grid study (EMT/RMS).'

export const BAND_WORDS: Record<ControlStrategyRow['band'], string> = {
  very_weak: 'very weak', weak: 'weak', moderate: 'moderate', strong: 'strong',
}

export const MODE_WORDS: Record<string, string> = {
  gfm_vsm: 'grid-forming (virtual inertia)',
  gfm_droop: 'grid-forming (droop)',
  gfl_fw: 'grid-following with frequency response',
  gfl_qu: 'grid-following with voltage control',
  load: 'a load converter, not a source',
}

/** A mode in words; a mode the map lacks takes the Controls block's own label. */
export function modeWords(mode: string): string {
  if (MODE_WORDS[mode]) return MODE_WORDS[mode]
  const label = controlModeLabel(mode)
  return label.charAt(0).toLowerCase() + label.slice(1)
}

/** The proposed reactive-power mode in words (gridspine `voltage_control` Q modes). */
export const Q_MODE_WORDS: Record<string, string> = {
  inherent_qv: 'inherent (grid-forming)',
  q_of_v: 'voltage-dependent',
  v_control: 'voltage control',
  pf: 'fixed power factor',
  q_fixed: 'fixed reactive power',
}
export const qModeWords = (q: string): string => Q_MODE_WORDS[q] ?? q.replace(/_/g, ' ')

/** A strength figure: one decimal; null (no grid-following source left) is not a figure. */
export const strengthText = (v: number | null | undefined): string | null =>
  v === null || v === undefined || !Number.isFinite(v) ? null : v.toFixed(1)

const isGfm = (mode: string) => mode.startsWith('gfm_')

const BAND_ORDER: ControlStrategyRow['band'][] = ['very_weak', 'weak', 'moderate', 'strong']
const bandWords = (band: string): string => BAND_WORDS[band as ControlStrategyRow['band']] ?? band.replace(/_/g, ' ')

/** The band a near-edge value is close to. The engine (gridspine `control_strategy.band`) flags a
 *  value within 10 % of an edge and reports the weaker band, so the neighbour is the next stronger one. */
export function nearBand(band: ControlStrategyRow['band']): string | null {
  const next = BAND_ORDER[BAND_ORDER.indexOf(band) + 1]
  return next ? bandWords(next) : null
}

/** "The grid is weak at its bus", with ", close to moderate" when the value sits near a band edge. */
function bandAt(row: ControlStrategyRow): string {
  const near = row.near_edge ? nearBand(row.band) : null
  return `The grid is ${bandWords(row.band)} at its bus${near ? `, close to ${near}` : ''}`
}

/** What the proposal says about one unit, without its name; the mode is its own sentence:
 *  "grid-forming (droop). Grid strength at its bus goes from 2.4 to 3.4 when it is grid-forming."
 *  The panel prefixes the unit's name; the Controls block "Proposed: ". */
/** The engine's per-unit notes (gridspine/static/control_strategy.py NOTE_* and LABEL, joined with
 *  "; ") in plain words, keyed by the full engine note. null drops a note the screen already says
 *  (the screening line, the unit's mode). A note not listed here shows as the engine wrote it. */
export const NOTE_WORDS: Record<string, string | null> = {
  'PLL and current-loop tuning must be stable at this ESCR; vendor to confirm':
    'The PLL and current-loop tuning must be stable at this grid strength. The vendor confirms it.',
  'remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min':
    'A grid-forming unit at another bus is not counted, since the study did not re-run. ' +
    'One at the same bus counts at its guaranteed minimum fault current.',
  'load converter, not a grid-forming source; not screened': null,
  'screening; confirm in EMT/RMS': null,
}

/** A unit's engine note as lines: each full engine note found (they may hold "; " themselves) in
 *  its words, dropped ones left out; any other "; "-separated part as it comes. */
export function noteLines(note: string): string[] {
  const keys = Object.keys(NOTE_WORDS).sort((a, b) => b.length - a.length)
  const out: string[] = []
  let rest = note
  while (rest) {
    const key = keys.find(k => rest === k || rest.startsWith(`${k}; `))
    if (key !== undefined) {
      const words = NOTE_WORDS[key]
      if (words) out.push(words)
      rest = rest.slice(key.length + 2)
      continue
    }
    const cut = rest.indexOf('; ')
    const part = (cut < 0 ? rest : rest.slice(0, cut)).trim()
    if (part) out.push(part)
    rest = cut < 0 ? '' : rest.slice(cut + 2)
  }
  return out
}

export function controlStrategyWords(row: ControlStrategyRow, escrEff: Record<string, number | null> = {}): string {
  const mode = modeWords(row.mode)
  if (row.mode === 'load') return `${mode}, so it is not screened here.`
  if (isGfm(row.mode)) {
    const before = strengthText(row.escr_worst)
    const after = strengthText(escrEff[row.bus])
    if (before && after && before !== after) {
      return `${mode}. Grid strength at its bus goes from ${before} to ${after} when it is grid-forming.`
    }
    return `${mode}. ${bandAt(row)}.`
  }
  const tail = row.band === 'very_weak' ? ' A detailed grid study must confirm it before it connects.'
    : row.band === 'strong' ? '' : ' The vendor confirms the control tuning.'
  return `${mode}. ${bandAt(row)}.${tail}`
}

/** The connection point's summary line, or null without one. */
export function pocWords(poc: ControlStrategyPoc | null, reachable: boolean | null): string | null {
  if (!poc) return null
  const before = strengthText(poc.escr_eff_before)
  const after = strengthText(poc.escr_eff_after)
  const gfm = poc.gfm_units.length
  const units = `${gfm} grid-forming unit${gfm === 1 ? '' : 's'}`
  let line: string
  if (!before) line = 'At the connection point: no grid-following source to screen.'
  else if (!after) line = `At the connection point: grid strength ${before}, and every source is grid-forming.`
  else if (gfm === 0) line = `At the connection point: grid strength ${before}, and no unit needs to be grid-forming.`
  else line = `At the connection point: grid strength ${before} → ${after} with ${units}.`
  if (reachable === false) line += ' Storage alone cannot make every bus strong enough: a detailed grid study decides.'
  return line
}

/** "bus A", "buses A, B and C". */
function busList(buses: string[]): string {
  if (buses.length === 1) return `bus ${buses[0]}`
  return `buses ${buses.slice(0, -1).join(', ')} and ${buses[buses.length - 1]}`
}

const CUT_OFF_SHOWN = 5
/** The buses that an outage cuts off from the grid, one sentence each (UX (68)). Null without one; past five buses the rest are counted, and the ledger names them all. */
export function cutOffWords(cutOff: ControlStrategyState['cut_off']): string | null {
  if (!cutOff.length) return null
  const said = cutOff.slice(0, CUT_OFF_SHOWN).map(({ bus, outages }) => {
    const names = outages.length > 1 ? `${outages.slice(0, -1).join(', ')} or ${outages[outages.length - 1]}` : outages[0]
    return `The outage of ${names} cuts bus ${bus} off from the grid`
  })
  const more = cutOff.length - said.length
  const rest = more ? `, and ${more} more ${more === 1 ? 'bus is' : 'buses are'} cut off by an outage` : ''
  return `${said.join('. ')}${rest}.`
}

/** What the island check of the last run says about that loss: the server's own reason
 *  (services/control_strategy_loss.py). */
export function lossWords(loss: ControlStrategyState['loss'], guided = false): string {
  const reason = loss ? loss.reason : 'This loss is not judged.'
  return guided ? guidedAction(reason) : reason
}

/** Beside a proposal that changes settings: the ones in use are known to fail (UX (68)). */
export const inUseFailsWords = (cause: LossVerdict['cause']): string =>
  `With the settings in use now, the island screening fails${cause === 'fails_part'
    ? '. It checks the whole site; this loss cuts off only a part of it.' : ' for this loss.'}`
/** Under the values from before an apply. */
export const GO_BACK = 'To go back, enter them in the Controls block of the unit, then run the campus study again.'

const BEFORE_WORDS = { passes: 'Before, it passed.', fails: 'Before, it failed too.', not_judged: 'Before, it was not judged.' }
/** The study after an apply fails this loss (UX (68)). */
export function appliedWords(applied: NonNullable<ControlStrategyState['applied']>): string {
  const day = applied.at === null ? '' :
    ` on ${new Date(applied.at * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}`
  const before = applied.before ? ` ${BEFORE_WORDS[applied.before.verdict]}` : ''
  return `The island screening fails with the settings applied${day}.${before} The values before were:`
}

/** Why the last run has no grid-strength result, by the server's `cause`: its `NO_STRENGTH` sentences
 *  (services/control_strategy.py; a parity test holds the two together). */
export const NO_STRENGTH_WORDS: Record<NonNullable<ControlStrategyState['cause']>, string> = {
  no_connection: 'Does not apply: this project has no connection to the grid, so there is no grid strength to base this control on.',
  unmarked_connection: 'Not yet available: no bus is marked as the point of connection to the grid. Mark it, then run the campus study.',
  open_connection: 'Does not apply: the connection to the grid is normally open, so there is no grid strength to base this control on.',
  no_converter: 'Nothing to propose: the campus file has no converter.',
  failed: 'Not available: the grid-strength study failed in the last campus run. The reason is in the grid readiness list.',
  no_results: 'Not yet available: the last campus run has no grid-strength results. Run the campus study again.',
}
/** Guided names the action as its button does (RunGridChecks). */
export const guidedAction = (words: string) => words.replace(/([Rr])un the campus study again\.$/, '$1un the grid checks again.')
/** The words of the failed sentence that link to the scorecard, which has the study's own message. */
export const READINESS_LIST = 'grid readiness list'
/** The refusal of a campus file, run or strength record that cannot be read, and its sentence. */
export const UNREADABLE_KIND = 'control_strategy_input_unreadable'
export const UNREADABLE_WORDS = 'Not available: the campus file or the results of the last campus run cannot be read. Run the campus study again.'
const NO_RECORD = 'Not yet available: the last campus run kept no record of its inputs. Run the campus study again.'
const NOT_SHOWN = 'Not available: the state of this proposal could not be read.'

/** The one sentence a non-ready state shows: the precondition or the next action (UX (aa), (ag)). */
export function controlStrategyStateWords(
  s: Pick<ControlStrategyState, 'state' | 'missing' | 'cause' | 'not_judged'>, guided = false,
): string | null {
  switch (s.state) {
    case 'not_run': return s.cause && s.cause in NO_STRENGTH_WORDS ? NO_STRENGTH_WORDS[s.cause] : 'Not yet available: run the campus study first.'
    case 'stale': return 'Out of date: the inputs changed after the last run. Run again to see the figures.'
    case 'unknown':
      return guided ? guidedAction(NO_RECORD) : NO_RECORD
    case 'not_evaluated':
      if (!s.cause || !(s.cause in NO_STRENGTH_WORDS)) return NOT_SHOWN
      return guided ? guidedAction(NO_STRENGTH_WORDS[s.cause]) : NO_STRENGTH_WORDS[s.cause]
    case 'incomplete':
      if (s.not_judged) return `Not judged: ${s.not_judged}`
      return s.missing.length
        ? `Not yet available: the grid-strength study gave no fault level at ${busList(s.missing)}, so their control cannot be proposed.`
        : 'Not yet available: the grid-strength study left some buses without a fault level, so their control cannot be proposed.'
    case 'ready': return null
    // a state this page does not know: never blank, never "run the study first"
    default: return NOT_SHOWN
  }
}

/** The unit's row in a proposal, matched by its project element name (or its campus id when the server sends none). */
export function rowForUnit(prop: ControlStrategyState | undefined, name: string): ControlStrategyRow | null {
  if (!prop || prop.state !== 'ready') return null
  return prop.rows.find(r => (r.pypsa_name ?? r.unit) === name) ?? null
}
