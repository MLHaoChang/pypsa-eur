import type { IslandSource } from '../api/campusElectrical'
import { islandScenarioLabel } from '../plainNames'
// The island requirements in the user's words, shared by the Expert island
// editor (`CampusIslandSection`) and Guided's Island requirements card, so
// both modes name a field the same way (parity test in islandWords.test.ts).
// Scenario words come from plainNames' islandScenarioLabel.

/** The tagged numbers both editors edit, in their order. */
export const ISLAND_REQUIREMENT_LABELS = {
  sustained_h: 'Sustained ride-through (h)',
  bridge_s: 'UPS bridge (s)',
  fuel_autonomy_h: 'Fuel autonomy (h)',
  fuel_tank_mwh: 'Fuel tank on site (MWh)',
  fuel_delivery_h: 'Time until a fuel delivery (h)',
  genset_redundancy_n: 'Genset redundancy (N+k)',
  island_loss_mw: 'Losses of the island (MW)',
  battery_reserve_s: 'Battery must last after an outage (s)',
} as const

/** The numbers that have a rule of their own while they are not set, so an empty field is a choice: what the plan
 *  then uses. The battery's time matters only to a "Seamless" site; the losses also count in the fuel needed. */
export const ISLAND_REQUIREMENT_DEFAULTS: Partial<Record<string, string>> = {
  island_loss_mw: '1 % of the largest load is assumed',
  fuel_tank_mwh: 'the fuel of generators on oil or diesel is not checked',
  fuel_delivery_h: 'a delivery is shown for comparison only, never counted',
  battery_reserve_s: 'the longer of two times is used: until the event settles, or until the slowest genset has '
    + 'started and synchronised',
}

/** MWh of diesel in a m³ at the lower heating value: 36 MJ/l, Directive (EU) 2018/2001, Annex III. The backend's
 *  `fuel_source.DIESEL_MWH_PER_M3`; a parity test compares them. */
export const DIESEL_MWH_PER_M3 = 10

/** A tank typed in m³ of diesel as the MWh the server stores. */
export const dieselMwh = (m3: number) => Number((m3 * DIESEL_MWH_PER_M3).toPrecision(12))

/** The number in a tank field as the other unit shows it; a text that is no number stays as it is. */
export const tankIn = (toM3: boolean, text: string) => {
  const v = Number(text)
  if (text.trim() === '' || !Number.isFinite(v)) return text
  return String(toM3 ? Number((v / DIESEL_MWH_PER_M3).toPrecision(12)) : dieselMwh(v))
}

/** What the conversion says beside the field. */
export const dieselWords = (m3: number) => `${m3} m³ of diesel = ${dieselMwh(m3)} MWh (${DIESEL_MWH_PER_M3} MWh per m³, `
  + 'the lower heating value; the generators’ efficiency has to be on the same basis). Enter only what can be used.'

/** The user's statement about a fuel pipeline, set beside the delivery time (section 5). */
export const PIPELINE_HOLDS_LABEL = 'The fuel pipeline holds during a grid outage'
/** What the statement, or its absence, means for the fuel check. */
export const pipelineHoldsWords = (holds: boolean | undefined) => (holds ? 'yes' : 'no (fuel by pipeline is not checked)')

/** "not set", and what that means for `field` with these scenarios. */
export function notSetWords(field: string, scenarios: readonly string[]): string {
  const rule = ISLAND_REQUIREMENT_DEFAULTS[field]
  if (!rule) return 'not set'
  return field !== 'battery_reserve_s' || scenarios.includes('seamless') ? `not set: ${rule}`
    : `not set (used only for the ${islandScenarioLabel('seamless')} scenario)`
}

/** A backup number's source in words (the card and the read-only lines). Typed on the API's source union,
 *  so a new source without words fails to compile. */
export const ISLAND_SOURCE_WORDS: Record<IslandSource, string> = {
  measured: 'Measured', datasheet: 'Datasheet', assumed: 'Assumed', user: 'Entered by hand',
}

