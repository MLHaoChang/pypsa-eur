// The contracts editor's model (IC P3 WP3.7c): one field spec per P2 contract
// type, so the form is generated and every type round-trips to its model
// unchanged. Allowed combinations are the SERVER's to judge (its 422s are
// mapped to the contract they name); the specs only say which fields exist.
import type { CommercialContract, LibraryItemRef } from '../../../api/types'

export type ContractType = CommercialContract['type']
export type FieldKind = 'text' | 'number' | 'int' | 'party' | 'assets' | 'loads' | 'tariff' | 'select'
  | 'bool' | 'series'
/** A number field's model bounds, worded by the shared range helper (UX rule bq). */
export interface Bounds { minimum?: number; exclusiveMinimum?: number; maximum?: number; exclusiveMaximum?: number }
export interface FieldSpec {
  key: string
  label: string
  kind: FieldKind
  options?: string[]
  /** Required by the P2 model (a blank required field is left for the server to refuse). */
  required?: boolean
  /** Shown only when this holds on the contract. */
  when?: (c: Record<string, unknown>) => boolean
  /** A bool whose default is true: unset shows checked, and clearing it sends false. */
  defaultTrue?: boolean
  /** Plain-language labels for a select's options (the value stays the model's). */
  optionLabels?: Record<string, string>
  /** A line under the control, for a reason the label must not carry (UX rule ar). */
  note?: string
  /** The model's bounds on a number field (`Field(ge=…, le=…)`). */
  bounds?: Bounds
  /** Shown beside the field in place of its bounds. */
  hint?: string
}

/** The network classes each contract type's assets may be (the backend's
 *  `lp_bindings._CONTRACT_ASSET_CLASSES`, pinned by test_ppa_dispatch_cases.py). */
export const CONTRACT_ASSET_CLASSES: Partial<Record<ContractType, string[]>> = {
  ppa: ['Generator'],
  cfd: ['Generator'],
  lease: ['Generator', 'StorageUnit', 'Store', 'Link'],
  eaas: ['Generator', 'StorageUnit', 'Link'],
}

/** The contract open in 7b, by project: a jump to section 5 or 4 and Back finds
 *  it still open (UX condition 4). Tests clear it between renders. */
export const OPEN_CONTRACT = new Map<string, string>()

type OpenRequest = (project: string, id: string) => void
const OPEN_REQUESTS = new Set<OpenRequest>()
/** Open contract `id` in 7b from elsewhere (the party board's cards, SCU04 K7b): a 7b that
 *  mounts later opens it from `OPEN_CONTRACT`; a mounted one hears the request. */
export function requestOpenContract(project: string, id: string): void {
  OPEN_CONTRACT.set(project, id)
  OPEN_REQUESTS.forEach(l => l(project, id))
}
export function onOpenContractRequest(l: OpenRequest): () => void {
  OPEN_REQUESTS.add(l)
  return () => { OPEN_REQUESTS.delete(l) }
}

const GE0: Bounds = { minimum: 0 }
const SHARE: Bounds = { exclusiveMinimum: 0, maximum: 1 }
const GT0: Bounds = { exclusiveMinimum: 0 }

/** Where the contract's length starts to count (E5-20). */
const START_YEAR: FieldSpec = { key: 'start_year', label: 'first year', kind: 'int',
  hint: 'Empty: the year its plant starts, or the start of the case.', bounds: { minimum: 1900, maximum: 2200 } }

const common = (extra: FieldSpec[]): FieldSpec[] => [
  { key: 'id', label: 'name', kind: 'text', required: true },
  ...extra,
  { key: 'base_year', label: 'base year (indexation)', kind: 'int' },
]

