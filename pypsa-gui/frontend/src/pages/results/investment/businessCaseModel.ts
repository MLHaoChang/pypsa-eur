// The business-case line table's rules (business-case 09, spec §4): the units a
// line may take from its quantity source, where each refusal sits (G9), the
// per-year paste, and the plain words the table shows. The lists (categories,
// escalations, typed units, linked outputs) come from the options route, so
// nothing here repeats the backend's closed lists.
import type {
  BusinessCaseConfig, BusinessCaseOptions, BusinessCaseRefusal, CaseDefault, LineItem, LineKind, LinkedOutput,
} from '../../../api/businessCase'
import VOLUME_GROUPS from './businessCaseVolumeGroups.json'

export type SourceKind = 'typed' | 'linked' | 'share_of'

export const sourceKind = (qs: string | undefined): SourceKind =>
  qs?.startsWith('linked:') ? 'linked' : qs?.startsWith('share_of:') ? 'share_of' : 'typed'

/** `linked:<output id>@<version>` → the output id. */
export const linkedOutputId = (qs: string): string =>
  qs.slice('linked:'.length).replace(/@[^@]*$/, '')

export const linkedSource = (id: string, version: string) => `linked:${id}@${version}`

export function outputOf(line: LineItem, opts: BusinessCaseOptions | null): LinkedOutput | null {
  if (sourceKind(line.quantity_source) !== 'linked') return null
  const id = linkedOutputId(line.quantity_source)
  return opts?.outputs?.find(o => o.id === id) ?? null
}

/** The units the backend allows for the line's source and kind (`units_by_source`,
 *  the backend's `allowed_units`); null when the options do not say (not loaded, or a
 *  linked output this model does not offer). */
function allowedFor(line: LineItem, opts: BusinessCaseOptions | null): string[] | null {
  const by = opts?.units_by_source
  if (!by) return null
  const src = sourceKind(line.quantity_source)
  if (src === 'linked') return by.linked[linkedOutputId(line.quantity_source)]?.[line.kind] ?? null
  return by[src][line.kind] ?? null
}

/** The units the Unit select offers (spec §4 "Units by source"), as the backend
 *  serves them. The line's own unit is kept in the list when it is not allowed, so
 *  the refusal shows on a value the user can see. */
export function unitsFor(line: LineItem, opts: BusinessCaseOptions | null): string[] {
  const allowed = allowedFor(line, opts) ?? []
  return allowed.includes(line.unit) || !line.unit ? allowed : [...allowed, line.unit]
}

/** Is the line's current unit outside what its source allows? */
export const unitNotAllowed = (line: LineItem, opts: BusinessCaseOptions | null): boolean => {
  const allowed = allowedFor(line, opts)
  return allowed !== null && !allowed.includes(line.unit)
}

/** Units in words (UX: "USD per GPU-hour", never "USD/GPU_h"). */
export const UNIT_WORDS: Record<string, string> = {
  MWh: 'MWh', MWh_H2: 'MWh of hydrogen', kg: 'kg', t: 'tonne', GPU_h: 'GPU-hour',
  kW_month: 'kW-month', kW_year: 'kW-year', MW: 'MW', MW_year: 'MW-year', unit: 'unit',
  unit_month: 'unit-month', lump: 'lump sum', share: 'share',
}
export const unitWords = (u: string) => UNIT_WORDS[u] ?? u.replace(/_/g, ' ')

/** "USD per GPU-hour"; a lump sum is the currency alone; a unit-free price reads "per <unit>". */
export function priceUnitWords(currency: string | null, unit: string): string {
  if (unit === 'lump') return currency ? `${currency}, lump sum` : 'lump sum'
  return `${currency ?? ''} per ${unitWords(unit)}`.trim()
}

/** A hint's "USD/GPU_h" in words. */
export function hintUnitWords(unit: string): string {
  const [cur, per] = unit.split('/', 2)
  return per === undefined ? unitWords(cur) : priceUnitWords(cur, per)
}

// ── refusal placement (G9) ──────────────────────────────────────────────────

export interface Placed { line: number; column: string; kind: string; message: string }

const FIELD_RE = /^lines\[(\d+)\]\.([a-z_]+)/

/** `lines[<i>].<column>` → {line, column}; anything else is case-level. */
export function parseField(field: string | undefined): { line: number; column: string } | null {
  const m = field ? FIELD_RE.exec(field) : null
  return m ? { line: Number(m[1]), column: m[2] } : null
}

/** Every refusal of the stored lines on its row and column. A refusal with no
 *  line (none today) is returned under line -1 so it still shows. */
