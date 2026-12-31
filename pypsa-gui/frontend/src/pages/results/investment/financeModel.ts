// The finance inputs form (IC P4 WP4.7a) and the investment-case report
// (WP4.7b) as pure functions, so every mapping is tested without a DOM.
//
// The form edits the loaded `FinanceInputs` in place of a copy: a key the user
// never touches keeps its stored shape (absent stays absent), so a save
// without edits PUTs exactly what was read. An empty input is `null` / absent —
// "not stated" (plan C12) — never 0. The server judges every combination; its
// 422 is mapped to the field it names (the WP3.7 pattern).
import { AGEING_KEY, ageingNote, ageingMissedWords, ageingWords } from './ageingWords'
import { listWords } from './businessCaseModel'
import { KPI_REASON } from './businessCaseReport'
import type {
  CashflowLine, FinanceInputs, InvestmentCaseReportPayload, InvestmentCaseStudy, IcSectionState,
} from '../../../api/types'
import type { CompletenessRow } from '../../../components/CompletenessChips'
import type { FlowSectionId } from '../../../api/flow'
import { fmtAmount } from './valueFlows'
import { money, signedMoney, SYMBOL } from '../../../utils/money'
import { figureName } from '../../../utils/figureWords'
import { fmtEnergy, joinFigure, kpiFigure } from '../../../utils/format'

/** The form's draft: a stored object, or a new one the server will judge. */
export type FinanceDraft = Partial<FinanceInputs> & Record<string, unknown>

export const NOT_STATED = 'not stated'
export const NOT_ESTABLISHED = 'not established'

// ── edits ────────────────────────────────────────────────────────────────

/** A copy of `obj` with `key` set; `undefined` removes the key. */
export function withKey<T extends object>(obj: T, key: string, value: unknown): T {
  const out = { ...obj } as Record<string, unknown>
  if (value === undefined) delete out[key]
  else out[key] = value
  return out as T
}

/** A number input's text: '' → null (not stated), never 0. What was typed is
 *  sent — 2.5 years is the server's to refuse, never truncated. */
export const numOrNull = (text: string): number | null => (text.trim() === '' ? null : Number(text))

export const numText = (v: unknown): string => (typeof v === 'number' ? String(v) : '')

/** "0.05" → 0.05; "0.05, 0.055" (any comma) → a list; '' → undefined (not
 *  stated); anything that is not numbers → null (invalid). */
export function parseRateOrList(text: string): number | number[] | undefined | null {
  const t = text.trim()
  if (!t) return undefined
  if (t.includes(',')) {
    const parts = t.split(',').map(x => x.trim()).filter(Boolean).map(Number)
    return parts.length && parts.every(Number.isFinite) ? parts : null
  }
  const n = Number(t)
  return Number.isFinite(n) ? n : null
}

/** A one-element list keeps a trailing comma so it re-parses as a list. */
export function rateOrListText(v: unknown): string {
  if (Array.isArray(v)) return v.length === 1 ? `${v[0]},` : v.join(', ')
  return typeof v === 'number' ? String(v) : ''
}

const pctOf = (x: number) => Number((x * 100).toPrecision(12))
const shareOf = (x: number) => Number((x / 100).toPrecision(12))

/** A rate or list of rates stored as shares, shown in % ("5, 5.5"); the stored value is unchanged. */
export function pctListText(v: unknown): string {
  return rateOrListText(Array.isArray(v) ? v.map(x => (typeof x === 'number' ? pctOf(x) : x)) : typeof v === 'number' ? pctOf(v) : v)
}

/** The inverse of `pctListText`: text in % to shares (null: not numbers). */
export function parsePctList(text: string): number | number[] | undefined | null {
  const r = parseRateOrList(text)
  return Array.isArray(r) ? r.map(shareOf) : typeof r === 'number' ? shareOf(r) : r
}

/** "1, 0" → [1, 0]; '' → []; not numbers → null. */
export function parseNumberList(text: string): number[] | null {
  const parts = text.split(/[\s,]+/).filter(Boolean).map(Number)
  return parts.every(Number.isFinite) ? parts : null
}

/** A tri-state (bool | null) select value. */
export const triText = (v: unknown) => (v === true ? 'yes' : v === false ? 'no' : '')
export const triValue = (t: string): boolean | null => (t === 'yes' ? true : t === 'no' ? false : null)

// ── the server's 422, by field ───────────────────────────────────────────

/** `['body', 'finance', 'debt', 0, 'rate']` → `debt.0.rate`; a model-level
 *  error (`['body', 'finance']`) → '' (the form's). */
export function errorKey(loc: Array<string | number>): string {
  const rest = [...loc]
  if (rest[0] === 'body') rest.shift()
  if (rest[0] === 'finance') rest.shift()
  return rest.join('.')
}

const BOUND_LABELS: Array<[RegExp, string]> = [
  [/(^|\.)upfront_fee$/, 'Upfront fee'], [/(^|\.)commitment_fee$/, 'Commitment fee'],
  [/(^|\.)max_gearing$/, 'Maximum gearing'], [/(^|\.)gearing$/, 'Gearing'],
  [/^state_rate$/, 'State / provincial rate'],
]

/** The server's bounds on shares, said in % with the field first (the stored value stays a share).
 *  Any other message is returned as it came. */
export function shareBoundWords(key: string, msg: string): string {
  const m = msg.replace(/^Value error, /, '')
  if (/incentive_rate_above_one/.test(m)) return 'Incentive rate: at most 100 % of the eligible basis.'
  const asset = m.match(/^degradation for '([^']*)' must be rates in \[0, 1\)/)
  if (asset) return `Degradation, ${asset[1]}: from 0 to under 100 % a year.`
  if (/must be rates in \[0, 1\)/.test(m)) return 'Degradation: from 0 to under 100 % a year.'
  if (/less than or equal to 1$/.test(m)) {
    const label = BOUND_LABELS.find(([re]) => re.test(key))?.[1]
    if (label) return `${label}: at most 100 %.`
  }
  return msg
}

/** A 422 `detail` by field key: pydantic's list of `{loc, msg}` (FastAPI's
 *  body validation), the route's `{code, message, errors: [{loc, msg}]}`, or
 *  a `{code, message}` / string refusal (the form's own, key ''). */
export function financeErrors(detail: unknown): Record<string, string[]> {
  const out: Record<string, string[]> = {}
  const push = (k: string, m: string) => { (out[k] ??= []).push(shareBoundWords(k, m)) }
  const list = (items: unknown[]) => {
    for (const e of items as Array<{ loc?: Array<string | number>; msg?: string } | string>) {
      if (typeof e === 'string') push('', e)
      else push(errorKey(e?.loc ?? []), String(e?.msg ?? 'invalid'))
    }
  }
  if (Array.isArray(detail)) {
    list(detail)
  } else if (typeof detail === 'string') {
    push('', detail)
  } else if (detail && typeof detail === 'object') {
    const d = detail as { code?: string; message?: string; loc?: Array<string | number>; field?: string
                          errors?: unknown }
    if (Array.isArray(d.errors) && d.errors.length) list(d.errors)
    else push(Array.isArray(d.loc) ? errorKey(d.loc) : (d.field ?? ''), d.message ?? d.code ?? 'refused')
  }
  return out
}

const under = (key: string, path: string) =>
  path === '' || key === path || key.startsWith(`${path}.`)

/** The errors at or under `path` that no path in `placed` claims (a field's
 *  own, or a section's leftovers once its fields took theirs). */
export function errorsFor(errors: Record<string, string[]>, path: string,
                          placed: string[] = []): string[] {
  return Object.entries(errors)
    .filter(([k]) => under(k, path) && !placed.some(p => under(k, p)))
    .flatMap(([k, msgs]) => msgs.map(m => (k === path || !k ? m : `${k.slice(path ? path.length + 1 : 0)}: ${m}`)))
}

// ── the report ───────────────────────────────────────────────────────────

type Obj = Record<string, unknown>
export const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v)

/** A value as a number, or null when it is not established (null, absent,
 *  the string "not_established", a `{value: null}` record). */
export function established(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v
  if (isObj(v) && 'value' in v) return established(v.value)
  return null
}

export function sectionOf(report: InvestmentCaseReportPayload | null | undefined,
                          name: string): IcSectionState | null {
  const s = report?.sections?.[name]
  return isObj(s) ? s as IcSectionState : null
}

export function payloadOf(report: InvestmentCaseReportPayload | null | undefined, name: string): Obj {
  const p = sectionOf(report, name)?.payload
  if (!isObj(p)) return {}
  // A payload may nest its metrics; both levels are read.
  return isObj(p.metrics) ? { ...p.metrics, ...p } : p
}

export type HeadlineKind = 'pct' | 'money' | 'ratio' | 'years' | 'price'

export interface Headline {
  id: string
  label: string
  kind: HeadlineKind
  value: number | null
  /** Why it is not established, when the report says. */
  note: string | null
  /** The report's own reason codes behind `note`, for its title (never the visible text). */
  noteCode?: string
  /** The question the figure answers, when two figures could be confused. */
  asks?: string
  /** A plain note on the figure itself (shown under it, muted). */
  aside?: string
  /** Why the figure does not exist at all (not that it is missing): shown as `n/a: <reason>`. */
  notApplicable?: string
}

interface HeadlineSpec {
  id: string; label: string; kind: HeadlineKind
  top?: string; section?: string; keys?: string[]
  /** Shown only when the report carries the key at all. */
  optional?: boolean
  /** Shown only when the report has storage (an LCOS block with assets). */
  storage?: boolean
  asks?: string
  /** `asks` of a case with a comparison site. */
  asksAdded?: string
}

/** The storage LCOS block of the project payload (owner decision 6), or null. */
function lcosBlock(payload: Obj): Obj | null {
  return isObj(payload.lcos) ? payload.lcos : null
}

function hasStorage(payload: Obj): boolean {
  const b = lcosBlock(payload)
  return !!b && isObj(b.assets) && Object.keys(b.assets).length > 0
}

/** The sizing leaves out tax, and its prices do not rise: neither NPV is what it maximises. */
export const SIZED_BEFORE_TAX = 'Sized before tax: the sizing finds the lowest yearly cost before tax. It does not aim for the highest NPV.'

export const BOTH_SIDES_AGE = 'Solar and wind that stand today age with and without the project, so ageing can raise this NPV.'

const WITHOUT_AGEING = 'Leaves out the ageing of solar and wind, because its effect is not known. It is not the NPV.'