/** The sources of a value in the campus file. `ONLY_THE_APP` can say the last three, so nobody picks them. */
export const CAMPUS_SOURCE_WORDS: Record<IslandSource, string> = { ...ISLAND_SOURCE_WORDS, user: 'Entered in the campus file' }
export const ONLY_THE_APP: Record<string, string> = {
  result: 'Size chosen by the solve', project: 'From the project (entered or imported)', calculated: 'Calculated from assumed values',
}
/** What a draft wrote: a number typed over one of these is the user's own. */
export const WRITTEN_BY_DRAFT = new Set(['assumed', ...Object.keys(ONLY_THE_APP)])

export type IslandRequirementNumber = keyof typeof ISLAND_REQUIREMENT_LABELS

/** The other island requirements the Guided card lists read-only (Expert edits them). */
export const ISLAND_OTHER_REQUIREMENT_LABELS: Record<string, string> = {
  rocof_window_ms: 'Rate-of-change window (ms)',
  gfm_margin: 'Grid-forming margin',
  ride_through_storage: 'Ride-through storage',
  pickup_blocks: 'Pickup blocks',
}

/** A converter's or UPS's control settings in the user's words: the section-5
 *  Controls block's one map (UX 29 condition 1). Every field gridspine's
 *  `control_fields` names has an entry (parity test against the schema in
 *  islandWords.test.ts), so a new field without words fails. */
export interface ControlFieldWords {
  label: string
  unit: string
  /** A curve: pairs, one per line. The hint says what each pair holds. */
  pairs?: string
}

export const CONTROL_FIELD_WORDS: Record<string, ControlFieldWords> = {
  pf_rated: { label: 'Rated power factor', unit: '' },
  cos_phi: { label: 'Fixed power factor', unit: '' },
  cosphi_p_points: { label: 'Power factor by output', unit: '',
    pairs: 'Pairs of output (pu, 0 to 1) and power factor (negative = under-excited), one per line' },
  qu_points: { label: 'Reactive power by voltage', unit: '',
    pairs: 'Pairs of voltage (pu) and reactive power (pu, −1 to 1), one per line' },
  fw_k_mw_per_hz: { label: 'Frequency response gain', unit: 'MW/Hz' },
  fw_deadband_hz: { label: 'Frequency deadband', unit: 'Hz' },
  fw_delay_s: { label: 'Response delay', unit: 's' },
  fw_ramp_mw_per_s: { label: 'Response ramp', unit: 'MW/s' },
  fw_p_limit_mw: { label: 'Response power limit', unit: 'MW' },
  droop_pct: { label: 'Frequency droop', unit: '%' },
  q_droop_pct: { label: 'Voltage droop', unit: '%' },
  tau_f_s: { label: 'Frequency filter time', unit: 's' },
  H_v_s: { label: 'Virtual inertia', unit: 's' },
  i_max_pu: { label: 'Current limit', unit: 'pu' },
  k_gfm_min: { label: 'Minimum grid-forming current', unit: 'pu' },
  walk_in_s: { label: 'Walk-in time', unit: 's' },
  f_window_hz: { label: 'Frequency window', unit: 'Hz' },
}

/** The UPS settings the Controls block edits (gridspine's UPS block, less `it_load`). */
export const UPS_CONTROL_FIELDS = ['walk_in_s', 'f_window_hz'] as const
export const UPS_TRANSFER_LABEL = 'Transfers to its battery on islanding'

/** gridspine's limit wordings (schema/island.py `_SCALAR`), in words: no interval notation (UX 30; parity test
 *  test_island_control_words_parity.py). */
export const LIMIT_WORDS: Record<string, string> = {
  'in (0, 1]': 'above 0 and at most 1',
  'in (0, 100]': 'above 0 and at most 100',
  positive: 'above 0',
  'non-negative': '0 or more',
  'at least 1': '1 or more',
}