export function placeRefusals(refusals: BusinessCaseRefusal[] | null | undefined): Placed[] {
  return (refusals ?? []).map(r => {
    const at = parseField(r.field)
    const kind = r.refusal ?? r.code
    return { line: at?.line ?? -1, column: at?.column ?? '', kind, message: refusalWords(kind, r.field) }
  })
}

/** The run parameter a GPU-hour line linked to the model needs (`BusinessCaseConfig.kw_per_gpu`). */
export const KW_PER_GPU_FIELD = 'kw_per_gpu'

/** Pydantic's refusal of kW per GPU in the app's words (UX on #2594); any other refusal keeps its own. */
const kwPerGpuWords = (msg: string): string => (/greater than 0/i.test(msg)
  ? 'enter a number above 0.'
  : msg.replace(/^Value error, /, ''))

/** A 422 validation error from the inputs PUT (`loc` from pydantic): the line
 *  and column it names, under `business_case.inputs.lines.<i>.<column>`. */
export function placeValidation(errors: { loc: string[]; msg: string }[] | undefined): Placed[] {
  return (errors ?? []).map(e => {
    const v = e.loc.indexOf(VOLUME_FIELD)
    if (v >= 0) {
      // The strip's own (BC 15): its year, when the error names one.
      const year = e.loc[v + 1]
      return { line: -1, column: VOLUME_FIELD, kind: 'invalid',
               message: `${VOLUME_LABEL}${year ? ` ${year}` : ''}: ${e.msg.replace(/^Value error, /, '')}` }
    }
    if (e.loc.includes(KW_PER_GPU_FIELD)) {
      // The case-level kW per GPU (C#19): its own field shows it.
      return { line: -1, column: KW_PER_GPU_FIELD, kind: 'invalid',
               message: `kW per GPU: ${kwPerGpuWords(e.msg)}` }
    }
    const i = e.loc.indexOf('lines')
    const line = i >= 0 ? Number(e.loc[i + 1]) : -1
    const column = i >= 0 ? (e.loc[i + 2] ?? '') : ''
    const msg = e.msg.replace(/^Value error, /, '')
    const label = COLUMN_LABEL[column]
    return { line: Number.isFinite(line) ? line : -1, column, kind: 'invalid',
             message: label ? `${label}: ${msg}` : msg }
  })
}

export const COLUMN_LABEL: Record<string, string> = {
  name: 'Name',
  kind: 'Kind',
  category: 'Category',
  unit: 'Unit',
  quantity_source: 'Quantity from',
  quantity: 'Quantity',
  quantity_by_year: 'Quantity by year',
  price: 'Price',
  price_by_year: 'Price by year',
  money_year: 'Money year',
  escalation: 'Escalation',
  indexation: 'Indexation',
  start_year: 'Start year',
  end_year: 'End year',
  depreciation: 'Depreciation',
  life_years: 'Life (years)',
  rate: 'Rate',
  refresh_years: 'Refresh every (years)',
  note: 'Source note',
  derating: 'De-rating',
  linked_share: 'Sold share',
  linked_share_by_year: 'Sold share by year',
  volume_class: 'Volume class',
}

/** Plain words per refusal kind (G9), each opening with the column label. A
 *  backend test pins the keys to `REFUSAL_KINDS`. */
export const REFUSAL_WORDS: Record<string, string> = {
  name_duplicate: 'Name: another line has this name',
  category_not_in_kind: 'Category: not a category of this kind',
  unit_not_allowed: 'Unit: not offered for this quantity source',
  quantity_missing: 'Quantity: give a quantity or fill every year',
  share_out_of_range: 'Quantity: a share is between 0 and 1',
  share_cycle: 'Quantity from: a share cannot read itself or another share',
  share_base_empty: 'Quantity from: no line to take a share of',
  end_before_start: 'End year: before the start year',
  outside_horizon: 'Years: outside the investment case years',
  year_out_of_range: 'By year: a year outside the line’s start to end',
  indexation_missing: 'Indexation: needed with contract escalation',
  indexation_out_of_range: 'Indexation: between −20 and +30 %/yr',
  derating_missing: 'De-rating: set the share of the capacity the market pays for (0 to 1)',
  life_missing: 'Life (years): needed for capex',
  rate_missing: 'Rate: needed for declining balance',
  price_not_established: 'Price: not established, the run waits for it',
  cost_not_established: 'Price: not established and no default, the run waits for it',
  capex_missing: 'Category: this revenue needs a capex line of that category',
  it_capex_missing: 'Category: this revenue needs an IT hardware capex line',
  facility_capex_missing: 'Category: this revenue needs a facility capex line',
  capex_not_owned: 'Category: this preset’s project does not own that capex',
  pass_through_price_includes_energy: 'Category: the price already includes energy, so no cost recovery line',
  linked_output_missing: 'Quantity from: this model has no such output',
  double_count: 'Quantity from: the energy model rows already price this output',
  default_unit_mismatch: 'Price: the cost default is in another unit, not filled',
  // The backend's own sentence (`VolumeFactorTypedLine.words`), pinned by its parity test.
  volume_factor_typed_line: 'Volume class: choose Fixed or Follows volume, or set the volume factor to 100 % in every year of this line.',
  volume_factor_unclassified: 'Volume factor (lease-up), %: a row that does not follow served volume (export, PPA, CfD) cannot be scaled. Set the volume factor to 100 % in the years it runs',
}