export const HEADLINES: HeadlineSpec[] = [
  { id: 'project_irr_pre_tax', label: figureName('project_irr_pre_tax'), kind: 'pct',
    top: 'project_irr_pre_tax', section: 'project', keys: ['project_pre_tax_irr'] },
  { id: 'project_irr_post_tax', label: figureName('project_irr'), kind: 'pct',
    top: 'project_irr_post_tax', section: 'project', keys: ['project_post_tax_irr'] },
  { id: 'project_npv_pre_tax', label: figureName('project_npv_pre_tax'), kind: 'money', optional: true,
    section: 'project', keys: ['project_pre_tax_npv'], asks: SIZED_BEFORE_TAX },
  { id: 'project_npv_pre_tax_no_end_value', label: figureName('project_npv_pre_tax_no_end_value'), kind: 'money', optional: true,
    section: 'project', keys: ['project_pre_tax_npv_without_end_value'] },
  { id: 'npv_at_wacc', label: figureName('project_npv'), kind: 'money',
    top: 'npv_at_wacc', section: 'project', keys: ['project_post_tax_npv'] },
  { id: 'project_npv_no_end_value', label: figureName('project_npv_no_end_value'), kind: 'money', optional: true,
    section: 'project', keys: ['project_post_tax_npv_without_end_value'] },
  { id: 'project_npv_pre_tax_without_ageing', label: 'Project NPV before tax, without ageing', kind: 'money',
    optional: true, section: 'project', keys: ['project_pre_tax_npv_without_ageing'], asks: WITHOUT_AGEING },
  { id: 'project_npv_pre_tax_no_end_value_without_ageing', label: 'Project NPV before tax, without end value and without ageing', kind: 'money',
    optional: true, section: 'project', keys: ['project_pre_tax_npv_without_end_value_without_ageing'], asks: WITHOUT_AGEING },
  { id: 'npv_at_wacc_without_ageing', label: 'Project NPV after tax, without ageing', kind: 'money',
    optional: true, section: 'project', keys: ['project_post_tax_npv_without_ageing'], asks: WITHOUT_AGEING },
  { id: 'project_npv_no_end_value_without_ageing', label: 'Project NPV after tax, without end value and without ageing', kind: 'money',
    optional: true, section: 'project', keys: ['project_post_tax_npv_without_end_value_without_ageing'], asks: WITHOUT_AGEING },
  { id: 'equity_npv_without_ageing', label: 'Equity NPV after tax, without ageing', kind: 'money',
    optional: true, section: 'project', keys: ['equity_post_tax_npv_without_ageing'], asks: WITHOUT_AGEING },
  { id: 'equity_irr_pre_tax', label: figureName('equity_irr_pre_tax'), kind: 'pct',
    section: 'project', keys: ['equity_pre_tax_irr', 'equity_irr_pre_tax'] },
  { id: 'equity_irr_post_tax', label: figureName('equity_irr'), kind: 'pct',
    section: 'project', keys: ['equity_post_tax_irr', 'equity_irr_post_tax'] },
  { id: 'equity_npv_post_tax', label: figureName('equity_npv'), kind: 'money',
    section: 'project', keys: ['equity_post_tax_npv', 'equity_npv_post_tax'] },
  { id: 'lifecycle_npv', label: 'Lifecycle-cost NPV (total, not incremental)', kind: 'money',
    section: 'project', keys: ['lifecycle_npv', 'lifecycle_cost_npv'] },
  { id: 'payback_years', label: figureName('payback_years'), kind: 'years',
    section: 'project', keys: ['payback_years', 'payback'] },
  { id: 'min_dscr', label: 'Minimum DSCR', kind: 'ratio', top: 'min_dscr', section: 'debt', keys: ['min_dscr'] },
  { id: 'avg_dscr', label: 'Average DSCR', kind: 'ratio', top: 'avg_dscr', section: 'debt', keys: ['avg_dscr'] },
  { id: 'llcr', label: 'LLCR', kind: 'ratio', top: 'llcr', section: 'debt', keys: ['llcr'] },
  { id: 'plcr', label: 'PLCR', kind: 'ratio', top: 'plcr', section: 'debt', keys: ['plcr'] },
  { id: 'lcoe', label: figureName('lcoe_nominal'), kind: 'price',
    top: 'lcoe_finance_consistent_eur_per_mwh', section: 'project', keys: ['lcoe_nominal_per_mwh'],
    // WALK-IMPROVE-1 (a): the two break-even prices answer different questions.
    asks: 'Break-even for all output: one price for every MWh generated that repays every cost at the case’s finance terms, with no other revenue.',
    asksAdded: 'Break-even for the added output: one price for every MWh the investment adds over the comparison site that repays the cost it adds, at the case’s finance terms.' },
  { id: 'lcoe_real', label: figureName('lcoe_real'), kind: 'price', section: 'project',
    keys: ['lcoe_real_per_mwh'], optional: true },
  { id: 'lcos', label: 'Storage LCOS (charging included, nominal)', kind: 'price', section: 'project',
    keys: ['lcos_nominal_per_mwh'], storage: true },
  { id: 'lcos_real', label: 'Storage LCOS (real)', kind: 'price', section: 'project',
    keys: ['lcos_real_per_mwh'], storage: true },
  { id: 'ppa_price', label: 'Solved PPA price for the target IRR', kind: 'price',
    top: 'ppa_price_for_target_irr_eur_per_mwh', section: 'project', keys: ['solved_ppa_price'],
    asks: 'Break-even for the PPA alone: the PPA’s price that reaches the target equity IRR, with the market sales and other revenue kept as they are.' },
]

/** The LCOE divides by the added electricity (E5-02): a report with the reason's key and a comparison site. */
function dividesAdded(payload: Obj): boolean {
  return 'lcoe_not_established' in payload && payload.has_counterfactual === true
}

/** The line under an NPV that only the end value lifts above 0 (END-VALUE-1): both signs are then told apart. */
export const ABOVE_ZERO_BY_END_VALUE = 'Above 0 only because equipment still has value after the last study year.'
export const endValueCarries = (npv: number | null | undefined, bare: number | null | undefined): string | undefined =>
  npv != null && bare != null && npv > 0 && bare < 0 ? ABOVE_ZERO_BY_END_VALUE : undefined

export function headlines(report: InvestmentCaseReportPayload): Headline[] {
  const top = report as Obj
  const out: Headline[] = []
  for (const h of HEADLINES) {
    const payload = h.section ? payloadOf(report, h.section) : {}
    const hasTop = !!h.top && h.top in top
    const key = (h.keys ?? []).find(k => k in payload)
    if (h.optional && !hasTop && !key) continue
    if (h.storage && !hasStorage(payload)) continue
    // The report's own headline wins, a null one included (it is not
    // established — a section number never overrides it); the section payload
    // fills only a headline the export view does not carry.
    const raw = hasTop ? top[h.top!] : key ? payload[key] : null
    const value = established(raw)
    // An NPV without end value that is missing too says nothing more than the NPV above it (END-VALUE-1).
    if (value === null && h.id.endsWith('_no_end_value')) continue
    let note: string | null = null
    if (value === null) {
      const sec = h.section ? sectionOf(report, h.section) : null
      note = (isObj(raw) && typeof raw.reason === 'string' ? raw.reason : null)
        ?? (h.id === 'ppa_price' && typeof payload.solve_ppa_status === 'string' ? solvePpaStatusWords(payload.solve_ppa_status) : null)
        ?? (h.id.startsWith('lcoe') && typeof payload.lcoe_not_established === 'string'
          ? h.id === 'lcoe_real' ? 'for the same reason as above' : payload.lcoe_not_established : null)
        ?? (h.storage ? lcosReason(payload, h.id === 'lcos_real', lcosReasonWords) : null)
        ?? (sec && sec.status !== 'ok' ? sec.note ?? `the ${h.section} section is ${sec.status.replace(/_/g, ' ')}` : null)
    }
    const noteCode = value === null && h.storage && note !== null ? lcosReason(payload, h.id === 'lcos_real', r => r) : null
    // The debt ratios of an all-equity case: no tranche, so no figure to establish (as the business case says).
    const noDebt = value === null && h.section === 'debt'
      && Array.isArray(payloadOf(report, 'debt').tranches) && (payloadOf(report, 'debt').tranches as unknown[]).length === 0
    // No PPA price was asked for (the engine solves one only when the finance inputs ask): nothing to establish.
    const noPpaSolve = value === null && h.id === 'ppa_price' && 'solve_ppa_status' in payload && payload.solve_ppa_status == null
    // E5-21: an NPV or IRR ageing leaves unknown says why in words; the code goes to the title.
    const raw_note = note
    // The debt ratios only know their cash flow is missing; where ageing is why, they say so too.
    const projectFlags = payloadOf(report, 'project').flags
    const ageing = Array.isArray(projectFlags)
      ? projectFlags.find((x): x is string => typeof x === 'string' && x.startsWith(AGEING_KEY)) : undefined
    if (h.section === 'debt' && ageing && note?.includes('cfads_not_established')) note = ageingWords(ageing.slice(AGEING_KEY.length))
    else if (note !== null) note = ageingNote(note)
    out.push({ id: h.id, label: h.label, kind: h.kind, value, note,
      ...(noteCode ? { noteCode } : note !== raw_note ? { noteCode: raw_note! } : {}),
      ...(h.asks ? { asks: h.asksAdded && dividesAdded(payload) ? h.asksAdded : h.asks } : {}), ...(noDebt ? { notApplicable: KPI_REASON.no_debt } : noPpaSolve ? { notApplicable: PPA_NOT_ASKED } : {}) })
  }
  // H2e: "of which avoided CO2 cost" beside the NPV, when the case prices CO2
  // (gatekeeper Q1: lenders ask). Undiscounted over the horizon; a priced but
  // unknown figure is not established, never a 0.
  const cf = payloadOf(report, 'project').counterfactual
  if (isObj(cf) && cf.co2_priced === true) {
    const v = Array.isArray(cf.avoided_co2_cost) && cf.avoided_co2_cost.every(x => typeof x === 'number')
      ? (cf.avoided_co2_cost as number[]).reduce((a, x) => a + x, 0) : null
    const bareAt = out.findIndex(h => h.id === 'project_npv_no_end_value')
    const at = bareAt < 0 ? out.findIndex(h => h.id === 'npv_at_wacc') : bareAt
    out.splice(at < 0 ? out.length : at + 1, 0, {
      id: 'avoided_co2', label: 'Of which avoided CO2 cost (undiscounted, whole horizon)',
      kind: 'money', value: v, note: v === null ? 'a CO2 line is not established' : null })
  }
  // F4 (UX 2 on #1761): with no counterfactual the lifecycle-cost NPV is the
  // equity NPV (services/finance/engine.py nets nothing against it), so say
  // so beside the figure — only when the two figures do agree.
  const lc = out.find(h => h.id === 'lifecycle_npv')
  const eq = out.find(h => h.id === 'equity_npv_post_tax')
  if (lc && eq && lc.value !== null && eq.value !== null && hasNoCounterfactual(report)
      && Math.abs(lc.value - eq.value) < 0.5) {
    lc.aside = SAME_AS_EQUITY_NPV
  }
  for (const [id, bareId] of [['project_npv_pre_tax', 'project_npv_pre_tax_no_end_value'], ['npv_at_wacc', 'project_npv_no_end_value']]) {
    const npv = out.find(h => h.id === id)
    const line = endValueCarries(npv?.value, out.find(h => h.id === bareId)?.value)
    if (npv && line) npv.aside = line
  }
  // E5-21: the comparison site's own units age too, so ageing can raise the NPV: said once, beside it.
  const flagged = payloadOf(report, 'project').flags
  const after = out.find(h => h.id === 'npv_at_wacc')
  if (Array.isArray(flagged) && flagged.includes('ageing_on_both_sides') && after && after.value !== null) {
    after.aside = after.aside ? `${after.aside} ${BOTH_SIDES_AGE}` : BOTH_SIDES_AGE
  }
  // An IRR that hangs on its early income (IRR-NOTE-1) stands with its note below the other figures, never as the headline.
  const marked = out.filter(h => h.value !== null && irrNote(report, h.id) !== null)
  for (const h of marked) h.aside = irrNote(report, h.id)!
  return [...out.filter(h => !marked.includes(h)), ...marked]
}

/** The note beside an IRR that hangs on the income after a very small first payment (`irr_note.py`), else null. */
export function irrNote(report: InvestmentCaseReportPayload, id: string): string | null {
  const key = HEADLINES.find(h => h.id === id)?.keys?.[0]
  const notes = payloadOf(report, 'project').irr_notes
  const note = key?.endsWith('_irr') && isObj(notes) ? notes[key.slice(0, -'_irr'.length)] : null
  return typeof note === 'string' ? note : null
}

export const SAME_AS_EQUITY_NPV = 'Same as equity NPV: there is no counterfactual.'

/** The report says the case compares with nothing (no counterfactual). */
export function hasNoCounterfactual(report: InvestmentCaseReportPayload): boolean {
  const p = payloadOf(report, 'project')
  return p.has_counterfactual === false || (isObj(p.counterfactual) && p.counterfactual.present === false)
}

/** Why an LCOS is not established: the nominal one reads the block's reasons
 *  but the real-only ones (`real_not_established:*`); the real one reads all. */
function lcosReason(payload: Obj, real: boolean, words: (reason: string) => string): string | null {
  const reasons = lcosBlock(payload)?.reasons
  if (!Array.isArray(reasons)) return null
  const shown = reasons.map(String).filter(r => real || !r.startsWith('real_not_established'))
  return shown.length ? shown.map(words).join('; ') : null
}

/** What a reason with no words of its own says; its code goes to a title, never the text (UX rule c). */
export const UNDESCRIBED_REASON = 'a reason with no description yet'