export const CONTRACT_FIELDS: Record<ContractType, FieldSpec[]> = {
  ppa: common([
    { key: 'kind', label: 'kind', kind: 'select', required: true,
      options: ['pay_as_produced', 'baseload', 'as_consumed_btm', 'sleeved'] },
    { key: 'seller', label: 'seller', kind: 'party', required: true },
    { key: 'buyer', label: 'buyer', kind: 'party', required: true },
    { key: 'asset_ids', label: 'assets (generators)', kind: 'assets', required: true },
    { key: 'tenor_years', label: 'tenor (years)', kind: 'int', required: true, bounds: { minimum: 1 } },
    START_YEAR,
    { key: 'pricing', label: 'pricing', kind: 'select', options: ['fixed', 'market_plus_premium'] },
    { key: 'price', label: 'price (per MWh)', kind: 'number', required: true, bounds: GE0 },
    { key: 'premium_eur_per_mwh', label: 'premium (per MWh)', kind: 'number',
      when: c => c.pricing === 'market_plus_premium' },
    { key: 'reference_price', label: 'reference price series', kind: 'series' },
    { key: 'indexation_pct_per_year', label: 'indexation (% a year)', kind: 'number' },
    // A floor and a cap bound the market price plus premium only (P2 settlement).
    { key: 'floor', label: 'floor', kind: 'number', when: c => c.pricing === 'market_plus_premium' },
    { key: 'cap', label: 'cap', kind: 'number', when: c => c.pricing === 'market_plus_premium' },
    { key: 'volume_cap_mwh_per_year', label: 'volume cap (MWh a year)', kind: 'number', bounds: GE0 },
    { key: 'share', label: "share of the plant's output", kind: 'number', bounds: SHARE, when: c => c.kind !== 'baseload' },
    { key: 'settlement', label: 'settlement', kind: 'select', options: ['physical', 'financial'],
      optionLabels: { physical: 'physical (energy delivered)',
                      financial: 'financial (settled against the reference price)' },
      when: c => c.kind === 'pay_as_produced' && c.pricing !== 'market_plus_premium' },
    { key: 'suspend_on_negative_price', label: 'suspended at negative prices', kind: 'bool',
      defaultTrue: true, when: c => c.settlement === 'financial' },
    { key: 'baseload_mw', label: 'baseload (MW)', kind: 'number', bounds: GE0, when: c => c.kind === 'baseload' },
    { key: 'sleeving_party', label: 'sleeving party', kind: 'party', required: true, when: c => c.kind === 'sleeved' },
    { key: 'sleeving_fee_eur_per_mwh', label: 'sleeving fee (per MWh)', kind: 'number', bounds: GE0, required: true,
      when: c => c.kind === 'sleeved' },
    { key: 'changes_dispatch', label: 'changes the dispatch', kind: 'bool' },
  ]),
  cfd: common([
    { key: 'generator_owner', label: 'generator owner', kind: 'party' },
    { key: 'counterparty', label: 'counterparty', kind: 'party' },
    { key: 'asset_ids', label: 'assets (generators)', kind: 'assets', required: true },
    { key: 'strike', label: 'strike (per MWh)', kind: 'number', bounds: GE0, required: true },
    { key: 'tenor_years', label: 'tenor (years)', kind: 'int', required: true, bounds: { minimum: 1 } },
    START_YEAR,
    { key: 'reference_price', label: 'reference price series', kind: 'series' },
    { key: 'reference', label: 'reference', kind: 'select', options: ['interval', 'monthly_capture'] },
    { key: 'indexation_pct_per_year', label: 'indexation (% a year)', kind: 'number' },
    { key: 'suspend_on_negative_price', label: 'suspended at negative prices', kind: 'bool' },
    { key: 'share', label: "share of the plant's output", kind: 'number', bounds: SHARE },
  ]),
  dr: common([
    { key: 'counterparty', label: 'counterparty (pays)', kind: 'party' },
    { key: 'load_ids', label: 'loads', kind: 'loads', required: true },
    // Demand response names loads; a stored asset list is shown (and refused by the server) until removed.
    { key: 'asset_ids', label: 'assets', kind: 'assets',
      note: 'A demand response takes loads, not assets: untick these assets.',
      when: c => Array.isArray(c.asset_ids) && c.asset_ids.length > 0 },
    { key: 'contracted_mw', label: 'contracted MW', kind: 'number', bounds: GE0 },
    { key: 'availability_eur_per_mw_year', label: 'availability (per MW-year)', kind: 'number', bounds: GE0, required: true },
    { key: 'activation_eur_per_mwh', label: 'activation (per MWh)', kind: 'number', bounds: GE0, required: true },
    { key: 'max_events', label: 'max events', kind: 'int', bounds: GE0 },
    { key: 'max_duration_h', label: 'max duration (h)', kind: 'number', bounds: GT0 },
    { key: 'notice_h', label: 'notice (h)', kind: 'number', bounds: GE0 },
  ]),
  lease: common([
    { key: 'lessor', label: 'lessor', kind: 'party', required: true },
    { key: 'lessee', label: 'lessee', kind: 'party', required: true },
    { key: 'asset_ids', label: 'assets', kind: 'assets', required: true },
    { key: 'annual_payment', label: 'annual payment (per year)', kind: 'number', bounds: GE0, required: true },
    { key: 'tenor_years', label: 'tenor (years)', kind: 'int', required: true, bounds: { minimum: 1 } },
    START_YEAR,
  ]),
  eaas: common([
    { key: 'provider', label: 'provider', kind: 'party', required: true },
    { key: 'customer', label: 'customer', kind: 'party', required: true },
    { key: 'asset_ids', label: 'assets', kind: 'assets', required: true },
    { key: 'fee_eur_per_mwh', label: 'fee (per MWh)', kind: 'number', bounds: GE0 },
    { key: 'fee_eur_per_year', label: 'fee (per year)', kind: 'number', bounds: GE0 },
    { key: 'tenor_years', label: 'tenor (years)', kind: 'int', required: true, bounds: { minimum: 1 } },
    START_YEAR,
  ]),
  retail: common([
    { key: 'retailer', label: 'retailer', kind: 'party', required: true },
    { key: 'customer', label: 'customer', kind: 'party', required: true },
    { key: 'tariff_id', label: 'tariff', kind: 'tariff', required: true },
    { key: 'tenor_years', label: 'tenor (years)', kind: 'int', required: true, bounds: { minimum: 1 } },
  ]),
}

