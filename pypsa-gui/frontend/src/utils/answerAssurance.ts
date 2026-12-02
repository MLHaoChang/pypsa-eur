/** Mechanical receipt verification; this is not a scientific confidence score. */
export interface AnswerReceipt {
  policy_version: string
  content_sha256: string
  evidence_ids: string[]
  checked_block_ids: string[]
  limitations: string[]
  reviewer_status: string
  request_complete?: boolean
  request_scope?: { profile: string; entity_id?: string; project_id?: string; start?: string; end?: string; retain?: boolean;
    cost_basis?: { currency: 'EUR'; price_year: number; annual_fixed_cost_fraction: number } }
  /** A `warning` slot (policy "5" only, AA-13) names an interval the values leave out; it never answers. */
  result_slots?: { metric: string; disposition: 'answered' | 'unavailable' | 'needs_clarification' | 'warning'; reason?: string;
    valid_snapshots?: number; requested_snapshots?: number; excluded_indices?: string[] }[]
  chart?: CheckedChart
  navigation?: NavigationEntry[]
  /** Policy "2" only (AA-03 S2): software-recomputed derived claims. */
  derived?: DerivedEntry[]
  /** Policy "3" only (AA-03 S4): software-decided complete-population predicates. */
  predicates?: PredicateEntry[]
  /** Policy "4" only (issue 10 S6a): an every-entity answer's slots, in server-written sections. */
  sections?: { heading: string | null; result_slots: (NonNullable<AnswerReceipt['result_slots']>[number]
    & { entity_id: string; component_class: string })[] }[]
}

interface PredicateCommon {
  id: string
  evidence_id: string
  component_class: string
  metric: string
  unit: string
  population: number
  warnings: string[]
}

export type PredicateEntry =
  | (PredicateCommon & { quantifier: 'all' | 'none'; comparator: '>' | '>=' | '<' | '<='; threshold: number; holds: boolean })
  | (PredicateCommon & { quantifier: 'top_k'; k: number; members: string[] })

export interface DerivedEntry {
  id: string
  formula_id: string
  operands: string[]
  value: number
  unit: string
}

/** A navigation outcome; for Load flow in a checked loading turn, whether the tab
 * shows the solve and window that were checked (S3b). */
export interface NavigationEntry {
  action_id: string
  outcome: string
  shows?: 'checked_evidence' | 'different_view' | 'not_confirmed'
  reason?: 'window_differs' | 'source_not_lopf' | 'inputs_changed' | 'fingerprint_basis_unknown' | 'project_differs'
  window?: { start: string; end: string }
}

const SHOWS = new Set(['checked_evidence', 'different_view', 'not_confirmed'])
const VIEW_REASONS = new Set(['window_differs', 'source_not_lopf', 'inputs_changed', 'fingerprint_basis_unknown',
  'project_differs'])

const DERIVED_KEYS = ['id', 'formula_id', 'operands', 'value', 'unit']
const text = (v: unknown, max: number) => typeof v === 'string' && v.length > 0 && v.length <= max

/** Policy "2" carries one to eight derived entries, each with exactly the contract's fields. */
function validDerived(entries: unknown): boolean {
  return Array.isArray(entries) && entries.length >= 1 && entries.length <= 8 && entries.every(e => {
    if (!e || typeof e !== 'object' || Array.isArray(e)) return false
    const d = e as Record<string, unknown>
    return Object.keys(d).length === DERIVED_KEYS.length && DERIVED_KEYS.every(k => k in d)
      && text(d.id, 64) && text(d.formula_id, 64) && text(d.unit, 16)
      && typeof d.value === 'number' && Number.isFinite(d.value)
      && Array.isArray(d.operands) && d.operands.length >= 1 && d.operands.length <= 8
      && d.operands.every(o => text(o, 4096))
  })
}