/** Every reason lcos.py gives for a storage LCOS it does not establish, in words (IBA-02). */
const LCOS_REASON_WORDS: Record<string, (tail: string) => string> = {
  wacc_nominal_missing: () => 'no nominal discount rate (WACC) is stated',
  degradation_missing: v => `no degradation rate is stated for ${assetLabel(v)}`,
  charging_cost_not_established: v => `the charging cost of ${assetLabel(v)} is not established`,
  escalation_missing: v => `no escalation rate is stated for ${v.replace(/_/g, ' ')} costs`,
  om_not_established: v => `the operating cost ${v.replace(/_/g, ' ')} is not established`,
  capex_not_established: () => 'the investment cost is not established',
  overnight_cost_missing: v => `no investment cost is stated for ${assetLabel(v)}`,
  terminal_needs_part_lifetimes: v => `the value of ${assetLabel(v)} at the end of the case needs its parts' lifetimes`,
  terminal_part_unknown: v => {
    const split = v.lastIndexOf(':')
    return `the lifetime of ${assetLabel(v.slice(0, split))}, ${v.slice(split + 1).replace(/_/g, ' ')}, is not known`
  },
  terminal_needs_lp_rate: () => "the value at the end of the case needs the optimisation's discount rate",
  terminal_needs_inflation: () => 'the value at the end of the case needs an inflation rate',
  terminal_rate_unusable: () => 'the inflation is above the discount rate, so the value at the end of the case has no usable rate',
  no_discharge: v => `${assetLabel(v)} does not discharge in the solved dispatch`,
  real_not_established: v => v === 'inflation_missing' ? 'the real figure needs an inflation rate' : UNDESCRIBED_REASON,
}

/** The LCOS reasons that have words (a test holds them to lcos.py's list, written out by hand). */
export const LCOS_REASON_KEYS: ReadonlySet<string> = new Set(Object.keys(LCOS_REASON_WORDS))

/** One LCOS reason in words; one with none says so, and its code stays in the row's title. */
function lcosReasonWords(reason: string): string {
  const colon = reason.indexOf(':')
  const words = LCOS_REASON_WORDS[colon < 0 ? reason : reason.slice(0, colon)]
  return words ? words(colon < 0 ? '' : reason.slice(colon + 1)) : UNDESCRIBED_REASON
}

const PPA_NOT_ASKED = 'no PPA price was asked for. Ask for one under Solve for a PPA price in the finance inputs.'

/** Why the solved PPA price is not established, in words (the engine's `solve_ppa_status`). */
const SOLVE_PPA_STATUS_WORDS: Record<string, string> = {
  solve_ppa_ambiguous_contract: 'the case has more than one owner-sold PPA: name the one to solve in the finance inputs',
  solve_ppa_contract_not_found: 'no PPA with that name is in the case',
  solve_ppa_not_linear: 'that contract is not a fixed-price PPA, so its price cannot be solved',
  solve_ppa_not_owner_sold: 'that contract is not sold by the owner',
  solve_ppa_needs_redispatch: 'that contract changes the dispatch, so its price needs a new optimisation',
  solve_ppa_price_unknown: 'that contract states no price to solve',
  solve_ppa_cash_not_established: 'the cash flow is not established',
  solve_ppa_no_root: 'no price reaches the target IRR',
  solve_ppa_irr_ambiguous: 'more than one price reaches the target IRR',
}

function solvePpaStatusWords(status: string): string {
  const colon = status.indexOf(':')
  const head = colon < 0 ? status : status.slice(0, colon)
  const tail = colon < 0 ? '' : status.slice(colon + 1)
  if (head === 'solve_ppa_no_root' && tail === 'target_met_at_zero_price') return 'the target IRR is met even at a zero price'
  return SOLVE_PPA_STATUS_WORDS[head] ?? UNDESCRIBED_REASON
}

/** The price basis in words ("real basis, 2020 EUR", or "nominal basis, costs in
 *  real 2027 EUR (2020 price data)"; GS Q6), or null when
 *  the report states none. */
export function basisStatement(report: InvestmentCaseReportPayload): string | null {
  const v = payloadOf(report, 'project').basis_statement
  return typeof v === 'string' && v ? v : null
}

/** The keys the headline row already shows, so a section's detail omits them. */
export const HEADLINE_KEYS = new Set(HEADLINES.flatMap(h => h.keys ?? []))

/** The case's currency as the project section states it ("EUR", "USD"), or null. */
export function reportCurrency(report: InvestmentCaseReportPayload): string | null {
  const v = payloadOf(report, 'project').currency
  return typeof v === 'string' && v ? v : null
}

/** A headline figure in words. Money reads in the one money notation, "-€ 2.4 m" (te-e2e 52,
 *  UX-RULES-1107); the case's currency, EUR when the report states none. */
export function fmtHeadline(kind: HeadlineKind, v: number | null, currency?: string | null): string {
  if (v === null) return NOT_ESTABLISHED
  switch (kind) {
    case 'money': return signedMoney(v, currency || 'EUR')
    case 'pct': return `${(v * 100).toFixed(2)} %`
    case 'ratio': return `${v.toFixed(2)}×`
    case 'years': return `${v.toFixed(1)} years`
    // PRICE-TILE-1: "€ 413.2/MWh", rounded as the LCOE tile rounds it.
    case 'price': {
      const sym = SYMBOL[currency || 'EUR'] ?? currency ?? '€'
      return joinFigure(kpiFigure(String(v), '€/MWh')).replace('€', sym)
    }
    default: return fmtAmount(v)
  }
}

export type GateState = 'consistent' | 'differs' | 'not_established'

/** The WACC gate (plan C10): `true` consistent, `false` differs, `null` /
 *  absent not established — never read as consistent. */
export function waccGate(report: InvestmentCaseReportPayload): GateState {
  const v = report.gates && 'wacc_vs_discount_rate_consistent' in report.gates
    ? report.gates.wacc_vs_discount_rate_consistent : report.wacc_vs_discount_rate_consistent
  return v === true ? 'consistent' : v === false ? 'differs' : 'not_established'
}

/** The gate's legs (`discount_rate`, `asset_rates`, `inflation`) where the
 *  gates section carries them. */
export function gateLegs(report: InvestmentCaseReportPayload): Array<[string, string]> {
  const p = payloadOf(report, 'gates')
  const block = isObj(p.wacc) ? p.wacc : p
  const legs = isObj(block.legs) ? block.legs : null
  if (!legs) return []
  return Object.entries(legs).map(([k, v]) => [k.replace(/_/g, ' '),
    v == null ? NOT_ESTABLISHED : String(v)])
}

const percent = (v: number) => `${Number((v * 100).toFixed(4))} %`

/** Why the sizing and the finance inputs count price rises differently (REAL-RATE-1), from the
 *  record of the solve the case was built on; nothing when that record states no inflation. */
export interface InflationNote { text: string; fix: 'finance_inputs' | 'inflation_rate' }

export function inflationNotes(report: InvestmentCaseReportPayload): InflationNote[] {
  const p = payloadOf(report, 'gates')
  const block = isObj(p.wacc) ? p.wacc : p
  const legs = isObj(block.legs) ? block.legs : {}
  const values = isObj(block.values) ? block.values : {}
  const sizing = values.lp_inflation_rate, finance = values.inflation
  const out: InflationNote[] = []
  if (legs.inflation === 'differs' && typeof sizing === 'number') {
    out.push({ fix: 'finance_inputs', text: typeof finance === 'number'
      ? `Sizing used ${percent(sizing)} inflation and the finance inputs use ${percent(finance)}, so the two count price rises differently. Set both to the same value, then solve again.`
      : `Sizing used ${percent(sizing)} inflation and the finance inputs state none, so the two count price rises differently. Set both to the same value, then solve again.` })
  }
  if (legs.annuity_basis === 'differs' && typeof sizing === 'number' && sizing > 0) {
    out.push({ fix: 'inflation_rate', text: 'These results were sized without taking inflation out of the discount rate, so the yearly cost of each investment is higher than with the way the app counts now. Change it beside the inflation rate, then solve again.' })
  }
  return out
}

/** The incremental-vs-counterfactual statement (plan C13) as the report
 *  states it, or null when it states none. */
export function counterfactualStatement(report: InvestmentCaseReportPayload): string | null {
  const p = payloadOf(report, 'project')
  for (const k of ['counterfactual_statement', 'incremental_statement', 'statement']) {
    if (typeof p[k] === 'string' && p[k]) return p[k] as string
  }
  const cf = p.counterfactual
  if (typeof cf === 'string' && cf) return cf
  if (isObj(cf)) {
    for (const k of ['statement', 'description', 'basis']) {
      if (typeof cf[k] === 'string' && cf[k]) return cf[k] as string
    }
  }
  if (p.has_counterfactual === true) {
    return 'This case has a counterfactual: the returns are on the owner\'s cash minus the site\'s supply '
      + 'cost without the owner\'s assets (the counterfactual net is in the project detail).'
  }
  if (p.has_counterfactual === false) {
    return 'This case has no counterfactual: the owner is not the site party that pays the bill, so the '
      + 'returns are on the owner\'s own cash.'
  }
  return null
}

/** Every string flag the report's sections carry, deduplicated. */
export function reportFlags(report: InvestmentCaseReportPayload, section: string): string[] {
  const p = payloadOf(report, section)
  const flags = [p.flags, isObj(p.counterfactual) ? p.counterfactual.flags : undefined]
    .flatMap(f => (Array.isArray(f) ? f : [])).filter((x): x is string => typeof x === 'string')
  return [...new Set(flags)]
}

/** Counterfactual flags under which the incremental figures compare against a
 *  site that could not run (review of #283), in display order, each with its
 *  plain sentence. */
const BASELINE_CAVEATS: [string, string][] = [
  ['counterfactual_exceeds_connection',
   'The comparison site without the investment draws more than the connection can carry in '
   + 'some hours, and no value of lost load is set to price the excess: it could not run as '
   + 'modelled, so the NPV, IRR and payback compare against an impossible baseline. Read them '
   + 'with care.'],
  ['counterfactual_shed_at_voll',
   'The comparison site without the investment cannot import all of its load: the load above '
   + 'its connection is shed and valued at the value of lost load, so the NPV, IRR and payback '
   + 'count that shed as a cost the investment avoids.'],
  // H2e: the comparison buys a non-electric load, and a CO2 price applies.
  ['counterfactual_buys',
   'The comparison site without the investment buys the energy of its non-electric load (grey '
   + 'hydrogen, say) at the stated reference price: the NPV, IRR and payback count that purchase '
   + 'as a cost the investment avoids.'],
  ['co2_price_period',
   'A CO2 price is applied: the comparison counts the certificate cost of what it buys (and of '
   + 'grid imports, on both sides, when a grid intensity is set) as cash the site would otherwise '
   + 'pay. It is additional to any carbon cost already in the tariff or the wholesale price.'],
  ['counterfactual_exceeds_supply',
   'The comparison site without the investment needs more than its grid supply can deliver in '
   + 'some hours: it could not run as modelled, so the NPV, IRR and payback compare against an '
   + 'impossible baseline. Read them with care.'],
]

/** The caveats to show beside the headline figures: one per baseline flag
 *  the project section carries. */
export function baselineCaveats(report: InvestmentCaseReportPayload): string[] {
  const flags = new Set(reportFlags(report, 'project'))
  // A flag matches its key alone or with a `:<value>` suffix (counterfactual_shed_at_voll:<MWh>).
  const has = (key: string) => [...flags].some(f => f === key || f.startsWith(`${key}:`))
  return BASELINE_CAVEATS.filter(([f]) => has(f)).map(([, text]) => text)
}

/** `built_without_owner:<asset>:<currency>:<purchase cost>`; an asset name may contain ':'. With `_total` the case
 *  compares with no site, so the savings are not on two sides. */
const WITHOUT_OWNER_KEYS = ['built_without_owner', 'built_without_owner_total']
const WITHOUT_OWNER = /^built_without_owner(_total)?:(.*):([^:]*):([^:]*)$/s
/** Half of a surrogate pair, which no file can carry, and the characters a Word file cannot hold. */
const UNWRITABLE = /\p{Surrogate}/u
// eslint-disable-next-line no-control-regex
const CONTROL = /[\x00-\x1f\x7f\ufffe\uffff]/g
/** The first `max` characters, counted as the backend counts them. */
const cutText = (text: string, max: number, more = '') => {
  const all = [...text]
  return all.length > max ? all.slice(0, max).join('') + more : text
}