export const CONTRACT_TYPES = Object.keys(CONTRACT_FIELDS) as ContractType[]

/** The contract's type; an untagged P0-era payload by its fields, as the
 *  server's `_contract_type_from_shape` does (a stored config is returned raw);
 *  null for a tag this editor does not know (shown read-only, kept as is). */
export function contractType(c: CommercialContract): ContractType | null {
  const r = c as unknown as Record<string, unknown>
  if (r.type != null) return CONTRACT_TYPES.includes(r.type as ContractType) ? r.type as ContractType : null
  if ('strike' in r) return 'cfd'
  if ('availability_eur_per_mw_year' in r) return 'dr'
  if ('annual_payment' in r) return 'lease'
  if ('fee_eur_per_mwh' in r || 'fee_eur_per_year' in r) return 'eaas'
  if ('tariff_id' in r) return 'retail'
  return 'ppa'
}

export function blankContract(type: ContractType, id: string, site: string): CommercialContract {
  switch (type) {
    case 'ppa': return { type, id, kind: 'pay_as_produced', price: 0, tenor_years: 10,
                         seller: '', buyer: site, asset_ids: [] }
    case 'cfd': return { type, id, strike: 0, tenor_years: 10, asset_ids: [] }
    case 'dr': return { type, id, availability_eur_per_mw_year: 0, activation_eur_per_mwh: 0,
                        load_ids: [] }
    case 'lease': return { type, id, lessor: '', lessee: site, annual_payment: 0, tenor_years: 10,
                           asset_ids: [] }
    case 'eaas': return { type, id, provider: '', customer: site, tenor_years: 10, asset_ids: [] }
    case 'retail': return { type, id, retailer: '', customer: site, tariff_id: '', tenor_years: 1 }
  }
}