const COLUMN_OF_FIELD = (field: string | undefined) => parseField(field)?.column ?? ''

export function refusalWords(kind: string, field?: string): string {
  const base = kind.split(':', 1)[0]
  if (base === 'volume_factor_unclassified' && field && !parseField(field)) {
    // `field` is the ledger stream, or `linked:<kind>` for a line on that output kind.
    const row = field.startsWith('linked:') ? `A line on ${field.slice(7).replace(/_/g, ' ')}`
      : `The energy-model row “${field.replace(/_/g, ' ')}”`
    return `${VOLUME_LABEL}: ${row} does not follow served volume, so it cannot be scaled. `
      + 'Set the volume factor to 100 % in the years it runs'
  }
  const words = REFUSAL_WORDS[base]
  if (words) return words
  const label = COLUMN_LABEL[COLUMN_OF_FIELD(field)]
  return label ? `${label}: refused` : 'Refused'
}

// ── the volume factor (lease-up, BC 15) ─────────────────────────────────────

export const VOLUME_LABEL = 'Volume factor (lease-up), %'
export const VOLUME_FIELD = 'volume_factor_by_year'

/** A stored fraction as the percent the strip shows: 0.6 → 60, never 60.00000001. */
export const pctOf = (f: number): number => Number((f * 100).toPrecision(12))

/** "60 %", "62.5 %": the strip's and the P&L's notation. */
export const pctText = (f: number): string => `${Number((f * 100).toFixed(1))} %`

/** An entered percent outside 0..100 (or not finite), in words; null when it is fine. */
export function volumeRefusal(label: string, pct: number): string | null {
  return Number.isFinite(pct) && pct >= 0 && pct <= 100 ? null : `${label}: must be between 0 and 100 %`
}

/** Every year of the investment case's operating span, first to last. */
export const operatingYears = (horizon: [number, number] | null): number[] =>
  yearsOf({} as LineItem, horizon)