/** The built assets no owner entry names, whose purchase cost the case leaves out, in one sentence; null when there is
 *  none. The workbooks, the Word report and the assistant say the same (backend services/finance/without_owner.py;
 *  `builtWithoutOwner.json` pins both). A stored report can come from a file, so its flags are read as there: only
 *  texts, a cost that is no whole amount as not entered, names cut. */
export function withoutOwnerWords(flags: unknown): string | null {
  const texts = (Array.isArray(flags) ? flags : []).filter((f): f is string => typeof f === 'string' && !UNWRITABLE.test(f))
  const items = [...new Set(texts)].map(f => WITHOUT_OWNER.exec(f)).filter(m => m !== null)
    .map(m => [m[1], ...m.slice(2).map(part => part.replace(CONTROL, ' '))])
    .map(([total, asset, currency, cost]) => ({
      total, name: `“${cutText(assetLabel(asset), 80, '…')}”`,
      cost: /^-?[0-9]{1,18}$/.test(cost) ? money(Number(cost), cutText(currency, 10)) : null,
    }))
  if (items.length === 0) return null
  const [{ name, cost }] = items
  const many = items.length > 1, its = many ? 'their' : 'its'
  const built = many
    ? `${listUpToFive(items.map(i => `${i.name} (${i.cost ?? 'no purchase cost entered'})`))} are built but have no owner set. `
      + 'This investment case leaves out their purchase costs.'
    : cost ? `${name} is built but has no owner set. This investment case leaves out its purchase cost of ${cost}.`
      : `${name} is built but has no owner set and no purchase cost entered. This investment case leaves out what it cost to buy.`
  const both = items.some(i => i.total) ? '' : ` The project and equity NPV and IRR also leave out what ${many ? 'they save or earn'
    : 'it saves or earns'}, so they can be too low or too high.`
  return `${built}${both} Choose ${its} owner in Commercial & parties, under Parties, Asset owners, `
    + `then check ${its} start date (COD) and degradation in the finance inputs.`
}

/** What the incremental figures are compared with, in a sentence, and the
 *  baseline's notes (owner decision 2026-10-15); null when the report says
 *  nothing about it. */
export function counterfactualBasis(report: InvestmentCaseReportPayload):
  { basis: string; text: string; notes: string[] } | null {
  const cf = payloadOf(report, 'project').counterfactual
  if (!isObj(cf) || typeof cf.basis !== 'string' || !cf.basis) return null
  const sentence = cf.basis.charAt(0).toUpperCase() + cf.basis.slice(1)
  return {
    basis: typeof cf.counterfactual_basis === 'string' ? cf.counterfactual_basis : 'analytic',
    text: sentence.endsWith('.') ? sentence : `${sentence}.`,
    notes: Array.isArray(cf.notes) ? cf.notes.filter((x): x is string => typeof x === 'string') : [],
  }
}

/** What the island capability would have to be worth for the case to break
 *  even, in a sentence (owner decision 2026-10-15); null when not stated. */
export function islandBreakeven(report: InvestmentCaseReportPayload): string | null {
  const be = payloadOf(report, 'project').island_breakeven
  return isObj(be) && typeof be.text === 'string' && be.text ? be.text : null
}

/** Plain chip labels for the report sections (UX assessment Q7). */
const SECTION_LABELS: Record<string, string> = {
  design: 'Design', commercial: 'Commercial', dispatch_modes: 'Dispatch modes',
  participants: 'Participants', project: 'Project', debt: 'Debt', tax: 'Tax',
  tax_equity: 'Tax equity', uncertainty: 'Uncertainty', gates: 'Gates',
}

export function completenessRows(report: InvestmentCaseReportPayload): CompletenessRow[] {
  return Object.entries(report.completeness ?? {}).map(([name, status]) => ({
    name, status: String(status ?? 'not_established'),
    label: SECTION_LABELS[name] ?? name.replace(/_/g, ' '),
    note: sectionOf(report, name)?.note ?? null,
  }))
}

// ── the cashflow table (year × stream) ───────────────────────────────────

export interface CashflowPivot {
  years: number[]
  columns: string[]
  /** year → column → summed amount; a missing cell has no line. */
  cells: Record<number, Record<string, number>>
  totals: Record<number, number>
  /** year → the columns holding a line whose amount is NOT established (the
   *  report lists them apart: a cashflow line's amount is a number). Such a
   *  cell reads "not established", never "–" or a partial sum (P4 gate B2). */
  unknown: Record<number, string[]>
}

interface MissingLine { value_stream?: string | null; source?: string | null;
                        years?: number[] | null }

/** A counterfactual line (source `counterfactual:*`): the supply cost the
 *  site would pay without the investment, NEGATED — returns are on the
 *  incremental cash (C13). It is an avoided cost, not money received. */
export const isCounterfactualLine = (l: CashflowLine) =>
  typeof l.provenance?.source === 'string' && l.provenance.source.startsWith('counterfactual:')

export const AVOIDED_PREFIX = 'avoided vs counterfactual'

export function cashflowPivot(lines: CashflowLine[] | null | undefined,
                              missing?: MissingLine[] | null, owner?: string | null): CashflowPivot {
  const list = (lines ?? []).filter(l => l && typeof l.year === 'number')
  const parties = new Set(list.map(l => l.participant))
  // The counterfactual's lines get their own columns (WP4.7 review round 2,
  // R2-2): merged into the actual stream they would read as money received.
  const stream = (l: CashflowLine) =>
    (isCounterfactualLine(l) ? `${AVOIDED_PREFIX} · ${l.value_stream}` : l.value_stream)
  const col = (l: CashflowLine) => (parties.size > 1 ? `${l.participant} · ${stream(l)}` : stream(l))
  const columns: string[] = []
  const cells: Record<number, Record<string, number>> = {}
  const totals: Record<number, number> = {}
  for (const l of list) {
    const c = col(l)
    if (!columns.includes(c)) columns.push(c)
    const row = (cells[l.year] ??= {})
    row[c] = (row[c] ?? 0) + l.amount
    totals[l.year] = (totals[l.year] ?? 0) + l.amount
  }
  const unknown: Record<number, string[]> = {}
  for (const m of missing ?? []) {
    if (!m || typeof m.value_stream !== 'string') continue
    const stream = typeof m.source === 'string' && m.source.startsWith('counterfactual:')
      ? `${AVOIDED_PREFIX} · ${m.value_stream}` : m.value_stream
    const c = parties.size > 1 ? `${owner ?? 'owner'} · ${stream}` : stream
    if (!columns.includes(c)) columns.push(c)
    for (const y of m.years ?? []) {
      if (typeof y !== 'number') continue
      cells[y] ??= {}
      const u = (unknown[y] ??= [])
      if (!u.includes(c)) u.push(c)
    }
  }
  const years = Object.keys(cells).map(Number).sort((a, b) => a - b)
  return { years, columns, cells, totals, unknown }
}

/** The project payload's not-established lines (P4 gate B2). */
export function missingLines(report: InvestmentCaseReportPayload | null | undefined): MissingLine[] {
  const m = payloadOf(report, 'project').lines_not_established
  return Array.isArray(m) ? m.filter(isObj) as MissingLine[] : []
}

/** The per-year Total of the cashflow table (WP4.7 review round 2, R2-1): the
 *  engine's post-tax equity cash — the backend guarantees each year's lines
 *  sum to it — or null where it is not established, with the reason. A year
 *  whose lines do not sum to it is listed in `mismatch` (never hidden). */
export function cashTotals(report: InvestmentCaseReportPayload | null | undefined,
                           pivot: CashflowPivot):
    { totals: Record<number, number | null>; reason: string | null; mismatch: number[] } {
  const project = sectionOf(report, 'project')
  const years = reportYears(report)
  const cash = payloadOf(report, 'project').cash
  const eq = isObj(cash) ? (cash as Obj).equity_post_tax : undefined
  const totals: Record<number, number | null> = {}
  const mismatch: number[] = []
  const series = Array.isArray(eq) && years && eq.length === years.length ? eq as unknown[] : null
  for (const y of pivot.years) {
    const i = years ? years.indexOf(y) : -1
    const v = series && i >= 0 ? series[i] : null
    totals[y] = typeof v === 'number' && Number.isFinite(v) ? v : null
    const t = totals[y]
    if (t !== null && Math.abs((pivot.totals[y] ?? 0) - t) > 0.01 + 1e-9 * Math.abs(t)) mismatch.push(y)
  }
  let reason: string | null = null
  if (Object.values(totals).some(v => v === null)) {
    const status = (report?.completeness as Record<string, string> | undefined)?.project ?? project?.status
    const tax = sectionOf(report, 'tax')
    const taxStatus = (report?.completeness as Record<string, string> | undefined)?.tax ?? tax?.status
    if (status !== undefined && status !== 'ok') reason = project?.note ?? `the project section is ${status}`
    else if (taxStatus !== undefined && taxStatus !== 'ok') reason = `the tax section: ${tax?.note ?? taxStatus}`
    else reason = 'the post-tax equity cash is not established'
  }
  return { totals, reason, mismatch }
}

// ── generic payload tables ───────────────────────────────────────────────

export interface Table { columns: string[]; rows: Array<Record<string, unknown>> }

const isPrim = (v: unknown) => v === null || ['number', 'string', 'boolean'].includes(typeof v)
const YEARISH = ['year', 'years', 'operating_year', 'axis_year']

function orderColumns(cols: string[]): string[] {
  const first = cols.filter(c => YEARISH.includes(c))
  return [...first, ...cols.filter(c => !YEARISH.includes(c))]
}

/** The report's year axis (the project payload's `years`), for per-year
 *  lists that carry none of their own. */
export function reportYears(report: InvestmentCaseReportPayload | null | undefined): number[] | null {
  const y = sectionOf(report, 'project')?.payload?.years
  return Array.isArray(y) && y.every(v => typeof v === 'number') ? y as number[] : null
}

const isNumList = (v: unknown): v is Array<number | null> =>
  Array.isArray(v) && v.length > 0 && v.every(x => x === null || typeof x === 'number')

/** The per-year lists of a record — the number lists of the axis length (or,
 *  without an axis, of the most common length) — as one columnar record. */
export function perYearLists(value: Record<string, unknown>, axis?: number[] | null): Record<string, unknown> {
  const lists = Object.entries(value).filter(([, v]) => isNumList(v)) as Array<[string, unknown[]]>
  if (!lists.length) return {}
  let n = axis?.length
  if (!n || !lists.some(([, v]) => v.length === n)) {
    const counts = new Map<number, number>()
    for (const [, v] of lists) counts.set(v.length, (counts.get(v.length) ?? 0) + 1)
    n = [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0]
  }
  return Object.fromEntries(lists.filter(([, v]) => v.length === n))
}

/** A value as a table: a list of flat records (a row per record), or a record
 *  of equal-length lists (a column per list — the columnar per-year shape;
 *  `axis` labels its rows by year when it carries no year list of its own).
 *  Anything else → null (rendered as a nested block). */
export function toTable(value: unknown, axis?: number[] | null): Table | null {
  if (Array.isArray(value)) {
    if (!value.length || !value.every(r => isObj(r) && Object.values(r).every(isPrim))) return null
    const cols: string[] = []
    for (const r of value as Obj[]) for (const k of Object.keys(r)) if (!cols.includes(k)) cols.push(k)
    return { columns: orderColumns(cols), rows: value as Obj[] }
  }
  if (isObj(value)) {
    const arrays = Object.entries(value).filter(([, v]) => Array.isArray(v) && v.length > 0 && v.every(isPrim))
    if (!arrays.length) return null
    const n = (arrays[0][1] as unknown[]).length
    if (!arrays.every(([, v]) => (v as unknown[]).length === n)) return null
    const cols = orderColumns(arrays.map(([k]) => (k === 'years' ? 'year' : k)))
    const rows = Array.from({ length: n }, (_, i) => Object.fromEntries(
      arrays.map(([k, v]) => [k === 'years' ? 'year' : k, (v as unknown[])[i]])))
    if (!cols.some(c => YEARISH.includes(c))) {
      if (axis && axis.length === n) {
        return { columns: ['year', ...cols], rows: rows.map((r, i) => ({ year: axis[i], ...r })) }
      }
      return { columns: ['#', ...cols], rows: rows.map((r, i) => ({ '#': i + 1, ...r })) }
    }
    return { columns: cols, rows }
  }
  return null
}

