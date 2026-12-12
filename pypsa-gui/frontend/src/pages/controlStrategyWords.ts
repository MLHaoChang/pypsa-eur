// The control-strategy proposal (DC 12) in plain words: one builder shared by the
// Grid-forming tab's section and the asset form's Controls block, so the two say the
// same thing about a unit (UX rule: one cause sentence per reason, pinned by a test).
// No engine terms here: the strength is "grid strength", the modes are words.
import type { ControlStrategyPoc, ControlStrategyRow, ControlStrategyState } from '../api/campusElectrical'
import { controlModeLabel } from '../plainNames'

export const CONTROL_STRATEGY_KEY = (name: string) => ['campusElectrical', 'controlStrategy', name] as const

/** The fixed screening line both modes show. */
export const SCREENING_LINE = 'Screening only: confirm it in a detailed grid study.'
/** Expert's extra screening line, naming the study kind. */
export const SCREENING_LINE_EXPERT = 'Screening only: confirm it in an EMT/RMS study.'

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

/** The band at the unit's bus, with "(near the edge)" when the value sits just above a band edge. */
function bandAt(row: ControlStrategyRow): string {
  const band = BAND_WORDS[row.band] ?? row.band.replace(/_/g, ' ')
  return `the grid is ${band} at its bus${row.near_edge ? ' (near the edge)' : ''}`
}

/** What the proposal says about one unit, without its name: "grid-forming (droop): grid strength
 *  at its bus 2.4 → 3.4 with it." The panel prefixes the unit's name; the Controls block "Proposed: ". */
export function controlStrategyWords(row: ControlStrategyRow, escrEff: Record<string, number | null> = {}): string {
  const mode = modeWords(row.mode)
  if (row.mode === 'load') return `${mode}: not screened here.`
  if (isGfm(row.mode)) {
    const before = strengthText(row.escr_worst)
    const after = strengthText(escrEff[row.bus])
    if (before && after && before !== after) return `${mode}: grid strength at its bus ${before} → ${after} with it.`
    return `${mode}: ${bandAt(row)}.`
  }
  const tail = row.band === 'very_weak' ? ' A detailed grid study must confirm it before it connects.'
    : row.band === 'strong' ? '' : ' The vendor confirms the control tuning.'
  return `${mode}: ${bandAt(row)}.${tail}`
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

/** The one sentence a non-ready state shows: the precondition or the next action (UX (aa), (ag)). */
export function controlStrategyStateWords(s: Pick<ControlStrategyState, 'state' | 'missing'>): string | null {
  switch (s.state) {
    case 'not_run': return 'Not yet available: run the campus study first.'
    case 'stale': return 'Out of date: the inputs changed after the last run. Run again to see the figures.'
    case 'unknown':
      return 'Not yet available: the last campus run kept no record of its inputs, so run the campus study again.'
    case 'incomplete':
      return s.missing.length
        ? `Not yet available: the grid-strength study gave no fault level at ${busList(s.missing)}, so their control cannot be proposed.`
        : 'Not yet available: the grid-strength study left some buses without a fault level, so their control cannot be proposed.'
    default: return null
  }
}

/** The unit's row in a proposal, matched by its project element name (or its campus id when the server sends none). */
export function rowForUnit(prop: ControlStrategyState | undefined, name: string): ControlStrategyRow | null {
  if (!prop || prop.state !== 'ready') return null
  return prop.rows.find(r => (r.pypsa_name ?? r.unit) === name) ?? null
}
