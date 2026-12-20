/** Words and figures for the step-2 load card (study-chain 09). Public grid-code and generic engineering terms only. */
import { ownerWord } from '../../catalogue/fieldWords'
import type { DcHiresSettings, DcLoadSmoothing, SmoothingRequirement, TorsionalRow } from '../../api/campusElectrical'
import { MIX_FIELDS, MIX_SPEC_KEY, UTILISATION_OPTIONS, type DcUtilisation } from './dcLoadForm'

export type CurrentSmoothing = Extract<DcLoadSmoothing, { state: 'current' }>

export const LOAD_TITLE = 'How the load moves'
export const NEXT_LABEL = 'Next: Time base ›'
export const NOT_RUN_REASON = 'The load profile has not been generated yet. Generate it to see how the load moves.'
/** Rule ag: the line names the remedy, and its button uses the same verb ("Run again"). */
export const STALE_REASON = 'Out of date: the inputs changed after the last run. Run again to see the figures.'
export const RAMP_UNKNOWN_REASON =
  'Out of date: the connection ramp limit cannot be read, so the last run cannot be checked against it.'
export const RAMP_LINK = 'Set the connection ramp limit in Connection ›'
/** Generate's refusal when the ramp limit (the study basis's) cannot be read: its message says why (DC 40c R3). */
export const RAMP_UNREADABLE_KIND = 'ramp_limit_unreadable'
export const GENERATE_LABEL = 'Generate the load profile'
export const RUN_AGAIN_LABEL = 'Run again'
export const GENERATE_AGAIN_LABEL = 'Generate again'
export const GENERATING_LABEL = 'Generating…'
export const GENERATING_STATUS = 'Generating the load profile. This can take a minute.'
export const WORKLOAD_TITLE = 'Workload mix'

/** Generate's refusals, one fixed sentence per `error_kind` (never the engine's text, UX). */
export const RUN_REFUSALS: Record<string, string> = {
  smoothing_ramp_unknown: 'Set the connection ramp limit in Connection, then generate the load profile.',
  smoothing_no_scheduled_bess: 'Add a load-side battery to smooth the load, then generate the load profile.',
  dc_load_spec_missing: 'This project has no data-centre load to generate.',
  load_profile_run_in_progress: 'The load profile is already being generated. Wait for it to finish.',
  study_running: 'A study is running. Generate the load profile once it has finished.',
  dc_hires_settings_stored_invalid: 'The stored load profile settings are no longer valid.',
  load_profile_unbuildable: 'The load profile cannot be made from these settings.',
  load_profile_store_failed: 'The load profile could not be saved. Try again.',
}
/** The two refusals whose remedy is the settings form: Expert names it below, Guided links to it. */
export const SETTINGS_REMEDY_KINDS = new Set(['dc_hires_settings_stored_invalid', 'load_profile_unbuildable'])
export const REMEDY_EXPERT = ' Change them below and generate again.'
export const REMEDY_GUIDED = ' Change them in Expert, then generate again.'
export const SETTINGS_LINK = 'Load profile settings (Expert) ›'
export const RUN_REFUSAL_OTHER = 'The load profile could not be generated. Try again.'
/** The refusals that hold for a while: the button stays disabled meanwhile (rule 106). */
export const RUN_WAIT_KINDS = new Set(['load_profile_run_in_progress', 'study_running'])
export const UNAVAILABLE_REASON = 'The load profile could not be read. Try again in a moment.'
export const DOWNLOAD_SERIES = 'Download the load series (.csv)'
export const DOWNLOAD_SCHEDULE = 'Download the BESS schedule (.csv)'
export const SIGN_NOTE = 'BESS power above zero discharges into the load. Below zero, the battery charges.'
export const IDLE_NOTE = 'Outside the windows the battery is not simulated, so it is taken as idle and moves no energy.'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "Peak hour · 18 Jul 15:00": the window's event and its hour, never an id or index. */
export function windowLabel(w: { event: string; snapshot: string }): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(w.snapshot)
  const event = w.event ? w.event.charAt(0).toUpperCase() + w.event.slice(1) : 'Window'
  if (!m) return event
  return `${event} · ${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[4]}:${m[5]}`
}

const num = (v: number | null | undefined, digits: number) =>
  v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 })

/** "20–80 %": a state-of-charge band in per cent of the nameplate. */
export function socBandText(band: readonly [number, number]): string {
  return `${num(band[0] * 100, 0)}–${num(band[1] * 100, 0)} %`
}