/** A table cell: null → "not established" (never 0 or blank). */
export function fmtCell(column: string, v: unknown): string {
  if (v === null || v === undefined || v === 'not_established') return NOT_ESTABLISHED
  if (typeof v === 'boolean') return v ? 'yes' : 'no'
  if (typeof v !== 'number') return String(v)
  if (!Number.isFinite(v)) return NOT_ESTABLISHED
  const c = column.toLowerCase()
  if (YEARISH.includes(c) || c === '#') return String(v)
  if (/dscr|llcr|plcr|cover/.test(c)) return v.toFixed(2)
  if (/rate|share|irr|pct|factor|gearing/.test(c)) return String(Number(v.toPrecision(6)))
  return fmtAmount(v)
}

export const label = (k: string) => k.replace(/_/g, ' ')

// The staleness parts the generic label reads poorly (IC G3), worded as in the
// view's fallback stale text. Not in `label`: the report's own `extra_assets`
// block keeps its plain caption.
// The exported workbook says the same words (`STALE_PART_WORDS` in export_xlsx.py; parity test in
// test_investment_case_routes.py).
const STALE_PART_LABELS: Record<string, string> = {
  finance: 'the finance inputs',
  value_flows: 'the value flows',
  commercial: 'the commercial terms',
  solver_config: 'the solver settings',
  dispatch: 'the dispatch',
  packs: 'the tax pack',
  energization: "the connection's stages",
  degradation: "the battery's degradation curve",
  extra_assets: "the grid checks' equipment",
  // Which run the case read (DC coherence 04): the study's solve or the project's own.
  run_source: 'the run it reads',
  owner_assets: "the owner assets' investment columns",
  money_years: "costs recorded in another year's money",
  // The app's own rules, not an input (`services/solver/solve_rules.py`).
  solve_rules: 'how the app solves this project',
  // The app's own rules, not an input (`case_rules` in investment_case_runner.py).
  case_rules: 'how the app works out this case',
}

/** A `changed` part of the report's staleness block, in words. */
export const stalePartLabel = (k: string) => STALE_PART_LABELS[k] ?? label(k)

// ── the study's progress ─────────────────────────────────────────────────

/** A fraction in [0, 1] when the study reports one, else null. */
export function progressFraction(p: unknown): number | null {
  if (typeof p === 'number' && Number.isFinite(p)) return p > 1 ? Math.min(p / 100, 1) : Math.max(p, 0)
  if (isObj(p)) {
    for (const k of ['fraction', 'progress']) {
      if (typeof p[k] === 'number') return progressFraction(p[k])
    }
    const done = p.done ?? p.current ?? p.completed
    const total = p.total
    if (typeof done === 'number' && typeof total === 'number' && total > 0) return Math.min(done / total, 1)
  }
  return null
}

/** The progress as the user reads it ("45 %", "tax (3 of 5)"), or null. */
export function progressText(p: unknown): string | null {
  const f = progressFraction(p)
  const stage = isObj(p) ? (p.stage ?? p.step ?? p.label ?? p.message) : null
  const bits = [typeof stage === 'string' && stage ? label(stage) : null,
    isObj(p) && typeof (p.done ?? p.current) === 'number' && typeof p.total === 'number'
      ? `${p.done ?? p.current} of ${p.total}` : null,
    f !== null ? `${Math.round(f * 100)} %` : null].filter(Boolean)
  return bits.length ? bits.join(' · ') : null
}

// ── the study record ─────────────────────────────────────────────────────

/** The progress the study reports: its `progress`, or the runner's stages. */
export function studyProgress(s: InvestmentCaseStudy | null | undefined): unknown {
  if (!s) return null
  if (s.progress != null) return s.progress
  if (s.stage || s.stages_done) {
    return { stage: s.stage ?? undefined, done: s.stages_done?.length,
             total: s.stages?.length || undefined }
  }
  return null
}

/** Stale: the stored report's verdict on the provenance graph (PG-05), the one source; any state but
 *  fresh is stale (an uncompared verdict never reads fresh). A stored report whose block carries no
 *  verdict is not read as fresh: its own flag stands, and a present report with no flag is stale. */
export function studyStale(s: InvestmentCaseStudy | null | undefined):
    { stale: boolean; changed: string[]; reason: string | null } {
  const block = s?.report
  const verdict = block?.verdict
  const stale = verdict ? verdict.state !== 'fresh' : block?.stale === true || block?.present === true
  const rep = s?.report as { reason?: unknown } | undefined
  const reason = stale && typeof rep?.reason === 'string' ? rep.reason : null
  return { stale, changed: stale ? (s?.report?.changed ?? []).filter(x => typeof x === 'string') : [],
           reason }
}

/** Why the currency of a report cannot be checked right now (WP4.7 review B4):
 *  the backend marks it stale with no changed input when it cannot compute
 *  the current key. Null when the reason names changed inputs. */
export function uncheckableReason(reason: string | null): string | null {
  switch (reason) {
    case 'solve_in_flight': return "can't check whether this report is current right now (a solve is running)"
    case 'network_busy': return "can't check whether this report is current right now (the network is busy)"
    case 'current_assumptions_not_established':
      return "can't check whether this report is current: the current inputs are not established"
    default: return null
  }
}

// ── the campus equipment the case took (campus-IC issues 02 and 05) ─────

export interface CampusEquipmentRow {
  id: string; name: string; kind: string; quantity: string; overnight: number | null; buildYear: number | null
  cod: string | null; illustrative: boolean | null
}

export interface CampusEquipment {
  rows: CampusEquipmentRow[]
  /** Which campus result fed the case, in words; null when the report does not say. */
  method: string | null
  /** No finished joint optimisation confirms the cost; also when the report does not say. */
  preliminary: boolean
  /** How many rows the campus library tagged `assumed` (Generic defaults). */
  illustrative: number
  /** The report's money line (one for every row). */
  money: string | null
  /** The needs the campus study could not meet, one line per need and reason. */
  unresolved: Array<{ need: string; reason: string }>
  /** What the replacement schedule says about the campus assets' later lives
   *  (campus-IC 04), one sentence per flag. */
  lifeNotes: string[]
}

const LIFE_ENDS = 'campus_life_ends_unreplaced:'
const NOT_REPLACED = 'part_not_replaced:'

/** A campus asset as the user reads it: its display name when the report
 *  carries one, else its id (`campus:TR_132_33_63#1`) with the `campus:` prefix
 *  dropped and underscores as spaces. */
