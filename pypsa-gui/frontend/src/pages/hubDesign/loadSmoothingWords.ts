/** Words and figures for the step-2 load card (study-chain 09). Public grid-code and generic engineering terms only. */
import type { DcLoadSmoothing, SmoothingRequirement } from '../../api/campusElectrical'

export type CurrentSmoothing = Extract<DcLoadSmoothing, { state: 'current' }>

export const LOAD_TITLE = 'How the load moves'
export const NEXT_LABEL = 'Next: Time base ›'
export const NOT_RUN_REASON =
  'The load profile has not been generated yet. It is generated from the load settings; the Generate button comes with the settings form.'
export const STALE_REASON = 'Out of date: the inputs changed after the last run. Run again to see the figures.'
export const RAMP_UNKNOWN_REASON =
  'Out of date: the connection ramp limit cannot be read, so the last run cannot be checked against it. Set the connection ramp, then run again.'
export const UNAVAILABLE_REASON = 'The load profile could not be read. Open the project and try again.'
export const DOWNLOAD_SERIES = 'Download the load series (.csv)'
export const DOWNLOAD_SCHEDULE = 'Download the BESS schedule (.csv)'
export const SIGN_NOTE = 'BESS power: positive = it discharges into the load, negative = it charges.'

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
    default: return { value: num(r.value, r.id === 'equivalent_cycles_per_year' ? 0 : 2), unit: r.unit }
  }
}

/** The rows Guided shows; Expert lists every row the run holds. */
export const GUIDED_ROWS = [
  'power_mw', 'energy_mwh', 'c_rate', 'equivalent_cycles_per_year', 'max_poc_ramp_mw_per_min',
] as const

export const isAssumedSource = (source: string) => source.toLowerCase().startsWith('assumed')

/** The settings Expert lists, in the order the run's controller reads them. */
export const SETTING_LABELS: Record<string, string> = {
  filter: 'Filter', cutoff_hz: 'Filter cut-off (Hz)', band_low_hz: 'Band low edge (Hz)',
  band_high_hz: 'Band high edge (Hz)', recovery_s: 'SOC recovery time (s)',
  efficiency_store: 'Charge efficiency', efficiency_dispatch: 'Discharge efficiency',
  soc_min_pu: 'SOC minimum (p.u.)', soc_max_pu: 'SOC maximum (p.u.)',
}

const HIRES_LABELS: Record<string, string> = {
  seed: 'Seed', resolution_s: 'Resolution (s)', n_windows: 'Number of windows', window_s: 'Window length (s)',
}

export function settingRows(run: CurrentSmoothing): { key: string; label: string; value: string }[] {
  const out = Object.entries(SETTING_LABELS).map(([key, label]) => {
    const v = run.settings[key]
    return { key, label, value: v == null ? 'from the unit' : typeof v === 'number' ? num(v, 4) : String(v) }
  })
  for (const [key, v] of Object.entries(run.load_settings ?? {})) {
    if (v == null || typeof v === 'object') continue
    const words = key.replace(/_/g, ' ')
    out.push({ key: `hires_${key}`, label: HIRES_LABELS[key] ?? words.charAt(0).toUpperCase() + words.slice(1),
      value: typeof v === 'number' ? num(v, 4) : String(v) })
  }
  out.push({ key: 'ramp', label: 'Connection ramp limit (MW/min)', value: num(run.ramp_as_run, 3) })
  return out
}