const PREDICATE_KEYS = ['id', 'quantifier', 'evidence_id', 'component_class', 'metric', 'unit', 'population', 'warnings']
const QUANTIFIER_KEYS: Record<string, string[]> = {
  all: ['comparator', 'threshold', 'holds'],
  none: ['comparator', 'threshold', 'holds'],
  top_k: ['k', 'members'],
}
const COMPARATORS = new Set(['>', '>=', '<', '<='])
const count = (v: unknown, min: number, max: number) => Number.isInteger(v) && (v as number) >= min && (v as number) <= max

/** Policy "3" carries one to eight predicates, each with exactly its quantifier's fields. */
function validPredicates(entries: unknown): boolean {
  return Array.isArray(entries) && entries.length >= 1 && entries.length <= 8 && entries.every(e => {
    if (!e || typeof e !== 'object' || Array.isArray(e)) return false
    const p = e as Record<string, unknown>
    const own = typeof p.quantifier === 'string' ? QUANTIFIER_KEYS[p.quantifier] : undefined
    if (!own) return false
    const keys = [...PREDICATE_KEYS, ...own]
    if (Object.keys(p).length !== keys.length || !keys.every(k => k in p)) return false
    if (!(text(p.id, 64) && text(p.evidence_id, 128) && text(p.component_class, 64) && text(p.metric, 64)
      && text(p.unit, 16) && count(p.population, 1, Number.MAX_SAFE_INTEGER)
      && Array.isArray(p.warnings) && p.warnings.length <= 20 && p.warnings.every(w => typeof w === 'string'))) return false
    return p.quantifier === 'top_k'
      ? count(p.k, 1, 20) && Array.isArray(p.members) && p.members.length >= 1 && p.members.length <= 100
        && p.members.every(m => text(m, 128))
      : typeof p.comparator === 'string' && COMPARATORS.has(p.comparator) && typeof p.holds === 'boolean'
        && typeof p.threshold === 'number' && Number.isFinite(p.threshold)
  })
}

function validNavigation(entries: unknown): boolean {
  return Array.isArray(entries) && entries.length <= 20 && entries.every(e => {
    if (!e || typeof e !== 'object' || Array.isArray(e)) return false
    const n = e as Partial<NavigationEntry>
    if (typeof n.action_id !== 'string' || n.action_id.length > 128 || typeof n.outcome !== 'string'
      || n.outcome.length > 64) return false
    if (n.shows === undefined) return n.reason === undefined && n.window === undefined
    if (!SHOWS.has(n.shows)) return false
    if (n.shows === 'different_view') return typeof n.reason === 'string' && VIEW_REASONS.has(n.reason) && n.window === undefined
    if (n.shows === 'checked_evidence') return n.reason === undefined && !!n.window
      && typeof n.window.start === 'string' && n.window.start.length <= 64
      && typeof n.window.end === 'string' && n.window.end.length <= 64
    return n.reason === undefined && n.window === undefined
  })
}

/** A checked chart (S10): drawn from the answer's own evidence, listed by series. */
export interface CheckedChart {
  status: 'drawn' | 'not_drawn'
  reason?: string
  title?: string
  file_id?: string
  filename?: string
  download_url?: string
  png_sha256?: string
  evidence_id?: string
  window?: { start: string | null; end: string | null; snapshots: number }
  series: { series: string; disposition: 'drawn' | 'not_drawn'; unit?: string; reason?: string; title?: string }[]
  caption?: string[]
}