export function assetLabel(name: string, displayName?: unknown): string {
  if (typeof displayName === 'string' && displayName.trim()) return displayName.trim()
  return name.replace(/^campus:/, '').replace(/_/g, ' ').replace(/#/g, ' #')
}
const AFTER_HORIZON = 'campus_renewal_after_horizon:'

/** What the case does after an unreplaced life ends, by its `replacement_rule`,
 *  in the words of the finance inputs' Replacements setting. */
const LIFE_ENDS_RULE: Record<string, string> = {
  fixed: 'With Replacements set to the stated replacement entries, the case does not buy it again.',
  part_lifetimes: 'With Replacements set to each part at the end of its lifetime, the case buys it '
    + 'again at the end of its lifetime.',
}

/** The campus-IC 04 flags in words; an asset name may contain ':', so the
 *  year (and the rule) are the last segments. */
function campusLifeNotes(flags: string[]): string[] {
  return flags.flatMap(f => {
    if (f.startsWith(LIFE_ENDS)) {
      const parts = f.slice(LIFE_ENDS.length).split(':')
      const rule = parts.pop() ?? ''
      const year = parts.pop()
      return [`The grid study plans no replacement for ${assetLabel(parts.join(':'))} after its life ends in ${year}, `
        + `inside the case's horizon.${LIFE_ENDS_RULE[rule] ? ` ${LIFE_ENDS_RULE[rule]}` : ''}`]
    }
    if (f.startsWith(AFTER_HORIZON)) {
      const rest = f.slice(AFTER_HORIZON.length)
      const at = rest.lastIndexOf(':')
      return [`The grid study renews ${assetLabel(rest.slice(0, at))} in ${rest.slice(at + 1)}, after the case's `
        + 'horizon: the case leaves that purchase out.']
    }
    return []
  })
}

/** Flags emitted by services/results/finance_case.py. The tail preserves
 *  colon-bearing line/asset ids; unknown future keys remain visible verbatim. */
/** A cash-flow stream's own flags (`<stream>:<check>`, services/finance/metrics.py): today the IRR sign check. */
const STREAM_FLAG = (stream: string) => (check: string) => check === 'irr_multiple_sign_changes'
  ? `The ${stream} changes sign more than once, so its IRR is not unique. The NPV is unaffected.`
  : UNDESCRIBED_FLAG

/** ' in period 2031', or nothing for the single-period placeholder `_` (finance_case.py) that is no period name. */
const inPeriod = (period: string) => (period && period !== '_' ? ` in period ${period}` : '')

/** Why the grid supply has no one price (`finance_case._supply`), also with its `supply_price:` in front. */
const SUPPLY_REASONS: Record<string, string> = {
  supply_changes_between_periods: 'the priced supply on the grid side changes between the periods',
  several_priced_generators: 'several priced plants on the grid side have different prices',
  quadratic_cost: 'a plant on the grid side has a quadratic cost',
}

function supplyReason(v: string): string {
  return SUPPLY_REASONS[v.replace(/^supply_price:/, '')] ?? v.replace(/_/g, ' ')
}

/** A solved energy figure for a sentence, scaled by `fmtEnergy`; the raw text when it is no number. */
function energyWords(raw: string): string {
  const n = Number(raw)
  return Number.isFinite(n) ? fmtEnergy(n) : raw
}

/** `<kind>:<id>` of an export that degrades with generation: a bill item or the export price (finance_case.py). */
function exportTargetWords(v: string): string {
  const at = v.indexOf(':')
  const [kind, id] = at < 0 ? ['', v] : [v.slice(0, at), v.slice(at + 1)]
  return kind === 'bill' ? `the ${assetLabel(id)} bill item` : kind === 'export_price' ? 'the export price' : assetLabel(id)
}

/** The two marks on the campus equipment's cost (MILP-FRESH-2): one wording for the study page, the investment case, its
 *  report and workbook and the assistant (`services/finance/campus_cost.py`, pinned by its test). */
export const CAMPUS_COST_PRELIMINARY = 'The cost of the campus equipment is preliminary: no finished joint optimisation confirms it.'
export const CAMPUS_COST_INCOMPLETE = 'The cost of the campus equipment is incomplete: it leaves out what the unmet needs would take.'
export const CAMPUS_COST_BOTH = `${CAMPUS_COST_INCOMPLETE} It is also preliminary: no finished joint optimisation confirms it.`
/** A need whose limit could not be judged, not one that is not met (`gridspine.static.campus_compliance`). */
export const CAMPUS_NOT_JUDGED = 'reactive limit, not judged'
/** The same, or a need that is open because two links may be one connection (`campus_electrical_service.get_state`). */
export const notJudged = (u: { need: string; reason: string }) => u.need === CAMPUS_NOT_JUDGED || u.reason.startsWith('Not judged: ')
export const allNotJudged = (needs: { need: string; reason: string }[]) => needs.length > 0 && needs.every(notJudged)

/** "2039", "2039 and 2051"; at most five years, then "and N more". */
function yearsWords(when: string): string {
  const years = when.split(',')
  if (years.length > 5) return `${years.slice(0, 5).join(', ')} and ${years.length - 5} more`
  return years.length > 1 ? `${years.slice(0, -1).join(', ')} and ${years[years.length - 1]}` : when
}

const COST_PRELIMINARY = 'campus_cost_preliminary', COST_INCOMPLETE = 'campus_needs_unresolved'

const NO_COST = 'The case counts no cost for it.'

/** `<tonnes>:<EUR>:<year|periods>:<product>`; a tonnes or EUR not stated is empty. */
function lostProductWords(lead: string, v: string): string {
  const [t, eur, over, ...name] = v.split(':')
  const much = Number(t) > 0 ? `${Number(t).toLocaleString('en-US')} t ` : ''
  const worth = !eur
    ? ' No value is stated for it, so the figures do not count it. State a value of lost production and run the case again to count it.'
    : Number(eur) > 0 ? ` It is worth € ${Number(eur).toLocaleString('en-US')} at the value of lost production, and that is in the figures.` : ''
  return `${lead} ${much}less “${name.join(':')}”${over === 'year' ? ' a year' : `, ${countedOver(over)}`}.${worth}`
}
/** What a figure of the aged solve is summed over (finance_case.add_ageing): one full year, one year of each of
 *  several periods (never all the years a period stands for), or hours that are not a full year. */
const countedOver = (over: string | undefined): string =>
  over === 'periods' ? 'added up over one year of each modelled period'
    : over === 'hours' ? 'over the modelled hours' : 'a year'
/** `<MWh>`, `<MWh>:periods` or `<MWh>:hours` -> the figure and the time it is counted over. */
const unservedMwh = (v: string): [string, string] => {
  const [mwh, over] = v.split(':')
  return [mwh, over ? `, ${countedOver(over)}` : ' a year']
}

const PROJECT_FLAG_WORDS: Record<string, (tail: string) => string> = {
  campus_cost_preliminary: () => CAMPUS_COST_PRELIMINARY,
  campus_needs_unresolved: () => CAMPUS_COST_INCOMPLETE,
  project_pre_tax: STREAM_FLAG('project cash flow before tax'),
  project_post_tax: STREAM_FLAG('project cash flow after tax'),
  equity_pre_tax: STREAM_FLAG('equity cash flow before tax'),
  equity_post_tax: STREAM_FLAG('equity cash flow after tax'),
  ledger_party_unknown: v => `The paying or receiving party is not established for ${v}.`,
  ppa_bounds_not_indexed: v => `The floor and cap of contract “${v}” stay as typed in every year. Its market price grows with the export price, and its premium with the contract's own indexation.`,
  contract_market_growth_missing: v => `Contract “${v}” pays a market price, but no growth rate is stated for export prices, so its later years have no amount. Set “Escalation export” in the finance inputs (0 is allowed) and run the case again.`,
  difference_line_single_class: v => `The whole difference on ${v} escalates in one class because its volume could not be allocated.`,
  // E5-21: the effect of ageing comes from solving each side again with aged output.
  ageing_not_established: ageingWords,
  ageing_on_both_sides: () => BOTH_SIDES_AGE,
  ageing_between_solves: v => `The effect of solar and wind ageing comes from optimisations with ${v.split('+').join('% and ')}% of the output lost by the last year of each period. Other years are read on straight lines between these, so a year's figure can differ from optimising that year.`,
  ageing_missed_target: ageingMissedWords,
  ageing_battery_life_from_plan: () => 'Battery life comes from the optimisation without ageing of solar and wind.',
  ageing_unserved_mwh: v => `With aged output, ${unservedMwh(v)[0]} MWh more load goes unserved${unservedMwh(v)[1]}. ${NO_COST}`,
  ageing_unserved_today_mwh: v => `On the site as it stands today, aged output leaves ${unservedMwh(v)[0]} MWh more load unserved${unservedMwh(v)[1]}. ${NO_COST}`,
  ageing_lost_product: v => lostProductWords('With aged output, the site makes', v),
  ageing_lost_product_today: v => lostProductWords('With aged output, the site as it stands today makes', v),
  degradation_link_unknown: v => `The generation link needed to price degradation is not established for ${v}.`,
  export_degrades_by_generation_share: v => `Export revenue on ${exportTargetWords(v)} degrades in proportion to each owner's generator output.`,
  degradation_bill_value_negative: v => `The bill value attributed to degradation is negative${inPeriod(v)}.`,
  degradation_dispatch_not_established: v => `The cycling of ${assetLabel(v)} is not established from the solved dispatch in at least one period.`,
  degradation_not_established: v => `The cycling of ${assetLabel(v)} is not established for every year in force, so its life from cycling is not applied.`,
  degradation_part_ambiguous: v => `${sentenceStart(assetLabel(v))} has several parts and none is its energy part, so its life from cycling is not applied.`,
  degradation_sunk_part: v => `${sentenceStart(assetLabel(v))} is an existing battery: its end of life from cycling is reported, but the case does not cost buying it again.`,
  degradation_not_scheduled: v => `The life of ${assetLabel(v)} from cycling is reported but not applied: the stated replacement entries govern.`,
  co2_price_money_year_differs: v => {
    const [price, money] = v.split(':')
    return `The CO2 price is in ${price} money; the real case is in ${money} money.`
  },
  co2_price_not_established: v => `The CO2 price is not established: ${v.replace(/_/g, ' ')}.`,
  battery_wear_not_a_cash_flow: () => 'The wear of battery cells that the solve charged is not a payment, so it is not in this case.',
  battery_wear_not_established: () => 'The saved record of battery wear can\'t be read, so its amount is not known. Solve again to count it.',
  co2_removal_credit_not_a_cash_flow: () => 'What the CO₂ price pays for removed CO₂ is not in this case, so its return can be too low.',
  co2_price_not_applied: v => `The CO2 price is not applied: ${v.replace(/_/g, ' ')}.`,
  load_shed_excluded: v => `The comparison excludes ${v || 'not established'} MWh of shed load.`,
  counterfactual_includes_conversion_load: v => `The comparison includes ${v} MWh of the site's conversion load, using its actual draw.`,
  counterfactual_conversion_load_links: v => `The comparison includes conversion load from ${assetLabel(v)}.`,
  counterfactual_removes_non_owner_assets: v => `The comparison removes assets not owned by the investor (${assetLabel(v)}); the baseline is not established.`,
  counterfactual_owner_conversion_links: v => `Conversion load depends on the owner's assets (${assetLabel(v)}); its baseline supply is not established.`,
  counterfactual_reference_purchase_missing: v => `The comparison has no reference purchase for ${assetLabel(v)}.`,
  counterfactual_reference_purchase_unused: v => `The reference purchase for ${assetLabel(v)} is unused in the comparison.`,
  counterfactual_purchase_replaces: v => `The comparison's reference purchase replaces ${assetLabel(v)} instead of counting both.`,
  counterfactual_not_established: v => `The comparison site is not established: ${v.replace(/_/g, ' ')}.`,
  counterfactual_bill_not_established: v => `The comparison site's bill is not established${inPeriod(v)}.`,
  counterfactual_commodity_omitted: v => `The comparison omits the commodity line: ${supplyReason(v)}.`,
  bought_energy_not_aged: v => `The case buys energy under contract “${v}” from a plant it does not own, and does not count that plant's ageing. The payment, the bill the energy saves and any export revenue stay at the level of the modelled year.`,
  market_sales_less_contract: v => `Market sales leave out the energy sold under contract “${v}”: it earns the contract's price only.`,
  counterfactual_keeps_contract_fee: v => `The fixed fee of contract “${v}” does not count towards the investment: not all of its plant is new with the project, so the comparison keeps the contract too.`,
  counterfactual_keeps_contract: v => `The comparison keeps contract ${v}, which exists without the owner's assets.`,
  baseline_removed: v => `The site-today baseline removes ${assetLabel(v)}.`,
  counterfactual_baseline_unserved: v => `The site-today baseline cannot serve ${assetLabel(v)}.`,
  counterfactual_baseline_shed_unknown: v => `Shed load in the site-today baseline is not established for ${assetLabel(v)}.`,
  counterfactual_shed_unpriced: v => `Shed load in the comparison is unpriced because no value of lost load is set${v.includes(':') ? ` (period ${v.slice(v.indexOf(':') + 1)})` : ''}.`,
  cod_from_build_year: v => `The commercial operation date of ${assetLabel(v)} comes from its build year.`,
  lcos_not_applicable: v => `Levelised storage cost does not apply to ${assetLabel(v)}: it is not on a site electricity bus in every period.`,
  lcos_dispatch_not_established: v => `Dispatch needed for the levelised storage cost of ${assetLabel(v)} is not established.`,
  lcos_charge_price_not_established: v => `The storage charging price is not established: ${supplyReason(v)}.`,
  lcos_surplus_price_floored: v => `Negative surplus charging prices for ${assetLabel(v)} are floored at zero.`,
  lcos_charge_from_surplus_unpriced: v => {
    const split = v.lastIndexOf(':')
    return `${assetLabel(v.slice(0, split))} charges from ${energyWords(v.slice(split + 1))} of surplus generation. No export price is set.`
  },
  lcos_charge_from_surplus_at_export_price: v => {
    const split = v.lastIndexOf(':')
    return `${assetLabel(v.slice(0, split))} charges from ${energyWords(v.slice(split + 1))} of surplus generation, valued at the export price.`
  },
  extra_asset_same_as_network_asset: v => {
    const [asset, element] = sameEquipment(v)
    return sameEquipmentWords([asset], element)
  },
  extra_asset_may_double_count: v => `${assetLabel(v)} may duplicate a transformer or cable already costed in the network.`,
  not_built: v => `${assetLabel(v)} was sized to zero in a later period and is not bought.`,
  switched_off: v => `${sentenceStart(assetLabel(v))} is switched off, so the case leaves out its costs. A lease you pay for it still counts.`,
  template_annualised: v => `The sampled operating cash is scaled to a full year by a factor of ${v}.`,
  generation_not_established: v => `Generation is not established for ${assetLabel(v)}.`,
  monthly_item_months_missing: v => {
    const split = v.lastIndexOf(':')
    return `The monthly item ${v.slice(0, split)} covers ${v.slice(split + 1)} months; a full-year amount is not established. The solve estimates twelve months for monthly charges that apply all year. Turn on "Annualise a partial-year template" to estimate them here too.`
  },
  annualise_monthly_item_not_established: v => `A full-year amount cannot be established for monthly item ${v}.`,
  template_annualised_monthly: v => {
    const split = v.lastIndexOf(':')
    const [item, factors] = [v.slice(0, split), v.slice(split + 1)]
    if (!factors.includes('=')) return `Monthly item ${item} is scaled to a full year by a factor of ${factors}.`
    const months = factors.split(',').map(x => {
      const [month, factor] = x.split('=')
      return `${new Date(`${month}-15`).toLocaleString('en', { month: 'long' })} counts ${Number(factor) === 0 ? 'less than 0.01' : factor} times`
    })
    return `Monthly item ${item} is estimated for a full year from the months covered: ${months.join(', ')}.`
  },
  ledger_conservation_failed: () => 'The cash ledger does not balance.',
  ledger_conservation_not_established: () => 'Whether the cash ledger balances is not established.',
  extra_asset_money_year_unstated: () => 'No case money year is stated to compare with the additional equipment costs.',
  // IBA-02: the flags a data-centre case emits (finance_case.py, engine.py, tax.py, lcos.py).
  battery_fade_curve_over_zero: v => `${sentenceStart(assetLabel(v))} loses capacity by its wear curve: a stated 0 % does not switch that off. To state that it loses none, choose "No loss" under Degradation.`,
  battery_fade_losing_years: v => {
    const years = v.split('+').map(Number)
    const [first, last] = [years[0], years[years.length - 1]]
    const when = first === last ? `In ${first}` : last - first === years.length - 1 ? `From ${first} to ${last}` : `In ${years.join(', ')}`
    return `${when} the batteries cost this owner more than they bring in, so their wear is not counted ${years.length === 1 ? 'in that year' : 'in those years'}: a smaller battery would lose less.`
  },
  battery_fade_not_established: v => `The wear of ${assetLabel(v.split(':')[0])} is not counted, because a price or a flow without it is not known, so later years are optimistic.`,
  battery_fade_other_owner: v => `${sentenceStart(assetLabel(v))} belongs to another owner. Its wear is not counted in this owner's figures.`,
  battery_fade_site_needs_it: v => {
    const at = v.lastIndexOf(':')
    return `The site's connection cannot replace ${energyWords(v.slice(at + 1))} a year from ${assetLabel(v.slice(0, at))}. That part is not reduced as it loses capacity, so later years are optimistic.`
  },
  battery_fade_straight_line: v => v === 'resale'
    ? 'In some hours the battery turns the site from buying to selling at a price above the import price. There the value of a worn battery is an estimate and can be a little high.'
    : `The tariff item “${v}” gets cheaper with volume, so the value of a worn battery on it is an estimate and can be a little high.`,
  battery_fade_fee_not_faded: v => `Fees and reserve payments for ${assetLabel(v)} are not reduced as it loses capacity, so later years are optimistic.`,
  degradation_bill_first_order: () => 'The bill effect of generator degradation is a first-order estimate.',
  degradation_bill_volume_items_only: () => 'The bill effect of generator degradation covers only the bill items priced by volume.',
  island_critical_load_mw: v => `The island capability carries a mean critical load of ${v} MW.`,
  critical_loads_differ: v => `The electrical model and the reliability study don't mark the same loads as critical: ${v}. `
    + "The value per MWh of critical load uses the reliability study's marks. Mark the same loads in both.",
  close_in_start_year: v => `The investment is placed at the end of ${v}, one year before the end of the first year of income, because the financial close falls in the year operation starts. NPV is valued there.`,
  investment_in_money_of: v => `The investment has the price of ${v}: the growth rate for capex moves the overnight cost to that year.`,
  investment_money_not_moved: v => `No growth rate for capex is stated, so the investment keeps its price of ${v} although it is placed a year earlier.`,
  cod_mid_year_counts_full: v => `Operation starts on ${v}, but the case counts that calendar year in full, so its first year of income is too high. To leave the part year out, enter 1 January of the next year.`,
  contract_paid: v => {
    const [last, first, ...id] = v.split(':').reverse()
    const name = `Contract “${id.reverse().join(':')}”`
    return first === last ? `${name} is paid in ${first} only.` : `${name} is paid from ${first} to ${last}.`
  },
  contract_never_paid: v => `Contract “${v}” is never paid in this case: its years are over before its plant starts, or begin after the last year. Check its tenor and first year.`,
  contract_cut_by_horizon: v => {
    const at = v.lastIndexOf(':')
    return `Contract “${v.slice(0, at)}” runs on after ${v.slice(at + 1)}, the last year of the case: the later years are not counted.`
  },
  contract_years_before_plant: v => {
    const at = v.lastIndexOf(':'), years = Number(v.slice(at + 1))
    return `Contract “${v.slice(0, at)}” starts ${years} ${years === 1 ? 'year' : 'years'} before its plant: ${years === 1 ? 'that year is' : 'those years are'} used up.`
  },
  contract_ends: v => {
    const at = v.lastIndexOf(':')
    return `Contract “${v.slice(0, at)}” pays until ${v.slice(at + 1)}, inside the case's horizon: `
      + 'its revenue stops after that year.'
  },
  solve_ppa_irr_multiple_sign_changes: () => 'The cash flow behind the solved PPA price changes sign more than once, '
    + 'so the price that reaches the target IRR is not unique.',
  lcoe_on_incremental_value: () => 'The LCOE divides the cost the investment adds by the electricity it adds over the comparison site.',
  lcoe_not_established: () => 'The LCOE is not established.',
  lcos_not_established: v => `Levelised storage cost is not established: ${lcosReasonWords(v)}.`,
  meter_link_not_investment: v => `${sentenceStart(assetLabel(v))} is a meter link with no cost of its own, so it is not counted as an investment.`,
  depreciation_class_assumed: v => assumedWriteOffWords([v]),
  degressive_afa_elected: v => decliningBalanceWords(v ? [v] : []),
  // A write-off closed for a purchase (backend tax_layers.write_off_words says the same).
  depreciation_class_closed: v => {
    const segs = v.split(':')      // an asset name may contain ':'
    const cls = segs.pop() ?? '', when = segs.pop() ?? ''
    const tail = cls.slice(cls.indexOf('_') + 1)
    const bought = when.includes('-')
      ? `a purchase on ${new Date(when).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })}`
      : `purchases in ${yearsWords(when)}`
    return `The tax write-off set for “${assetLabel(segs.join(':'))}” is not available for ${bought}: `
      + `${cls.startsWith('afa_') ? `straight-line over ${tail} years` : `Class ${tail}`} is used instead.`
  },
  first_year_allowance_closed: v => {
    const at = v.lastIndexOf(':')
    return `The first-year tax allowance is not available for “${assetLabel(v.slice(0, at))}” in ${yearsWords(v.slice(at + 1))}: `
      + 'the ordinary half-year rule is used instead.'
  },
  remaining_basis_written_off: v => `${taxLayerLabel(v)}: the tax value not yet depreciated is deducted in the last year of the case.`,
}

export const sentenceStart = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** The German pack's tax layers by name; any other layer by its own name. */
const TAX_LAYER_LABELS: Record<string, string> = { kst: 'Corporate income tax (KSt)', gewst: 'Trade tax (GewSt)' }
function taxLayerLabel(layer: string): string {
  return TAX_LAYER_LABELS[layer] ?? sentenceStart(layer)
}

const LIFETIME_UNKNOWN = 'asset_lifetime_unknown:'
const ASSUMED_WRITE_OFF = 'depreciation_class_assumed:'

/** The write-offs assumed for campus equipment, one sentence for all (backend tax_layers.write_off_notes says the same). */
function assumedWriteOffWords(tails: string[]): string {
  const names = tails.slice(0, 5).map(t => {
    const at = t.lastIndexOf(':')      // an asset name may contain ':'
    return `“${assetLabel(t.slice(0, at))}” (${t.slice(at + 1).replace('macrs_', '')} years)`
  })
  const said = listWords(tails.length > 5 ? [...names, `${tails.length - 5} more`] : names)
  const which = tails.length > 1 ? 'their depreciation classes' : 'its depreciation class'
  if (tails[0]?.includes(':macrs_')) {
    return `The tax write-off of ${said} is assumed from IRS asset class 00.4, a plant's own power distribution above 500 kW, by analogy: `
      + `set ${which} to replace it, for example for a smaller system. In this class the whole cost can be written off in the first year; `
      + `as part of a building (39 years) it cannot. Equipment that serves only one plant follows that plant's class instead.`
  }
  return `The tax write-off of ${said} is assumed from the German `
    + `table for public energy supply, by analogy: set ${which} to replace it. `
    + 'Equipment that serves only one plant follows that plant\'s life instead.'
}

const DECLINING_BALANCE = 'degressive_afa_elected:'

/** "a, b and c"; after five, "and N more". */
function listUpToFive(said: string[]): string {
  return listWords(said.length > 5 ? [...said.slice(0, 5), `${said.length - 5} more`] : said)
}

/** “a”, “b” and “c”; after five names, "and N more". */
function namedAssets(names: string[]): string {
  return listUpToFive(names.map(n => `“${assetLabel(n)}”`))
}

/** The German declining balance taken as a default, in one sentence for all its assets (none named in an older report). */
function decliningBalanceWords(names: string[]): string {
  const many = names.length > 1
  return `${names.length ? namedAssets(names) : 'An asset'} ${many ? 'have no depreciation class of their own, so they are' : 'has no depreciation class of its own, so it is'} `
    + `written off on the German declining balance, because ${many ? 'their' : 'its'} acquisition date falls in a period that allows it. `
    + `To use straight-line instead, set ${many ? 'their depreciation classes' : 'its depreciation class'} in the finance inputs.`
}

/** Every flag key the list words, folds or leaves to another block; `projectFlagKeys.json`
 *  lists the same set for the template smoke (IBA-02). */
export const PROJECT_FLAG_KEYS: ReadonlySet<string> = new Set([
  ...Object.keys(PROJECT_FLAG_WORDS), ...BASELINE_CAVEATS.map(([code]) => code),
  LIFE_ENDS.slice(0, -1), NOT_REPLACED.slice(0, -1), AFTER_HORIZON.slice(0, -1), LIFETIME_UNKNOWN.slice(0, -1),
  ...WITHOUT_OWNER_KEYS,
])

/** A no-load plant's `no_load_basis` -> the flag it states (backend baseline_text.NO_LOAD_BASIS). */
const NO_LOAD_FLAG: ReadonlyMap<unknown, string> = new Map([
  ['no_plant', 'counterfactual_no_plant'], ['existing_only', 'counterfactual_existing_only'],
])

/** The flags the report's own sentences already state, so the list leaves them out:
 *  - the site-today basis, when the counterfactual sentence is the site-today one;
 *  - `counterfactual_no_plant` / `counterfactual_existing_only`, when the counterfactual
 *    sentence is that no-load one (`no_load_basis`);
 *  - `baseline_island_rows_relaxed` and `critical_loads_differ:*`, when the counterfactual notes are served: report.py words
 *    every case flag through `baseline_text.flag_text` into them, and this one always has words
 *    (a backend contract test pins it);
 *  - `lcoe_not_established:*`, when its reason stands beside the LCOE;
 *  - `*:irr_hangs_on_early_income:*`, when its note stands beside the IRR. */
export function statedFlags(report: InvestmentCaseReportPayload): ReadonlySet<string> {
  const cf = counterfactualBasis(report)
  const project = payloadOf(report, 'project')
  const raw = project.counterfactual
  const flags = Array.isArray(project.flags) ? project.flags as string[] : []
  return new Set([
    // Said once, beside the after-tax NPV (E5-21).
    ...(established(project.project_post_tax_npv) !== null ? ['ageing_on_both_sides'] : []),
    ...(typeof project.lcoe_not_established === 'string' ? flags.filter(f => f.startsWith('lcoe_not_established:')) : []),
    ...(isObj(project.irr_notes) ? flags.filter(f => f.includes(':irr_hangs_on_early_income:')) : []),
    ...(cf?.basis === 'site_today' ? ['counterfactual_basis:site_today'] : []),
    // A no-load plant's comparison is the counterfactual sentence itself (template-e2e 64).
    ...(cf && isObj(raw) && NO_LOAD_FLAG.has(raw.no_load_basis) ? [NO_LOAD_FLAG.get(raw.no_load_basis)!] : []),
    ...(cf && cf.notes.length > 0 ? ['baseline_island_rows_relaxed', ...flags.filter(f => f.startsWith('critical_loads_differ:'))] : []),
  ])
}

/** The project flag list in words. A campus asset's life-end and later-renewal
 *  flags are worded in the campus equipment block, so they are not repeated;
 *  `part_not_replaced` for an asset that has a life-end flag states the same fact
 *  and is left out. Known finance flags are worded; an unknown flag shows as UNDESCRIBED_FLAG (`projectFlagLines` keeps its code). */
export function projectFlagWords(flags: string[], stated: ReadonlySet<string> = new Set()): string[] {
  return projectFlagLines(flags, stated).map(line => line.text)
}

const SAME_EQUIPMENT = 'extra_asset_same_as_network_asset:'

/** `<study asset>#<k>:<network element>` as its two names; the element's name may hold a colon itself. */
function sameEquipment(v: string): [string, string] {
  const split = v.search(/#\d+:/)
  const cut = split < 0 ? v.lastIndexOf(':') : v.indexOf(':', split)
  return [assetLabel(v.slice(0, cut)), v.slice(cut + 1)]
}

function sameEquipmentWords(assets: string[], element: string): string {
  const names = listUpToFive(assets.map(a => `“${a}”`))
  return `${names} from the grid study ${assets.length > 1 ? 'were' : 'was'} drawn from “${element}”, which has a cost in the network too. `
    + 'If they are the same equipment, its cost is counted twice and the investment is too high. The case can\'t leave one out yet.'
}

/** The lines on a write-off that is not open to a purchase, for a page that shows no other flag (the business case). */
export function writeOffLines(flags: unknown): string[] {
  return (Array.isArray(flags) ? flags as string[] : [])
    .filter(f => /^(depreciation_class|first_year_allowance)_closed:/.test(f)).flatMap(f => projectFlagWords([f]))
}

/** `projectFlagWords` with each line's code for its title: a line short of words keeps its code, never shown as text. */
export function projectFlagLines(flags: string[], stated: ReadonlySet<string> = new Set()):
  { text: string; code: string | null }[] {
  const lifeEnds = flags.filter(f => f.startsWith(LIFE_ENDS))
    .map(f => f.slice(LIFE_ENDS.length).split(':').slice(0, -2).join(':'))
  const noLifetime = flags.filter(f => f.startsWith(LIFETIME_UNKNOWN)).map(f => assetLabel(f.slice(LIFETIME_UNKNOWN.length)))
  // A paid contract has one line on its years (E5-20); how it ends comes from its other flag.
  const endOf = (code: string) => new Set(flags.filter(f => f.startsWith(`${code}:`)).map(f => f.slice(code.length + 1, f.lastIndexOf(':'))))
  const [endsEarly, cut] = [endOf('contract_ends'), endOf('contract_cut_by_horizon')]
  const paid = new Set(flags.filter(f => f.startsWith('contract_paid:')).map(f => f.split(':').slice(1, -2).join(':')))
  const assumed = [...new Set(flags.filter(f => f.startsWith(ASSUMED_WRITE_OFF)).map(f => f.slice(ASSUMED_WRITE_OFF.length)))]
  const drawnFrom = new Map<string, string[]>()      // network element -> the study's units drawn from it
  for (const f of flags) {
    if (!f.startsWith(SAME_EQUIPMENT)) continue
    const [asset, element] = sameEquipment(f.slice(SAME_EQUIPMENT.length))
    drawnFrom.set(element, [...(drawnFrom.get(element) ?? []), asset])
  }
  const declining = [...new Set(flags.filter(f => f.startsWith(DECLINING_BALANCE)).map(f => f.slice(DECLINING_BALANCE.length)))]
  let lifetimeSaid = false, assumedSaid = false, decliningSaid = false
  const line = (text: string, code: string) =>
    ({ text, code: text === UNDESCRIBED_FLAG || text.includes(UNDESCRIBED_REASON) ? code : null })
  return flags.flatMap(f => {
    if (f.startsWith(LIFE_ENDS) || f.startsWith(AFTER_HORIZON) || stated.has(f)) return []
    // both marks on the equipment's cost are one sentence, where the unmet needs stand
    if (flags.includes(COST_INCOMPLETE) && flags.includes(COST_PRELIMINARY)) {
      if (f === COST_PRELIMINARY) return []
      if (f === COST_INCOMPLETE) return [line(CAMPUS_COST_BOTH, f)]
    }
    if (f.startsWith(LIFETIME_UNKNOWN)) {
      // One line for every asset of unknown lifetime, where the first one stood (timeline.py: not checked).
      if (lifetimeSaid) return []
      lifetimeSaid = true
      const many = noLifetime.length > 1
      return [line(`No lifetime is stated for ${listWords(noLifetime)}: the case does not check whether ${many ? 'they need' : 'it needs'} `
        + 'replacing inside its horizon.', f)]
    }
    if (f.startsWith(ASSUMED_WRITE_OFF)) {
      if (assumedSaid) return []
      assumedSaid = true
      return [line(assumedWriteOffWords(assumed), f)]
    }
    if (f.startsWith(SAME_EQUIPMENT)) {
      // One line for a network element, where its first unit stood: N-1 buys two or more units for one.
      const [asset, element] = sameEquipment(f.slice(SAME_EQUIPMENT.length))
      const assets = drawnFrom.get(element) ?? []
      return asset === assets[0] ? [line(sameEquipmentWords(assets, element), f)] : []
    }
    if (f.startsWith(DECLINING_BALANCE)) {
      if (decliningSaid) return []
      decliningSaid = true
      return [line(decliningBalanceWords(declining), f)]
    }
    if (f.startsWith(NOT_REPLACED)) {
      const segs = f.slice(NOT_REPLACED.length).split(':')      // an asset name may contain ':'
      const partName = (segs.pop() ?? '').replace(/_/g, ' ')
      const asset = segs.join(':')
      if (lifeEnds.includes(asset)) return []
      return [line(`${assetLabel(asset)}${partName ? `, ${partName}` : ''}: its life ends inside the case's `
        + 'horizon and no replacement is planned.', f)]
    }
    const colon = f.indexOf(':')
    const key = colon < 0 ? f : f.slice(0, colon)
    // Headline caveats and Counterfactual are both rendered in this report.
    if (WITHOUT_OWNER_KEYS.includes(key) || BASELINE_CAVEATS.some(([code]) => code === key)) return []
    if (key === 'contract_ends' || key === 'contract_cut_by_horizon') {
      if (paid.has(f.slice(colon + 1, f.lastIndexOf(':')))) return []
    }
    if (key === 'contract_paid') {
      const id = f.split(':').slice(1, -2).join(':')
      const text = PROJECT_FLAG_WORDS.contract_paid(f.slice(colon + 1))
      return [line(cut.has(id) ? `${text.slice(0, -1)}, the last year of the case. Its later years are not counted.`
        : endsEarly.has(id) ? `${text} The case runs on after that without it.` : text, f)]
    }
    const words = PROJECT_FLAG_WORDS[key]
    return [line(words ? words(colon < 0 ? '' : f.slice(colon + 1)) : UNDESCRIBED_FLAG, f)]
  })
}

/** What a flag with no words of its own says (UX rule c); `projectFlagLines` keeps its code. */
export const UNDESCRIBED_FLAG = 'A check with no description yet applies to this case.'


const CAMPUS_METHODS: Record<string, string> = {
  milp: 'joint optimisation',
  least_cost: 'least cost',
}

const BASIS_UNITS: Record<string, [string, string]> = {
  lump: ['unit', 'units'], per_km: ['km', 'km'], per_bay: ['bay', 'bays'],
}

function quantityText(q: unknown, basis: unknown): string {
  if (typeof q !== 'number' || !Number.isFinite(q)) return NOT_ESTABLISHED
  const [one, many] = BASIS_UNITS[String(basis)] ?? ['', '']
  const n = Number(q.toPrecision(6))
  return many ? `${n} ${n === 1 ? one : many}` : String(n)
}

/** One cost the case converted to its own money year. */
export interface MoneyCost {
  id: string; name: string; item: string; amount: string; year: string; yearAssumed: boolean; converted: string
}

export interface MoneyConversionView {
  title: string
  /** What the case did with them; null when it converted none. */
  lead: string | null
  leadDefaultRate: string | null
  /** The costs priced in another currency than the case, counted without conversion. */
  warning: string | null
  to: string; converted: MoneyCost[]; kept: string[]
}

/** A converted cost on the page: no cents, which an assumed rate cannot promise; below 100 they stay (UX). */
const wholeAmount = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) < 100 ? 2 : 0 })