/** A requirement row as the card writes it: figure and unit apart (the figure sits right-aligned in mono). */
export function rowFigure(r: SmoothingRequirement): { value: string; unit: string } {
  switch (r.id) {
    case 'c_rate': return { value: num(r.value, 2), unit: 'C' }
    case 'soc_min_pu': case 'soc_max_pu': case 'soc_setpoint_pu':
      return { value: num(r.value == null ? null : r.value * 100, 0), unit: '%' }
    case 'equivalent_cycles_per_year': return { value: num(r.value, 0), unit: 'cycles/yr' }
    default: return { value: num(r.value, 2), unit: r.unit }
  }
}

/** The rows Guided shows; Expert lists every row the run holds. */
export const GUIDED_ROWS = [
  'power_mw', 'energy_mwh', 'c_rate', 'equivalent_cycles_per_year', 'max_poc_ramp_mw_per_min',
] as const

/** The basis sentences the engine writes as formulas, in words. */
const BASIS: Record<string, string> = {
  c_rate: 'battery power divided by its nameplate energy',
  nameplate_mwh: 'usable energy divided by the state-of-charge band',
}
export const basisText = (r: SmoothingRequirement) => BASIS[r.id] ?? r.note

const FILTER_WORDS: Record<string, string> = { lowpass: 'Low-pass', band: 'Band-pass' }

export const isAssumedSource = (source: string) => source.toLowerCase().startsWith('assumed')

/** A controller setting's name: the one word list the read-only table and the settings form both use. */
export const smoothingLabel = (key: string): string =>
  key === 'torsional_shaping' ? 'Shape the load around shaft-oscillation bands' : SETTING_LABELS[key] ?? ownerWord(key, 'StorageUnit') ?? key

/** The settings Expert lists, in the order the run's controller reads them. */
export const SETTING_LABELS: Record<string, string | null> = {
  filter: 'Filter', cutoff_hz: 'Filter cut-off (Hz)', band_low_hz: 'Band low edge (Hz)',
  band_high_hz: 'Band high edge (Hz)', recovery_s: 'SOC recovery time (s)',
  // The unit's own terms take the catalogue's name for them (null: read from the catalogue).
  efficiency_store: null, efficiency_dispatch: null,
  soc_min_pu: 'SOC minimum (p.u.)', soc_max_pu: 'SOC maximum (p.u.)',
}


export function settingRows(run: CurrentSmoothing): { key: string; label: string; value: string }[] {
  const out = Object.keys(SETTING_LABELS).map(key => {
    const label = smoothingLabel(key)
    const v = run.settings[key]
    return { key, label, value: v == null ? 'from the unit' : typeof v === 'number' ? num(v, 4) : (FILTER_WORDS[String(v)] ?? String(v)) }
  })
  for (const [key, v] of Object.entries(run.load_settings ?? {})) {
    if (v == null || typeof v === 'object') continue
    const words = key.replace(/_/g, ' ')
    out.push({ key: `hires_${key}`, label: LOAD_FIELD_LABELS[key] ?? words.charAt(0).toUpperCase() + words.slice(1),
      value: typeof v === 'number' ? num(v, 4) : String(v) })
  }
  out.push({ key: 'ramp', label: 'Connection ramp limit (MW/min)', value: num(run.ramp_as_run, 3) })
  return out
}

/** The spec's workload, read only: its kind, then each mix input the kind uses, in the DC load form's words. */
export function workloadRows(w: DcHiresSettings['workload']): { label: string; value: string }[] {
  if (!w) return []
  const kind = w.utilisation as DcUtilisation
  const out = [{ label: 'Workload', value: UTILISATION_OPTIONS.find(([k]) => k === kind)?.[1] ?? w.utilisation }]
  for (const [key, label] of MIX_FIELDS[kind] ?? []) {
    const v = w.workload_mix?.[MIX_SPEC_KEY[key]]
    if (v == null) continue
    out.push({ label, value: key === 'peakHour' ? `${String(v).padStart(2, '0')}:00` : `${num(v * 100, 0)} %` })
  }
  return out
}