/** "a", "a and b", "a, b and c". */
export const listWords = (xs: string[]) =>
  xs.length < 2 ? (xs[0] ?? '') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`
const groupWords = (gs: { words: string }[]) => listWords(gs.map(g => g.words))

/** What the factor scales, keeps and refuses, in words, from the groups a backend test
 *  pins to the engine's volume classes. */
export const VOLUME_SCOPE = `Scales: ${groupWords(VOLUME_GROUPS.scales)}. `
  + `Kept: ${groupWords(VOLUME_GROUPS.kept)}. `
  + `Refused while a year is below 100 %: ${groupWords(VOLUME_GROUPS.refuses)}.`

// ── per-year grid and paste (BCA-SCOPE-1 Q2) ────────────────────────────────

export function yearsOf(line: LineItem, horizon: [number, number] | null): number[] {
  const first = line.start_year ?? horizon?.[0]
  const last = line.end_year ?? horizon?.[1]
  if (first == null || last == null || last < first || last - first > 100) return []
  return Array.from({ length: last - first + 1 }, (_, i) => first + i)
}

export interface PasteResult {
  values: Record<string, number>
  /** Cells that are not numbers, by the year they would land on. */
  bad: number[]
  /** Pasted cells past the line's last year. */
  extra: number
}

/** Spreadsheet text (tabs and/or newlines) into the years from `fromYear` on.
 *  An empty cell clears that year; a cell that is not a number is reported, never
 *  read as 0. Thousands separators and spaces are removed. */
export function parsePaste(text: string, years: number[], fromYear: number): PasteResult {
  const cells = text.replace(/\r/g, '').replace(/\n$/, '').split(/[\t\n]/)
  const start = years.indexOf(fromYear)
  const out: PasteResult = { values: {}, bad: [], extra: 0 }
  if (start < 0) return out
  cells.forEach((raw, k) => {
    const year = years[start + k]
    if (year === undefined) { out.extra += 1; return }
    const t = raw.trim().replace(/[\s,]/g, '')
    if (t === '') return
    const n = Number(t)
    if (Number.isFinite(n)) out.values[String(year)] = n
    else out.bad.push(year)
  })
  return out
}

// ── provenance (spec §4) ────────────────────────────────────────────────────

export type Provenance = 'stated' | 'assumed'

export function provenanceOf(line: LineItem): Provenance {
  return line.assumed && Object.keys(line.assumed).length > 0 ? 'assumed' : 'stated'
}

/** "Assumed: <source>, <year>" for each defaulted column, in words. */
export function provenanceDetail(line: LineItem): string[] {
  return Object.entries(line.assumed ?? {}).map(([col, d]) =>
    `${COLUMN_LABEL[col] ?? col}: ${d!.source}, ${d!.source_year}`)
}

/** An edit to a defaulted column makes it stated: the column's `assumed` entry goes. */
export function edited(line: LineItem, patch: Partial<LineItem>): LineItem {
  const next: LineItem = { ...line, ...patch }
  const assumed = { ...(line.assumed ?? {}) }
  let changed = false
  for (const col of Object.keys(patch)) {
    if (col in assumed) { delete assumed[col as keyof typeof assumed]; changed = true }
  }
  if (changed) next.assumed = assumed
  return next
}

/** What a preset hands over (`GET /results/business_case/preset`): its lines and stamp, and kW per GPU. */
export interface PresetCase {
  inputs: { preset?: string | null; lines: LineItem[] }
  kw_per_gpu?: number | null
  kw_per_gpu_assumed?: CaseDefault | null
}

const STATED: [('price' | 'quantity'), ('price_by_year' | 'quantity_by_year')][] =
  [['price', 'price_by_year'], ['quantity', 'quantity_by_year']]

/** The line holds a value in `col` (or its per-year cells) that is not assumed. */
function isStated(line: LineItem, col: 'price' | 'quantity', byYear: 'price_by_year' | 'quantity_by_year'): boolean {
  if (line.assumed && col in line.assumed) return false
  return line[col] != null || Object.keys(line[byYear] ?? {}).length > 0
}

/** The one rule over values the case already holds, as the backend's `presets.keep_stated` (GK B P2 on
 *  C#19): the preset fills what is empty or assumed; a value the user stated stays. A preset line whose
 *  name, kind, unit and quantity source match a line of `old` keeps that line's stated price (with its
 *  money year and per-year cells) and stated quantity (with its per-year cells). An old line whose name
 *  the preset lacks stays unchanged, after the preset's lines in its old order, when it holds a stated
 *  value; one with nothing stated is dropped. A stated kW per GPU stays; an assumed or empty one takes
 *  the preset's, and a preset with none leaves the old one. Only the lines, the preset stamp and kW per
 *  GPU move; every other case-level value stays. `kept` counts the stated values that stayed where the
 *  preset had its own, and each stated column of an old line the preset lacks. */
export function keepStated(old: BusinessCaseConfig | null, preset: PresetCase): { config: BusinessCaseConfig; kept: number } {
  let kept = 0
  const before = new Map((old?.inputs.lines ?? []).map(l => [l.name, l]))
  const own = preset.inputs.lines.map(l => {
    const o = before.get(l.name)
    if (!o || o.kind !== l.kind || o.unit !== l.unit || o.quantity_source !== l.quantity_source) return l
    // A line without an assumed record keeps none, as `keep_stated` does: one apply, one config.
    let next: LineItem = l.assumed ? { ...l, assumed: { ...l.assumed } } : { ...l }
    for (const [col, byYear] of STATED) {
      if (!isStated(o, col, byYear)) continue
      const cells = o[byYear] ?? {}
      next = { ...next, [col]: o[col] ?? null, [byYear]: { ...cells } }
      if (next.assumed) delete next.assumed[col]
      if (col === 'price') next.money_year = o.money_year ?? null
      kept += 1
    }
    return next
  })
  const names = new Set(own.map(l => l.name))
  const left = (old?.inputs.lines ?? []).filter(o => {
    if (names.has(o.name)) return false
    const n = STATED.filter(([col, byYear]) => isStated(o, col, byYear)).length
    kept += n
    return n > 0
  })
  const lines = [...own, ...left]
  const stated = old?.kw_per_gpu != null && !old.kw_per_gpu_assumed
  if (stated && preset.kw_per_gpu != null) kept += 1
  const kw = stated || preset.kw_per_gpu == null
    ? { kw_per_gpu: old?.kw_per_gpu ?? null, kw_per_gpu_assumed: old?.kw_per_gpu_assumed ?? null }
    : { kw_per_gpu: preset.kw_per_gpu, kw_per_gpu_assumed: preset.kw_per_gpu_assumed ?? null }
  return { kept, config: { ...(old ?? {}), ...kw,
                           inputs: { ...(old?.inputs ?? {}), preset: preset.inputs.preset, lines } } }
}

/** The kind's first category and a unit the source allows, when the kind changes. */
export function withKind(line: LineItem, kind: LineKind, opts: BusinessCaseOptions | null): LineItem {
  const cats = opts?.categories[kind] ?? []
  const next: LineItem = { ...line, kind, category: cats.includes(line.category) ? line.category : (cats[0] ?? '') }
  if (kind !== 'capex') {
    delete next.depreciation; delete next.life_years; delete next.rate; delete next.refresh_years
  }
  if (!takesVolumeClass(kind, next.quantity_source)) delete next.volume_class
  const units = unitsFor({ ...next, unit: '' }, opts)
  if (!units.includes(next.unit)) next.unit = units[0] ?? next.unit
  return next
}

export function blankLine(kind: LineKind, names: string[], opts: BusinessCaseOptions | null): LineItem {
  let n = 1
  while (names.includes(`New line ${n}`)) n += 1
  return withKind({
    name: `New line ${n}`, kind, category: '', unit: '', quantity_source: 'typed',
    escalation: kind === 'capex' ? 'capex' : 'opex',
  }, kind, opts)
}

/** A unique name for a copied row: "<label>", then "<label> 2", … */
export function uniqueName(base: string, names: string[]): string {
  if (!names.includes(base)) return base
  let n = 2
  while (names.includes(`${base} ${n}`)) n += 1
  return `${base} ${n}`
}

export const OUTPUTS_REASON_WORDS: Record<string, string> = {
  no_network: 'no model is loaded',
  no_current_solve: 'the model has no current solve; run the optimisation',
  outputs_not_readable: 'the model outputs cannot be read',
}

export const REFUSALS_REASON_WORDS: Record<string, string> = {
  investment_case_missing: 'Run the investment case to check the lines against its years.',
  investment_case_out_of_date: 'The investment case is out of date: run it again to check the lines against its years.',
  business_case_inputs_invalid: 'The stored lines do not read; fix the marked cells and save.',
  network_busy: 'The model is busy, so the lines were not checked: read the options again.',
  solve_in_flight: 'A solve is running, so the lines were not checked: read the options again after it.',
  current_assumptions_not_established: 'The current inputs cannot be read now, so the lines were not checked.',
}

/** The one line a de-rating multiplies: a capacity payment linked to capacity in service
 *  (backend `takes_derating`). */
export const takesDerating = (category: string, quantitySource: string): boolean =>
  category === 'capacity_payment' && quantitySource.startsWith('linked:capacity.')

/** The lines a volume class applies to (BC 18): typed revenue and opex (backend
 *  `LineItem._typed_operating_only`). Any other line refuses one, so the card clears it. */
export const takesVolumeClass = (kind: string, quantitySource: string): boolean =>
  kind !== 'capex' && sourceKind(quantitySource) === 'typed'

/** The volume class select's options, in the workbook's words (BC 18, UX 30). */
export const VOLUME_CLASS_OPTIONS: ReadonlyArray<readonly ['' | 'fixed' | 'volume', string]> = [
  ['', 'Not stated'],
  ['fixed', 'Fixed (never scales)'],
  ['volume', 'Follows volume (scales with lease-up)'],
]

/** Indexation is stored as a fraction per year (0.02) and shown in %/yr (2), like the
 *  volume factor beside it. The conversion happens only at the edit boundary: the shown
 *  value is rounded to 12 significant digits (0.07 shows 7, not 7.000000000000001) and a
 *  typed n stores n / 100, never n * 0.01. */
export const INDEXATION_MIN_PCT = -20
export const INDEXATION_MAX_PCT = 30
export const INDEXATION_SOFT_PCT = 10
export const fractionToPct = (f: number | null | undefined): number | null =>
  typeof f === 'number' && Number.isFinite(f) ? Number((f * 100).toPrecision(12)) : null
export const pctToFraction = (pct: number | null): number | null => (pct === null ? null : pct / 100)
/** A stated indexation beyond the soft band (10 %/yr): the UI asks for a confirmation. */
export const indexationUnusual = (f: number | null | undefined): boolean =>
  typeof f === 'number' && Math.abs(f) > INDEXATION_SOFT_PCT / 100