/** The costs recorded in another money year or currency than the case's (MONEY-YEAR-2, -3), in the
 *  report's own sentences (`services/finance/money_text.py`, which the files use too); null when the
 *  report has none, or is older than the conversion. */
export function costConversion(report: InvestmentCaseReportPayload | null | undefined): MoneyConversionView | null {
  const b = payloadOf(report, 'project').money_conversion
  if (!isObj(b)) return null
  const rows = (v: unknown) => (Array.isArray(v) ? (v as unknown[]).filter(isObj) : [])
  const text = (v: unknown) => (typeof v === 'string' && v ? v : null)
  const converted = rows(b.converted).map((c, i) => {
    const unit = `${String(c.currency)}${c.item === 'fixed_om' ? ' per year' : ''}`
    const said = (v: unknown) => { const x = established(v); return x === null ? NOT_ESTABLISHED : `${wholeAmount(x)} ${unit}` }
    return {
      id: `${String(c.asset)}:${String(c.item)}:${i}`,
      name: assetLabel(String(c.asset ?? NOT_ESTABLISHED)), item: text(c.item_text) ?? '',
      amount: said(c.amount), converted: said(c.converted), year: String(c.money_year),
      yearAssumed: c.year_from_investment === true,
    }
  })
  const kept = rows(b.kept).map(c => text(c.text)).filter(t => t !== null)
  if (!converted.length && !kept.length) return null
  return { title: text(b.title) ?? '', lead: text(b.lead), leadDefaultRate: text(b.lead_default_rate), warning: text(b.warning),
           to: [b.to_year, b.currency].filter(x => x != null).join(' '), converted, kept }
}