const CHART_BLOB = /^\/api\/projects\/[^/?#]+\/uploads\/[0-9a-f]{16}\/blob$/
const short = (v: unknown, max: number) => v === undefined || (typeof v === 'string' && v.length <= max)

/** The chart block's shape; a drawn chart must name its file, evidence and window. */
export function validChart(chart: unknown): chart is CheckedChart {
  if (!chart || typeof chart !== 'object' || Array.isArray(chart)) return false
  const c = chart as Partial<CheckedChart>
  if (!['drawn', 'not_drawn'].includes(c.status as string) || !Array.isArray(c.series) || c.series.length < 1
    || c.series.length > 8 || !short(c.reason, 64) || !short(c.title, 200)
    || c.series.some(s => !s || typeof s.series !== 'string' || s.series.length > 64
      || !['drawn', 'not_drawn'].includes(s.disposition) || !short(s.unit, 32) || !short(s.reason, 64)
      || !short(s.title, 200) || (s.disposition === 'not_drawn' && typeof s.title !== 'string'))
    || (c.caption !== undefined && (!Array.isArray(c.caption) || c.caption.length > 12
      || c.caption.some(line => typeof line !== 'string' || line.length > 400)))) return false
  if (c.status === 'not_drawn') return c.series.every(s => s.disposition === 'not_drawn')
  const w = c.window
  return typeof c.download_url === 'string' && CHART_BLOB.test(c.download_url)
    && typeof c.file_id === 'string' && /^[0-9a-f]{16}$/.test(c.file_id) && c.download_url.includes(`/${c.file_id}/`)
    && typeof c.png_sha256 === 'string' && /^[0-9a-f]{64}$/.test(c.png_sha256)
    && typeof c.evidence_id === 'string' && c.evidence_id.length <= 64 && short(c.filename, 180)
    && !!w && typeof w === 'object' && short(w.start ?? undefined, 64) && short(w.end ?? undefined, 64)
    && Number.isInteger(w.snapshots) && w.snapshots >= 1 && w.snapshots <= 1200
    && c.series.some(s => s.disposition === 'drawn')
}

const REVIEW_STATUSES = new Set(['not_required', 'passed', 'failed', 'unavailable',
  'withheld', 'withheld_budget', 'withheld_disabled', 'withheld_invalid_draft',
  'withheld_limit', 'withheld_tool_attempt', 'withheld_usage', 'withheld_schema',
  'withheld_incomplete', 'withheld_failure', 'withheld_timeout'])

export interface ApprovedAnswerFrame {
  version: 1
  answer_id: string
  turn_id: string
  verdict: 'passed' | 'limited'
  receipt: AnswerReceipt
}

const SECTION_SLOT_KEYS = new Set(['metric', 'disposition', 'reason', 'valid_snapshots', 'requested_snapshots',
  'excluded_indices', 'partial_value', 'entity_id', 'component_class'])

/** Policy "4" (issue 10 S6a) carries one to five sections of one to twenty entity slots each. */
function validSections(sections: unknown): boolean {
  return Array.isArray(sections) && sections.length >= 1 && sections.length <= 5 && sections.every(e => {
    if (!e || typeof e !== 'object' || Array.isArray(e)) return false
    const section = e as Record<string, unknown>
    const slots = section.result_slots
    return Object.keys(section).length === 2 && 'heading' in section
      && (section.heading === null || text(section.heading, 64))
      && Array.isArray(slots) && slots.length >= 1 && slots.length <= 20 && slots.every(v => {
        if (!v || typeof v !== 'object' || Array.isArray(v)) return false
        const slot = v as Record<string, unknown>
        return Object.keys(slot).every(k => SECTION_SLOT_KEYS.has(k))
          && text(slot.entity_id, 128) && text(slot.component_class, 64) && text(slot.metric, 64)
          && typeof slot.disposition === 'string' && ['answered', 'unavailable'].includes(slot.disposition)
          && (slot.reason == null || (typeof slot.reason === 'string' && slot.reason.length <= 4096))
          && [slot.valid_snapshots, slot.requested_snapshots].every(n => n == null || count(n, 0, 512))
      })
  })
}

/** The summary of a receipt with a required warning slot; the evidence card and the outcome card share it. */
export const WARNED_LABEL = 'Request incomplete: warning'

/** Whether a receipt carries a required warning slot (policy "5", AA-13). */
export function hasWarning(receipt: Pick<AnswerReceipt, 'result_slots'>): boolean {
  return receipt.result_slots?.some(s => s.disposition === 'warning') === true
}

type ResultSlot = NonNullable<AnswerReceipt['result_slots']>[number]

/** Plain text per warning reason code (the code before " (k of n …)", `ac_branch_calculations` and `assurance_records.RUN_WARNING_STATE`). */
const WARNING_TEXT: Record<string, (excluded: number, total: number) => string> = {
  ac_pf_not_converged: (x, n) => `AC power flow did not converge for ${x} of ${n} snapshots in the window.`,
  ac_pf_convergence_unknown: (x, n) => `AC power flow convergence is unknown for ${x} of ${n} snapshots in the window.`,
  // AA-25: a run's key results (`run-metrics/2`), the run's AC power flow after LOPF.
  partly_converged: (x, n) => `the run's AC power flow did not converge for ${x} of ${n} snapshots.`,
}
export const WARNING_REASON_CODES = Object.keys(WARNING_TEXT)

/** What the values cover, where it is not every value of a window (AA-25): a run's
 * key results mix LOPF numbers over every snapshot with AC power-flow ones. */
const COVER_TEXT: Record<string, (kept: number, total: number) => string> = {
  partly_converged: (k, n) => `Results from the AC power flow cover ${k} of ${n} snapshots.`,
}

/** "Warning: <what is excluded>. The values cover k of n snapshots." for one warning slot. */
export function warningText(slot: ResultSlot): string {
  const total = slot.requested_snapshots ?? 0
  const kept = slot.valid_snapshots ?? 0
  const code = (slot.reason ?? '').split(' ')[0]
  const text = WARNING_TEXT[code]
  const what = text ? text(total - kept, total) : `${total - kept} of ${total} snapshots in the window are excluded.`
  const cover = COVER_TEXT[code]?.(kept, total) ?? `The values cover ${kept} of ${total} snapshots.`
  return `Warning: ${what} ${cover}`
}

/** Policy "5" (AA-13): the warning slots come first, each names what it excludes, and the request is incomplete. */
function validWarned(receipt: Partial<AnswerReceipt>): boolean {
  const slots = receipt.result_slots
  if (!Array.isArray(slots) || receipt.request_complete !== false) return false
  const warned = slots.map(s => s?.disposition === 'warning')
  const count = warned.filter(Boolean).length
  return count > 0 && warned.slice(0, count).every(Boolean)
    && slots.slice(0, count).every(s => typeof s.reason === 'string' && s.reason.length > 0
      && Array.isArray(s.excluded_indices) && s.excluded_indices.length > 0)
}

export function parseApproval(value: Record<string, unknown>): ApprovedAnswerFrame | null {
  const receipt = value.receipt as Partial<AnswerReceipt> | null
  const scope = receipt?.request_scope
  if (value.version !== 1 || typeof value.answer_id !== 'string' || !value.answer_id
    || value.answer_id.length > 128
    || typeof value.turn_id !== 'string' || !value.turn_id
    || value.turn_id.length > 128
    || typeof value.verdict !== 'string' || !['passed', 'limited'].includes(value.verdict) || !receipt
    || typeof receipt.content_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(receipt.content_sha256)
    || !(receipt.policy_version === '1' ? receipt.derived === undefined && receipt.predicates === undefined
      : receipt.policy_version === '2' ? receipt.predicates === undefined && validDerived(receipt.derived)
      : receipt.policy_version === '3' ? validPredicates(receipt.predicates)
        && (receipt.derived === undefined || validDerived(receipt.derived))
      : receipt.policy_version === '5' ? receipt.derived === undefined && receipt.predicates === undefined
        && validWarned(receipt)
      : receipt.policy_version === '4' && receipt.derived === undefined && receipt.predicates === undefined
        && receipt.result_slots === undefined && validSections(receipt.sections))
    || (receipt.policy_version !== '4' && receipt.sections !== undefined)
    || typeof receipt.reviewer_status !== 'string' || !REVIEW_STATUSES.has(receipt.reviewer_status)
    || (receipt.request_complete !== undefined && typeof receipt.request_complete !== 'boolean')
    || (scope !== undefined && (!scope || typeof scope !== 'object' || Array.isArray(scope)
      || typeof scope.profile !== 'string' || scope.profile.length > 64
      || ['entity_id', 'project_id', 'start', 'end'].some(k => {
        const v = scope[k as keyof typeof scope]
        return v !== undefined && (typeof v !== 'string' || v.length > 128)
      }) || (scope.retain !== undefined && typeof scope.retain !== 'boolean')
      || (scope.cost_basis !== undefined && (!scope.cost_basis || typeof scope.cost_basis !== 'object'
        || Array.isArray(scope.cost_basis) || scope.cost_basis.currency !== 'EUR'
        || !Number.isInteger(scope.cost_basis.price_year) || scope.cost_basis.price_year < 1900 || scope.cost_basis.price_year > 2200
        || typeof scope.cost_basis.annual_fixed_cost_fraction !== 'number'
        || !Number.isFinite(scope.cost_basis.annual_fixed_cost_fraction)
        || scope.cost_basis.annual_fixed_cost_fraction < 0 || scope.cost_basis.annual_fixed_cost_fraction > 1
        || Object.keys(scope.cost_basis).some(k => !['currency', 'price_year', 'annual_fixed_cost_fraction'].includes(k))))))
    || (receipt.result_slots !== undefined && (!Array.isArray(receipt.result_slots) || receipt.result_slots.length > 20
      || receipt.result_slots.some(s => !s || typeof s.metric !== 'string' || s.metric.length > 64
        || (typeof s.disposition !== 'string' || !['answered', 'unavailable', 'needs_clarification', 'warning'].includes(s.disposition))
        || (s.disposition === 'warning' && receipt.policy_version !== '5')
        || (s.excluded_indices !== undefined && (!Array.isArray(s.excluded_indices) || s.excluded_indices.length > 512
          || s.excluded_indices.some(v => typeof v !== 'string' || v.length > 64)))
        || (s.reason !== undefined && (typeof s.reason !== 'string' || s.reason.length > 4096))
        || [s.valid_snapshots, s.requested_snapshots].some(v => v !== undefined
          && (!Number.isInteger(v) || v < 0 || v > 512)))))
    || (receipt.chart !== undefined && !validChart(receipt.chart))
    || (receipt.navigation !== undefined && !validNavigation(receipt.navigation))
    || !['evidence_ids', 'checked_block_ids', 'limitations'].every(key => {
      const values = receipt[key as keyof AnswerReceipt]
      // A sectioned answer checks up to five sections of twenty blocks.
      const max = key === 'checked_block_ids' && receipt.policy_version === '4' ? 100 : 20
      return Array.isArray(values) && values.length <= max
        && values.every(v => typeof v === 'string' && v.length <= 4096)
    })) return null
  const clarifying = receipt.result_slots?.some(s => s.disposition === 'needs_clarification')
  if (clarifying && (value.verdict !== 'limited' || receipt.request_complete !== false
    || receipt.checked_block_ids!.length > 0 || receipt.evidence_ids!.length > 0
    || receipt.result_slots!.some(s => s.disposition !== 'needs_clarification'))) return null
  return value as unknown as ApprovedAnswerFrame
}

export async function verifyApprovedText(text: string, expected: string): Promise<boolean> {
  const bytes = new TextEncoder().encode(text)
  if (!text.trim() || bytes.byteLength > 64 * 1024 || !globalThis.crypto?.subtle) return false
  try {
    const hash = await crypto.subtle.digest('SHA-256', bytes)
    return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('') === expected
  } catch {
    return false
  }
}
