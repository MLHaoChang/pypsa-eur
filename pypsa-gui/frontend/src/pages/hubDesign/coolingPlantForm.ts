/** The cooling plant's words, defaults and patch rules (DC 13 S2b; UX 43 points 3–5). The
 *  plant is stored as `dc_load.cooling` (`CoolingPlantSpec`): only the fields stated are kept,
 *  the rest take the defaults below, marked assumed. Saving sends the whole block (the server
 *  replaces it), or null to turn the plant off. */
import type { CoolingPlantPeriod, CoolingPlantSpec } from '../../api/campusElectrical'
import { ownerWord } from '../../catalogue/fieldWords'

/** The catalogue's word for a plant field (scope `dc_cooling`, UX 43 point 3). */
const word = (f: keyof CoolingPlantSpec): string => ownerWord(f, 'dc_cooling') ?? f

export type CoolingField = Exclude<keyof CoolingPlantSpec, 'type'>
export type CoolingMode = 'off' | 'dry' | 'evaporative'

/** The block's and the section-4 link's words. */
export const COOLING_TITLE = 'Cooling plant'
export const COOLING_TYPE_FIELD = word('type')
export const STORAGE_FIELD = 'Chilled-water storage'
export const COOLING_MODE_OPTIONS: [CoolingMode, string][] = [
  ['off', 'Off'], ['dry', 'Dry coolers'], ['evaporative', 'Evaporative (uses water)'],
]
export const STORAGE_OPTIONS: ['off' | 'on', string][] = [['off', 'Off'], ['on', 'On']]
export const AUTO_SIZED = 'Auto-sized'
export const PUE_SET_BY_PLANT = 'Set by the cooling plant in Assets & sizing'
export const COOLING_MODE_HINT: Record<CoolingMode, string> = {
  off: 'Cooling follows PUE at design: the facility load less the critical share.',
  dry: 'Chillers with free cooling below a temperature; cooling comes from the plant and PUE becomes a result. No water.',
  evaporative: 'Chillers with evaporative heat rejection: less electricity in hot hours, more water. PUE and water use become results.',
}

/** Each number field's label (the catalogue's) and unit (no subscript-style units, UX 43 point 3). */
export const COOLING_FIELD: Record<CoolingField, { label: string; unit: string }> = {
  chiller_mw_th: { label: word('chiller_mw_th'), unit: 'MW (thermal)' },
  cop_design: { label: word('cop_design'), unit: '' },
  cop_design_temp_c: { label: word('cop_design_temp_c'), unit: '°C' },
  cop_slope_per_k: { label: word('cop_slope_per_k'), unit: 'per °C' },
  cop_min: { label: word('cop_min'), unit: '' },
  free_cooling_below_c: { label: word('free_cooling_below_c'), unit: '°C' },
  free_cooling_fan_mw_e_per_mw_th: { label: word('free_cooling_fan_mw_e_per_mw_th'), unit: 'MW per MW of cooling' },
  storage_mwh_th: { label: word('storage_mwh_th'), unit: 'MWh (thermal)' },
  storage_loss_per_h: { label: word('storage_loss_per_h'), unit: '% per hour' },
  water_l_per_mwh_th: { label: word('water_l_per_mwh_th'), unit: 'litres per MWh (thermal)' },
  wet_bulb_depression_k: { label: word('wet_bulb_depression_k'), unit: '°C' },
  water_price_eur_per_m3: { label: word('water_price_eur_per_m3'), unit: '€/m³' },
}

/** The server's defaults (`CoolingPlantSpec`), shown with the assumed chip until stated. */
export const COOLING_DEFAULTS: Required<Omit<CoolingPlantSpec, 'chiller_mw_th'>> & { chiller_mw_th: null } = {
  type: 'dry', chiller_mw_th: null, cop_design: 5, cop_design_temp_c: 25, cop_slope_per_k: 0.12, cop_min: 2,
  free_cooling_below_c: 12, free_cooling_fan_mw_e_per_mw_th: 0.04, storage_mwh_th: 0, storage_loss_per_h: 0.005,
  water_l_per_mwh_th: 1800, wet_bulb_depression_k: 8, water_price_eur_per_m3: 2,
}

/** Storage size when it is first turned on in Guided (MWh thermal), stated, so not assumed. */
export const STORAGE_ON_DEFAULT_MWH = 20

/** Guided's fields; Expert shows every field, those for water only on an evaporative plant. */
export const GUIDED_FIELDS: CoolingField[] = ['storage_mwh_th']
const WATER_FIELDS: CoolingField[] = ['water_l_per_mwh_th', 'wet_bulb_depression_k', 'water_price_eur_per_m3']
export function expertFields(spec: CoolingPlantSpec): CoolingField[] {
  const all = Object.keys(COOLING_FIELD) as CoolingField[]
  return all.filter(f => (WATER_FIELDS.includes(f) ? spec.type === 'evaporative' : true)
    && (f === 'storage_loss_per_h' ? (spec.storage_mwh_th ?? 0) > 0 : true))
}