/** Set a field; a cleared optional field is removed (the model's default).
 *  A field hidden by the change (a sleeving party once the PPA is no longer
 *  sleeved, a premium once the pricing is fixed) is removed too: it would be
 *  sent and judged while the form cannot show or clear it (WP3.7c review #1). */
export function setField(c: CommercialContract, spec: FieldSpec, value: unknown,
                         type: ContractType | null = contractType(c)): CommercialContract {
  const out = { ...c } as Record<string, unknown>
  const empty = value === '' || value === null || value === undefined
    || (typeof value === 'number' && Number.isNaN(value))
  if (empty && !spec.required) delete out[spec.key]
  else out[spec.key] = empty ? (spec.kind === 'assets' || spec.kind === 'loads' ? [] : value === '' ? '' : null) : value
  for (const f of type ? CONTRACT_FIELDS[type] : []) if (f.when && !f.when(out)) delete out[f.key]
  return out as unknown as CommercialContract
}

/** Required fields left blank, each as "<label>: required": the P2 model takes
 *  `''` for a party, which then settles against no one — refused here before
 *  the save (WP3.7c review #2); a blank number or an empty pick too (K7a: the
 *  list row says what is missing). */
export function missingRequired(c: CommercialContract): string[] {
  const type = contractType(c)
  if (!type) return []
  const r = c as unknown as Record<string, unknown>
  return CONTRACT_FIELDS[type]
    .filter(f => f.required && f.kind !== 'bool' && f.kind !== 'select' && (!f.when || f.when(r)))
    .filter(f => blankValue(f, r[f.key]))
    .map(f => `${f.label}: required`)
}

function blankValue(f: FieldSpec, v: unknown): boolean {
  if (f.kind === 'number' || f.kind === 'int') return typeof v !== 'number' || !Number.isFinite(v)
  if (f.kind === 'assets' || f.kind === 'loads') return !Array.isArray(v) || v.length === 0
  return typeof v !== 'string' || !v.trim()
}

export function nextContractId(contracts: CommercialContract[], type: ContractType): string {
  const taken = new Set(contracts.map(c => c.id))
  let n = contracts.length + 1
  while (taken.has(`${type}_${n}`)) n += 1
  return `${type}_${n}`
}

/** Where a refusal belongs: a contract's index, the connection agreement
 *  (CONNECTION), or the page (-1). */
export const CONNECTION = -2

/** A refusal of the solver-config route by where it belongs: a 422 list by its
 *  `loc` (`contracts, <i>, …` or `connection, …`); a binding refusal
 *  (`{code, message}`) by the contract its message names (`contract '<id>'`,
 *  WP3.7c review #9) or the connection agreement; the rest under -1. */
export function contractErrors(detail: unknown, contracts: CommercialContract[] = []): Map<number, string[]> {
  const out = new Map<number, string[]>()
  const add = (k: number, m: string) => out.set(k, [...(out.get(k) ?? []), m])
  const list = Array.isArray(detail) ? detail as Array<{ loc?: Array<string | number>; msg?: string }> : []
  for (const e of list) {
    const loc = (e.loc ?? []).filter(x => x !== 'body' && x !== 'commercial')
    const i = loc.indexOf('contracts')
    const idx = i >= 0 && typeof loc[i + 1] === 'number' ? loc[i + 1] as number : -1
    const conn = idx < 0 && loc[0] === 'connection'
    const where = (idx >= 0 ? loc.slice(i + 2) : conn ? loc.slice(1) : loc).join('.')
    add(idx >= 0 ? idx : conn ? CONNECTION : -1, `${where ? `${where}: ` : ''}${e.msg ?? 'invalid'}`)
  }
  if (!list.length && detail != null) {
    const d = detail as { message?: string }
    const text = typeof detail === 'string' ? detail : String(d.message ?? 'refused')
    const named = /contract '([^']+)'/.exec(text)?.[1]
    const idx = named != null ? contracts.findIndex(c => c.id === named) : -1
    add(idx >= 0 ? idx : /connection/i.test(text) && !/contract/i.test(text) ? CONNECTION : -1, text)
  }
  return out
}