export const SETTINGS_TITLE = 'Load profile settings'
export const SETTINGS_HINT = 'The sub-second load and the controller the battery runs. Saving marks the stored run out of date.'
export const SETTINGS_SAVE = 'Save settings'
export const SETTINGS_SAVING = 'Saving…'
export const SETTINGS_RESET = 'Reset to defaults'
export const SETTINGS_RELOAD = 'Reload'
export const SETTINGS_SAVED = 'Saved. Run again to see the figures.'
export const SETTINGS_SEED_ASSUMED = 'Seed 1'
export const RUN_SETTINGS_TITLE = 'Settings used in the last run'
export const SETTINGS_UNSAVED = 'Unsaved changes: save to use them.'
export const FIELD_BOUNDS_REASON = (b: string) => b ? `Must be ${b}.` : 'Enter a number.'
export const SETTINGS_ASSUMED_NOTE = 'Nothing is stored yet: the settings below are the defaults, with seed 1 assumed. Saving stores them.'
export const SETTINGS_INVALID_NOTE = 'The stored settings are no longer valid. They are shown as stored. Fix the marked fields and save.'
export const SETTINGS_UNREADABLE = 'The load profile settings could not be read. Try again in a moment.'
export const SETTINGS_NOT_STORED = 'Not stored: default'
export const FROM_THE_UNIT = 'from the unit'

/** Save's refusals, one fixed sentence per `error_kind` (never the server's text). `field` names the 422's field. */
export const SAVE_REFUSALS: Record<string, string> = {
  dc_hires_settings_changed: 'The settings changed elsewhere. Reloading drops your edits.',
  dc_hires_settings_busy: 'The project settings are being saved. Try again in a moment.',
  dc_load_spec_missing: 'This project has no data-centre load to set.',
  study_running: 'A study is running. Save the settings once it has finished.',
}
export const SAVE_REFUSAL_OTHER = 'The settings could not be saved. Try again.'
export const SAVE_INVALID_FIELD = (label: string) => `${label} is not valid. Change it and save again.`
export const SAVE_INVALID_OTHER = 'These settings are not valid together. Change them and save again.'

/** Field labels of the form: the 06 load terms, then the 07 controller terms (rows `settingRows` also uses). */
export const LOAD_FIELD_LABELS: Record<string, string> = {
  seed: 'Seed', resolution_s: 'Resolution (s)', n_windows: 'Number of windows', window_s: 'Window length (s)',
  cooling_time_constant_s: 'Cooling lag (s)', aux_share: 'Auxiliary share of overhead',
  burst_rate_per_s: 'Burst rate (per s)', burst_share: 'Burst size (share of IT load)', burst_mean_s: 'Burst length (s)',
  noise_share: 'Noise (share of IT load)', noise_corr_s: 'Noise correlation time (s)',
}
export const FILTER_OPTION_WORDS = FILTER_WORDS

// -- shaft oscillation (torsional bands, DC study-chain 08) --------------------------------------------------------

export const TORSIONAL_TITLE = 'Shaft oscillation'
export const TORSIONAL_HINT = 'Each band is a frequency range where load swings could excite a generator shaft. The battery takes that content so the connection point stays within the limit.'
export const SHAPING_TOGGLE_HINT = 'When on, the battery also takes the load content inside the grid study\'s shaft-oscillation bands.'
export const TORSIONAL_STATE_WORDS: Record<TorsionalRow['state'], string> = {
  pass: 'Within limit', pass_shaped: 'Within limit after shaping', fail: 'Over limit',
  emt: 'Needs a detailed (EMT) study', not_evaluated: 'Not checked',
}
export const TORSIONAL_ASSUMED_WORDS: Record<string, string> = { eps: 'oscillation tolerance', clearance: 'frequency clearance' }

/** Guided's one line under the requirement rows, from the same rows Expert's table lists. Nothing without bands.
 *  Never a green claim over a band that fails or was not checked. */
export function torsionalLine(rows: TorsionalRow[] | undefined): string | null {
  if (!rows || rows.length === 0) return null
  const assumed = rows.some(r => (r.assumed ?? []).length > 0) ? ' Some limits rest on assumed values.' : ''
  if (rows.some(r => r.state === 'fail'))
    return `A shaft-oscillation limit is still exceeded after shaping. Add battery power or smooth the load profile further, then run again.${assumed}`
  if (rows.some(r => r.state === 'emt' || r.state === 'not_evaluated'))
    return `Not every shaft-oscillation band could be checked. A detailed (EMT) study or a finer load profile is needed for the rest.${assumed}`
  if (rows.some(r => r.state === 'pass_shaped')) return `Shaped to avoid shaft oscillation in every checked band.${assumed}`
  return `Every shaft-oscillation band is within its limit without shaping.${assumed}`
}

/** The band cell under the "Band (Hz)" header: no unit repeated. "9.5 (8.5 to 10.5)", or "8.5 to 10.5" with no mode. */
export function torsionalBandText(r: TorsionalRow): string {
  const band = `${num(r.f_lo_hz, 3)} to ${num(r.f_hi_hz, 3)}`
  return r.mode_hz == null ? band : `${num(r.mode_hz, 3)} (${band})`
}