export const modeOf = (spec: CoolingPlantSpec | null | undefined): CoolingMode =>
  spec ? (spec.type ?? COOLING_DEFAULTS.type) : 'off'

/** A field's value as the field shows it: the stated value, else the default. Storage loss is a
 *  share per hour, shown in %. A blank chiller reads "Auto-sized", never 0. */
export function shown(spec: CoolingPlantSpec, f: CoolingField): string {
  const v = spec[f] ?? COOLING_DEFAULTS[f]
  if (v == null) return ''
  return f === 'storage_loss_per_h' ? String(Math.round(v * 1e6) / 1e4) : String(v)
}

/** The stored value for a typed text, or an error in the field's words (UX 43 point 6). */
export function parseField(f: CoolingField, text: string): { value: number | null } | { error: string } {
  const label = COOLING_FIELD[f].label
  const t = text.trim()
  if (t === '') {
    if (f === 'chiller_mw_th') return { value: null }
    return { error: `${label}: enter a number.` }
  }
  const n = Number(t)
  if (!Number.isFinite(n)) return { error: `${label}: enter a number.` }
  const above0 = ['chiller_mw_th', 'cop_design', 'cop_min', 'free_cooling_fan_mw_e_per_mw_th'] as CoolingField[]
  if (above0.includes(f) && !(n > 0)) return { error: `${label}: enter a value above 0.` }
  if (f === 'storage_loss_per_h') {
    if (!(n >= 0 && n < 100)) return { error: `${label}: enter 0 or more, below 100 %.` }
    return { value: Math.round(n * 1e4) / 1e6 }
  }
  const atLeast0 = ['cop_slope_per_k', 'storage_mwh_th', 'water_l_per_mwh_th', 'wet_bulb_depression_k',
    'water_price_eur_per_m3'] as CoolingField[]
  if (atLeast0.includes(f) && !(n >= 0)) return { error: `${label}: enter 0 or more.` }
  return { value: n }
}

/** The fields still at their default: the ones the stored block leaves out. A blank chiller
 *  size is auto-sized, so it is assumed too. */
export const isAssumed = (spec: CoolingPlantSpec, f: CoolingField | 'type'): boolean => spec[f] == null

/** Whether a typed value changes the block: a stated field that differs, or an unstated one set to
 *  something other than its default (typing the default back keeps it assumed). */
export function changes(spec: CoolingPlantSpec, f: CoolingField, value: number | null): boolean {
  const stated = spec[f]
  if (stated == null) return value != null && value !== COOLING_DEFAULTS[f]
  return value !== stated
}

/** The whole block after one change (the server replaces the block, so every stated field goes). */
export function withField(spec: CoolingPlantSpec, f: keyof CoolingPlantSpec, value: unknown): CoolingPlantSpec {
  const out: CoolingPlantSpec = { ...spec }
  if (value == null) delete out[f]
  else (out as Record<string, unknown>)[f] = value
  return out
}

/** Map a refusal's field (`dc_load.cooling.cop_min`, `cooling.cop_min`) to its label. */
export function coolingRefusal(field: string | undefined, text: string): string {
  const key = field?.replace(/^dc_load\./, '').replace(/^phases\[\d+\]\./, '').replace(/^cooling\.?/, '')
  const label = key && key in COOLING_FIELD ? COOLING_FIELD[key as CoolingField].label
    : key === 'type' ? COOLING_TYPE_FIELD : COOLING_TITLE
  const words = text.replace(/^(dc_load\.)?[\w.[\]]+:\s*/, '')
  return words.startsWith(label) ? words : `${label}: ${words}`
}

/** The results' figures (UX 43 point 5). */
export const fmtPue = (v: number | null): string => (v == null ? '–' : v.toFixed(2))
export const fmtWue = (v: number | null): string => (v == null ? '–' : v.toFixed(2))
export const fmtWater = (m3: number): string => Math.round(m3).toLocaleString('en')

/** Whether a period shows its water tiles: an evaporative plant that models water. Never a 0
 *  that reads as measured on a dry plant. */
export const showsWater = (p: CoolingPlantPeriod): boolean => p.type === 'evaporative' && p.water_modelled

/** Before a solve: names the run the Out of date button starts (`OUT_OF_DATE_ACTION`), per mode (UX 45). */
export const runFirst = (action: string): string => `${action} to see PUE and water use`
export const ESTIMATE_LINE = 'Estimate before the solve: storage not yet dispatched'
export const FROM_LAST_SOLVE = 'From the last solve'