/** The server's fill-in marker (`services/commercial/placeholders.MARK`): a
 *  common Library contract holds it where the user must name a party or an
 *  asset. It can never be a valid component name; the server refuses to save
 *  or settle a contract that still holds one (SCU06 S2a condition 3). */
export const PLACEHOLDER_MARK = '⁠fill-in:'

/** As the server judges one (`_is_placeholder`): the marker with or without
 *  its invisible first character, in any case, after leading space. */
export const isPlaceholder = (v: unknown): boolean =>
  typeof v === 'string'
  && v.split(PLACEHOLDER_MARK[0]).join('').trim().toLowerCase().startsWith(PLACEHOLDER_MARK.slice(1))

/** The panel's words ("Seller", "Assets (generators)") for the fields that still hold a fill-in marker (a party, or an
 *  asset in a list): the save is refused while any is left (SCU06 S2b). */
export function unfilledPlaceholders(c: CommercialContract): string[] {
  const type = contractType(c)
  const r = c as unknown as Record<string, unknown>
  const specs = type ? CONTRACT_FIELDS[type] : []
  // In the form's order (the server stores keys sorted); a key the form lacks goes last.
  const at = (k: string) => { const i = specs.findIndex(f => f.key === k); return i < 0 ? specs.length : i }
  return Object.keys(r)
    .filter(k => isPlaceholder(r[k]) || (Array.isArray(r[k]) && (r[k] as unknown[]).some(isPlaceholder)))
    .sort((a, b) => at(a) - at(b))
    .map(k => specs.find(f => f.key === k)?.label ?? k)
    .map(w => w.charAt(0).toUpperCase() + w.slice(1))     // the panel's word, as a name
}

/** "Seller, Buyer and Assets (generators) need your own values": the words
 *  the server's refusal uses too (`placeholders.need_own_values`). */
export function needOwnValues(words: string[]): string {
  if (words.length === 1) return `${words[0]} needs your own value`
  return `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]} need your own values`
}

/** A Library contract as the start of a new project contract (SCU06 S2b): a
 *  copy of the item's payload with an id free in `contracts`, its `library_ref`
 *  kept (so an illustrative source stays traceable, S2a condition 4) and the
 *  fill-in markers left in place for the user to replace. */
export function startingPoint(payload: Record<string, unknown>, ref: LibraryItemRef,
                              contracts: CommercialContract[]): CommercialContract {
  const copy = structuredClone(payload) as unknown as CommercialContract
  const type = contractType(copy) ?? 'ppa'
  return { ...copy, id: nextContractId(contracts, type), library_ref: ref } as CommercialContract
}

/** The price fields: where a value copied from an illustrative item is labelled
 *  "Illustrative EU default" while it is unchanged (SCU06 S2b, GK condition 4). */
export const PRICE_KEYS = new Set([
  'price', 'strike', 'premium_eur_per_mwh', 'floor', 'cap', 'sleeving_fee_eur_per_mwh',
  'indexation_pct_per_year', 'availability_eur_per_mw_year', 'activation_eur_per_mwh',
  'annual_payment', 'fee_eur_per_mwh', 'fee_eur_per_year',
])

/** The price fields of `c` that still hold `source`'s value (the Library
 *  item's payload it was copied from). */
export function unchangedPrices(c: CommercialContract, source: Record<string, unknown>): string[] {
  const r = c as unknown as Record<string, unknown>
  return [...PRICE_KEYS].filter(k => k in source && r[k] === source[k])
}

/** The connection agreement editor's field words (ContractsEditor's ConnectionEditor renders these; the Library's
 *  refusal sentences reuse them, so the two cannot drift). */
export const CONNECTION_LABELS = {
  kind: 'kind',
  import_cap_mw: 'import cap (MW)',
  export_cap_mw: 'export cap (MW, optional)',
  envelope: 'envelope series',
  curtailment_hours_per_year: 'curtailment hours a year',
  curtailment_compensation_eur_per_mwh: 'curtailment compensation (per MWh)',
  available_from: 'available from',
  group: 'group (optional)',
} as const
