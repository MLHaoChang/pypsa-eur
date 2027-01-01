// The words of the Data centre card (DC COH 05), one map for the card, the Properties drawer and the
// refusals. A test holds each label equal to the label GET .../dc-load returns, so the screen and the
// server's own refusals ("Workload: …") open with the same name.
import type { CriticalBusMove } from '../../api/campusElectrical'
import { DC_FIELD_LABEL, UTILISATION_OPTIONS, type DcUtilisation } from './dcLoadForm'

export type DcCardKey =
  | 'phases' | 'utilisation' | 'workload_mix' | 'critical_share' | 'pue_at_design'
  | 'ambient_annual_mean_c' | 'ambient_seasonal_amplitude_k' | 'ambient_diurnal_amplitude_k'

export const DC_CARD_WORDS: Record<DcCardKey, { label: string; unit: string | null }> = {
  phases: { label: DC_FIELD_LABEL.it_load, unit: 'MW' },
  utilisation: { label: 'Workload', unit: null },
  workload_mix: { label: 'Workload mix', unit: null },
  critical_share: { label: 'Critical share', unit: '%' },
  pue_at_design: { label: DC_FIELD_LABEL.pue, unit: null },
  ambient_annual_mean_c: { label: 'Ambient mean', unit: '°C' },
  ambient_seasonal_amplitude_k: { label: 'Ambient seasonal swing', unit: 'K' },
  ambient_diurnal_amplitude_k: { label: 'Ambient daily swing', unit: 'K' },
}

export const DC_CARD_TITLE = 'Data centre'
export const COOLING_LABEL = 'Cooling'
export const COOLING_FROM_PUE = 'from PUE: the facility load less the critical share, so it follows the two values above'
export const COOLING_FROM_PLANT = 'from the cooling plant'
/** The percentage is rounded up, so typing it is accepted. What the critical share does (E6-04): empty, typed, or with the cooling plant on. */
export const CRITICAL_SHARE_HELP = {
  follows: (percent: number) => `Empty: the critical bus carries the IT load with its losses (${Math.ceil(percent * 10 - 1e-6) / 10} % of the facility load at the design PUE).`,
  cleared: 'Empty: the critical bus will carry the IT load with its losses.',
  typed: 'Leave it empty to carry the IT load with its losses at any PUE.',
  plant: 'Not used while the cooling plant is on.',
}
export const CRITICAL_SHARE_FIX = 'Correct now'
/** `short_mw` in words only when it reads as more than 0.0. */
export const criticalBusMoved = (m: CriticalBusMove) =>
  `The critical bus now carries the IT load with its losses: peak ${m.before_mw.toFixed(1)} MW before, ${m.after_mw.toFixed(1)} MW now.${
    m.short_mw >= 0.05 ? ` Before, it was up to ${m.short_mw.toFixed(1)} MW below the IT load.` : ''} Undo restores it.`
export const AMBIENT_LEAD = 'Ambient used for the cooling'
export const AMBIENT_RANGE = {
  ambient_annual_mean_c: [-60, 60], ambient_seasonal_amplitude_k: [0, 40], ambient_diurnal_amplitude_k: [0, 30],
} as const

/** Plain help under the Workload select: what each kind does to the hourly IT load. */
export const WORKLOAD_HELP: Record<DcUtilisation, string> = {
  ai_training: 'Large training jobs hold the IT load close to its rating around the clock.',
  inference: 'Serving traffic: the load follows the day, low at night and highest at the peak hour.',
  mixed: 'A share of steady training load with daytime inference on top.',
  flat: 'One constant share of the IT rating in every hour.',
}
export const WORKLOAD_OPTIONS = UTILISATION_OPTIONS

const RANGE_WORDS = {
  phases: 'a number above 0', critical_share: 'a number above 0 and up to 100', pue_at_design: 'a number from 1 up',
  workload_mix: 'a number from 0 to 1',
  ambient_annual_mean_c: 'a number from -60 to 60', ambient_seasonal_amplitude_k: 'a number from 0 to 40',
  ambient_diurnal_amplitude_k: 'a number from 0 to 30',
} as const
/** One refusal line, opening with the field's label: the one place a range is worded. A cleared field refuses
 *  the same way: there is no "back to the default" (the default is shown as Assumed until you type your own),
 *  except the critical share, where empty follows the IT load. */
export function rangeRefusal(key: keyof typeof RANGE_WORDS, label = DC_CARD_WORDS[key].label): string {
  const unit = DC_CARD_WORDS[key].unit
  return `${label}: enter ${RANGE_WORDS[key]}${unit ? ` (${unit})` : ''}.`
}
export const SOURCE_WORDS = { 'template default': 'template default', site_location: 'from the site location' } as const
export const NOTHING_CHANGED = 'Nothing changed yet.'
export const UNSAVED = 'Unsaved changes: Save keeps them, Discard returns to the stored values.'