/** The report's campus equipment and its study's summary; null when the case
 *  took no campus asset and the study left no need unmet. */
export function campusEquipment(report: InvestmentCaseReportPayload | null | undefined): CampusEquipment | null {
  const p = payloadOf(report, 'project')
  const extras = Array.isArray(p.extra_assets) ? (p.extra_assets as unknown[]).filter(isObj) : []
  const study = isObj(p.campus_study) ? p.campus_study : {}
  const unresolved = (Array.isArray(study.unresolved) ? study.unresolved : [])
    .filter((u): u is Obj => isObj(u) && typeof u.need === 'string' && typeof u.reason === 'string')
    .map(u => ({ need: u.need as string, reason: u.reason as string }))
  if (!extras.length && !unresolved.length) return null
  const rows = extras.map(e => ({
    id: String(e.name ?? NOT_ESTABLISHED),
    name: assetLabel(String(e.name ?? NOT_ESTABLISHED), e.display_name), kind: String(e.kind ?? NOT_ESTABLISHED).replace(/_/g, ' '),
    quantity: quantityText(e.quantity, e.basis), overnight: established(e.overnight_cost),
    buildYear: typeof e.build_year === 'number' ? e.build_year : null,
    cod: typeof e.cod === 'string' ? e.cod : null,
    illustrative: typeof e.illustrative === 'boolean' ? e.illustrative : null,
  }))
  const money = extras.map(e => e.money_year).find((m): m is string => typeof m === 'string') ?? null
  return {
    rows, money, unresolved, lifeNotes: campusLifeNotes(reportFlags(report as InvestmentCaseReportPayload, 'project')),
    preliminary: rows.length > 0 && study.preliminary !== false,
    method: typeof study.study_method === 'string' ? CAMPUS_METHODS[study.study_method] ?? null : null,
    illustrative: rows.filter(r => r.illustrative === true).length,
  }
}

/** Where a campus line sends the user: a flow section's panel, opened with
 *  `openPanel` (mode-aware); the label ends in "›" (review-ux.md). */
export interface CampusLink {
  label: string; section: FlowSectionId; panel: string; resultsTab?: string
  /** Words before the link: what that panel fixes. */
  lead?: string
}

/** What a campus study stops, with where the user fixes it. */
export interface CampusRefusal { text: string; links: CampusLink[] }

const GRID_STUDY: CampusLink = { label: 'Grid study ›', section: 'scenarios', panel: 'campusStudy' }

export const CAMPUS_REFUSALS: Record<string, CampusRefusal> = {
  // A flag, not a refusal: the case is built without the campus equipment.
  campus_study_stale: {
    text: 'The grid study no longer matches the campus file, the network, the asset library or the '
      + 'grid code, so the case leaves out its equipment.',
    links: [{ ...GRID_STUDY, label: 'Run the grid study again in Grid study ›' }],
  },
  // A flag too: the purchases of a campus with switches are not calculated yet.
  campus_study_purchases_not_calculated: {
    text: 'The grid study does not calculate purchases for a campus with switches yet, so the case does not '
      + 'include their cost.',
    links: [],
  },
  campus_assets_money_year_mismatch: {
    text: 'Fix the money:',
    links: [{ lead: "the asset library's costs in", label: 'Grid connection ›', section: 'connection',
              panel: 'campusElectrical' },
            { lead: "or the case's currency in", label: 'Commercial & finance ›', section: 'commercial',
              panel: 'economics' }],
  },
}

/** The campus line a run ended in: the refusal, else the report's (or the
 *  run's) flag that the case leaves the campus equipment out; null otherwise. */
export function campusRefusal(s: InvestmentCaseStudy | null | undefined,
                              report?: InvestmentCaseReportPayload | null): CampusRefusal | null {
  const code = s?.status === 'refused' ? (s.error_code ?? s.code ?? null) : null
  if (code) return code in CAMPUS_REFUSALS ? CAMPUS_REFUSALS[code] : null
  const flags = [...(s?.flags ?? []), ...(report ? reportFlags(report, 'project') : [])]
  const out = ['campus_study_stale', 'campus_study_purchases_not_calculated'].find(f => flags.includes(f))
  return out ? CAMPUS_REFUSALS[out] : null
}

/** Where the unmet-needs line points: the Results "Electrical design" tab
 *  where it exists (Expert), else the Grid study panel. */
export function unmetNeedsLink(expert: boolean): CampusLink {
  return expert ? { label: 'See Electrical design ›', section: 'results', panel: 'results',
                    resultsTab: 'electrical_design' } : GRID_STUDY
}
