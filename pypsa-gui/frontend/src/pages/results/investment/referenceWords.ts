// Plain words for the shipped cost references. Internal tokens (capacity-basis codes,
// technology ids, parameter keys) never reach the screen; these helpers are the one
// place they are turned into words.
import type { CapacityBasisCode, Confirmation, GridConnection } from '../../../api/libraryReferences'
import { SYMBOL } from '../../../utils/money'

const TECHNOLOGY: Record<string, string> = {
  'onwind': 'Onshore wind',
  'solar-utility': 'Utility-scale PV, fixed tilt',
  'solar-rooftop-commercial': 'Commercial and industrial rooftop PV',
  'electrolysis-aec-100mw': 'Alkaline electrolyser (AEC), 100 MW',
  'electrolysis-pem-100mw': 'PEM electrolyser, 100 MW',
}

export function technologyWords(technology: string): string {
  return TECHNOLOGY[technology] ?? technology.replace(/[-_]/g, ' ')
}

const BASIS: Record<CapacityBasisCode, string> = {
  output_electric: 'per MW electrical output',
  output_electric_ac: 'per MW AC output',
  output_electric_dc: 'per MW DC capacity',
  input_electric: 'per MW electrical input',
  output_product: 'per MW product output',
  storage_energy: 'per MWh stored',
  not_applicable: 'per unit',
}

export function basisWords(code: CapacityBasisCode): string {
  return BASIS[code] ?? 'per MW'
}

/** The class a reference applies to: output-priced to a generator, input-priced to a link. */
export function targetClass(code: CapacityBasisCode): 'Generator' | 'Link' {
  return code === 'input_electric' ? 'Link' : 'Generator'
}

export function gridWords(g: GridConnection): string {
  return g === true ? 'Includes grid connection' : g === false ? 'Excludes grid connection'
    : 'Grid connection not stated'
}

const PARAMETER: Record<string, string> = {
  overnight: 'Investment cost',
  overnight_cost: 'Investment cost',
  fom_share: 'Fixed O&M, share of investment per year',
  fom_cost: 'Fixed O&M per year',
  lifetime: 'Lifetime',
  efficiency: 'Efficiency (lower heating value)',
}

export function parameterWords(key: string): string {
  return PARAMETER[key] ?? key.replace(/_/g, ' ')
}

/** "CC-BY-4.0" → "CC BY 4.0". */
export function licenceWords(licence: string): string {
  return licence.replace(/-/g, ' ')
}

/** The short credit badge, e.g. "DEA · CC BY 4.0". */
export function creditBadge(publisher: string, licence: string): string {
  const short = /danish energy agency/i.test(publisher) ? 'DEA' : publisher
  return `${short} · ${licenceWords(licence)}`
}

const ABBREVIATIONS: Array<[RegExp, string]> = [
  [/\bFOM\b/, 'fixed O&M (FOM)'],
  [/\bVOM\b/, 'variable O&M (VOM)'],
  [/\bLHV\b/, 'lower heating value (LHV)'],
]

/** Source notes with each abbreviation spelled out the first time it appears in the list. */
export function spellOutNotes(notes: string[]): string[] {
  const seen = new Set<string>()
  return notes.map(note => ABBREVIATIONS.reduce((text, [re, words]) => {
    if (seen.has(re.source) || !re.test(text)) return text
    seen.add(re.source)
    return text.replace(re, words)
  }, note))
}

export const CONFIRM_LABELS: Record<Confirmation, string> = {
  dc_ac: 'This plant\u2019s Capacity is its AC rating, not MWp: use the AC-output cost',
  grid_connection: 'Use it, knowing the grid connection may be counted twice',
  money_year: 'Use it as it is, without adjusting for inflation',
}

export function fmtNumber(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v)
  const digits = abs >= 1000 ? 0 : abs >= 1 ? 2 : 4
  return v.toLocaleString(undefined, { maximumFractionDigits: digits })
}

/** `money()`'s symbol-first notation with the figure in full: these values are chosen and written to an
 *  asset, so none is rounded to three figures. */
function euros(v: number): string {
  const body = Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1 ? 2 : 4 })
  return `${v < 0 ? '-' : ''}${SYMBOL.EUR}\u00a0${body}`
}

/** A value and its unit as the screen shows it. Money is in `money()`'s notation ("€ 556/kW"), a
 *  price per MW as the asset form shows it, per kW; a share is a percentage; other units as stated. */
export function quantityWords(value: number | null | undefined, unit: string): string {
  if (value == null) return '—'
  if (unit.startsWith('EUR/')) {
    const perMw = /^EUR\/MW(\/(yr|year))?$/.exec(unit)
    if (!perMw) return `${euros(value)}${unit.slice(3)}`
    return `${euros(value / 1000)}/kW${perMw[1] ? ' per year' : ''}`
  }
  if (unit === 'share/year') return `${fmtNumber(value * 100)} % per year`
  if (unit === 'per unit') return `${fmtNumber(value * 100)} %`
  return `${fmtNumber(value)} ${unit}`
}

/** The money year, on a money value only (a share or a lifetime has none). */
export function priceYearWords(year: number | null | undefined, unit: string): string {
  return year != null && unit.startsWith('EUR') ? ` (${year} prices)` : ''
}

/** A source in words: a workbook cell "Publisher; Sheet!D17" → `Publisher, sheet "Sheet", cell D17`;
 *  a file path after the publisher ("…, inputs/technology_data_for_el_and_dh.xlsx") → "… technology data". */
export function sourceWords(source: string): string {
  const cell = /^(.*?);\s*(.+)!([A-Z]{1,3}\d{1,5})$/.exec(source)
  if (cell) return `${cell[1]}, sheet "${cell[2]}", cell ${cell[3]}`
  const [publisher, rest] = source.split(/,\s*/, 2)
  if (rest && /[\\/]|\.xlsx?$|\.csv$/i.test(rest)) return `${publisher} technology data`
  return source
}

const PRICE_BASIS: Record<string, string> = { real: 'in real terms', nominal: 'in nominal terms' }
const CURRENCY: Record<string, string> = { EUR: 'euros' }

/** "Prices in 2025 euros, in real terms." (no currency code; the basis word is optional). */
export function pricesWords(year: number, currency: string, basis?: string): string {
  const b = basis ? PRICE_BASIS[basis] : undefined
  return `Prices in ${year} ${CURRENCY[currency] ?? currency}${b ? `, ${b}` : ''}.`
}

/** A sentence from a stored phrase: capital first, one full stop at the end. */
export function sentence(text: string): string {
  const t = text.trim().replace(/[.\s]+$/, '')
  return t ? `${t[0].toUpperCase()}${t.slice(1)}.` : ''
}
