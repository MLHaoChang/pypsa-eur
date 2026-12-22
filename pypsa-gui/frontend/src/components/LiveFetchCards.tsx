// Live lookup in chat (SCU 05 L4 PR4c3b): the fetch confirmation card's body and
// the fetched-values card. UX (58) plan GO A, points 1–10; GK B (112) H1–H5.
// Every string from the document arrives in an untrusted_data fence; it is shown
// as plain text only (React text nodes, never a link or innerHTML).
import { useState } from 'react'
import { REASONS, auditWhen, countryName, reasonWords } from '../pages/admin/liveFetchWords'

const OPEN = '<untrusted_data>'
const CLOSE = '</untrusted_data>'

/** The text inside one untrusted_data fence; the text itself when it has none. */
export function unfence(text: unknown): string {
  if (typeof text !== 'string') return ''
  let t = text
  if (t.startsWith(OPEN)) t = t.slice(OPEN.length)
  if (t.endsWith(CLOSE)) t = t.slice(0, -CLOSE.length)
  return t.replace(/^\n|\n$/g, '')
}

const str = (v: unknown): v is string => typeof v === 'string' && v.length > 0
const count = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0

// --- the confirmation card (points 1–4) ------------------------------------------------

export interface FetchCard {
  host: string
  operator: string
  country: string
  path: string
  hasQuery: boolean
  requestsLeft: number
  requestsMax: number
  asOf: string
}

/** `live_fetch_tool.card()`'s dict, or null when any part the card shows is missing. */
export function fetchCardOf(value: unknown): FetchCard | null {
  if (!value || typeof value !== 'object') return null
  const c = value as Record<string, unknown>
  if (c.kind !== 'live_fetch' || !str(c.host) || !str(c.operator) || !str(c.path_without_query)
    || typeof c.has_query !== 'boolean') return null
  const budget = c.budget as Record<string, unknown> | undefined
  const org = budget?.org_requests as Record<string, unknown> | undefined
  if (!budget || !str(budget.as_of) || !org || !count(org.used) || !count(org.left) || !count(org.max)) return null
  return {
    host: c.host, operator: c.operator, country: typeof c.country === 'string' ? c.country : '',
    path: c.path_without_query, hasQuery: c.has_query, requestsLeft: Math.min(org.left, org.max), requestsMax: org.max, asOf: budget.as_of,
  }
}

/** "14:05" in the viewer's zone; the raw text when unreadable. */
function clock(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function budgetWords(card: FetchCard): string {
  return `Budget left: ${card.requestsLeft} of ${card.requestsMax} ${card.requestsMax === 1 ? 'request' : 'requests'} in the last 24 hours, as of ${clock(card.asOf)}.`
}

/** The path in mono, then whether a query was hidden (UX (58) at #3043: no hash in a user row). */
function DocumentPath({ path, hasQuery, testId }: { path: string; hasQuery: boolean; testId: string }) {
  return (
    <div className="text-[10px] whitespace-pre-wrap break-all" data-testid={testId}>
      <span className="font-mono text-text">{path}</span>
      {hasQuery && <span className="text-muted">, with its query hidden</span>}
    </div>
  )
}

export function LiveFetchConfirmBody({ card }: { card: FetchCard }) {
  return (
    <div className="mb-2 text-[11px]" data-testid="live-fetch-card">
      <div className="text-text break-words [overflow-wrap:anywhere]" data-testid="live-fetch-card-source">
        {card.operator} · {card.host}
      </div>
      {card.country && <div className="text-muted" data-testid="live-fetch-card-country">{countryName(card.country)}</div>}
      <div className="mt-1 text-muted">Document</div>
      <DocumentPath path={card.path} hasQuery={card.hasQuery} testId="live-fetch-card-path" />
      <p className="mt-1 text-muted" data-testid="live-fetch-card-budget">
        {budgetWords(card)} The budget can change before you approve.
      </p>
    </div>
  )
}

export const FETCH_CARD_UNAVAILABLE = 'The details of this lookup are unavailable. Deny it and ask again.'

// --- the fetched-values card (points 5–8; GK B (112) H2–H4) ---------------------------

/** Why the parser did not read a value (`live_parse.RefusalCode`, pinned by a parity test). */
export const NOT_READ_REASONS: Record<string, string> = {
  no_rule: 'not a value this source is set up to read',
  not_found: 'not found in the document',
  duplicate: 'found more than once',
  number_unreadable: 'number unreadable',
  unit_missing: 'no unit given',
  unit_unmappable: 'unit not recognised',
  unit_mismatch: 'unit in another currency',
  kind_unit_mismatch: 'unit does not fit this charge',
  unit_conflict: 'units disagree',
  out_of_bounds: 'outside the plausible range',
  too_many: 'too many values on the page',
}

export function notReadWords(reason: string): string {
  return NOT_READ_REASONS[reason] ?? `other (${reason})`
}

/** `live_parse.BOUNDS`' units, in words. */
const UNIT_WORDS: Record<string, string> = {
  per_kwh: 'per kWh',
  per_kw_month: 'per kW per month',
  per_kw_year: 'per kW per year',
  per_kva_year: 'per kVA per year',
  per_month: 'per month',
  per_day: 'per day',
}

const NUMBER = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 })

/** Point 8: the number formatted here; a missing one reads "not read". */
export function valueWords(value: unknown, unit: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'not read'
  const u = typeof unit === 'string' ? (UNIT_WORDS[unit] ?? unit.replace(/_/g, ' ')) : ''
  return u ? `${NUMBER.format(value)} ${u}` : NUMBER.format(value)
}

function itemWords(id: string): string {
  const t = id.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

interface FetchedValue { item: string; period: string; value: unknown; unit: unknown; written: string; quote: string; page: number | null }
interface NotRead { label: string; reason: string }

export interface FetchResult {
  /** The final host's own operator (second pass at #3043); '' when the list has none. */
  operator: string
  host: string
  finalHost: string | null
  fetchedAt: string | null
  path: string
  hasQuery: boolean
  values: FetchedValue[]
  valuesTotal: number
  notRead: NotRead[]
  notReadTotal: number
}

/** A `live_fetch_tariff` result, or null when it is not one. Shows only what it carries (H3). */
export function fetchResultOf(value: unknown): FetchResult | null {
  if (!value || typeof value !== 'object') return null
  const r = value as Record<string, unknown>
  const s = r.source as Record<string, unknown> | undefined
  if (!str(r.fetch_id) || !s || !str(s.host) || !Array.isArray(r.values) || !Array.isArray(r.refused)) return null
  const values = r.values.filter((v): v is Record<string, unknown> => !!v && typeof v === 'object').map((v) => {
    const span = (v.span ?? {}) as Record<string, unknown>
    return {
      item: typeof v.item_id === 'string' ? v.item_id : '',
      period: unfence(v.period),
      value: v.value,
      unit: v.unit,
      written: [unfence(v.source_value), unfence(v.source_unit)].filter(Boolean).join(' '),
      quote: unfence(span.quote),
      page: typeof v.page === 'number' ? v.page : null,
    }
  })
  const notRead = r.refused.filter((v): v is Record<string, unknown> => !!v && typeof v === 'object')
    .map((v) => ({ label: unfence(v.label), reason: typeof v.reason === 'string' ? v.reason : '' }))
  return {
    operator: str(s.final_operator) ? s.final_operator : '',
    host: s.host,
    finalHost: str(s.final_host) ? s.final_host : null,
    fetchedAt: str(s.fetched_at) ? s.fetched_at : null,
    path: unfence(s.path_without_query),
    hasQuery: s.has_query === true,
    values,
    valuesTotal: count(r.values_total) ? Math.max(r.values_total, values.length) : values.length,
    notRead,
    notReadTotal: count(r.refused_total) ? Math.max(r.refused_total, notRead.length) : notRead.length,
  }
}

function QuoteDisclosure({ quote }: { quote: string }) {
  const [open, setOpen] = useState(false)
  if (!quote) return null
  return (
    <>
      <button type="button" className="text-muted hover:text-text" aria-expanded={open}
        onClick={() => setOpen((o) => !o)} data-testid="live-fetch-quote-toggle">
        <span aria-hidden="true">{open ? '▾' : '▸'}</span> Quote
      </button>
      {open && <p className="mt-0.5 text-muted whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
        data-testid="live-fetch-quote">“{quote}”</p>}
    </>
  )
}

function heldWords(n: number): string {
  return `Only the first ${n === 1 ? 'value is' : `${n} values are`} held; the ones marked cannot be applied.`
}

export function notReadSummary(total: number): string {
  return total === 1 ? '1 value not read' : `${total} values not read`
}

export function LiveFetchResultCard({ result }: { result: FetchResult }) {
  const held = result.finalHost !== null
  // No project bound, or nothing held: every value's page is null (live_fetch_tool._payload).
  const applicable = held && (result.values.length === 0 || result.values.some((v) => v.page !== null))
  // Values past the held cap (live_fetch_values.MAX_VALUES) come back with no page.
  const someNotApplicable = applicable && result.values.some((v) => v.page === null)
  const shownNotRead = result.notRead
  return (
    <div className="mt-1 text-[11px] border border-border rounded p-2 bg-bg-2" data-testid="live-fetch-result">
      {held ? (
        <>
          <div className="text-text break-words [overflow-wrap:anywhere]" data-testid="live-fetch-result-source">
            {result.operator ? `${result.operator} · ` : ''}{result.finalHost}
          </div>
          {result.finalHost !== result.host && (
            <div className="text-muted break-words [overflow-wrap:anywhere]" data-testid="live-fetch-result-asked">
              Asked: {result.host}
            </div>
          )}
          <div className="text-muted" data-testid="live-fetch-result-when">
            {result.fetchedAt ? `Fetched ${auditWhen(result.fetchedAt)}` : 'Time not recorded'}
          </div>
          {result.path && <DocumentPath path={result.path} hasQuery={result.hasQuery} testId="live-fetch-result-path" />}
          {!applicable && <p role="status" className="text-warn" data-testid="live-fetch-result-not-applicable">
            These values are not held, so they cannot be applied. Check that a project is open, then ask for the lookup again.
          </p>}
        </>
      ) : (
        <>
          <div className="text-muted" data-testid="live-fetch-result-when">Time not recorded</div>
          <p role="status" className="text-warn" data-testid="live-fetch-result-not-held">
            This lookup did not record where its document came from, so nothing was held and these
            values cannot be applied. Ask for the lookup again.
          </p>
        </>
      )}
      {result.values.length > 0 ? (
        <ul className="mt-1 space-y-1" data-testid="live-fetch-result-values">
          {result.values.map((v, i) => (
            <li key={i} className="break-words [overflow-wrap:anywhere]">
              <span className="text-text">{itemWords(v.item)}</span>
              {v.period && <span className="text-muted"> · {v.period}</span>}
              {': '}
              <span className="text-text" data-testid="live-fetch-result-value">{valueWords(v.value, v.unit)}</span>
              {v.written && <span className="text-muted"> (written “{v.written}”)</span>}
              {someNotApplicable && v.page === null && <span className="text-warn" data-testid="live-fetch-result-value-not-held"> · cannot be applied</span>}
              {' '}<QuoteDisclosure quote={v.quote} />
            </li>
          ))}
        </ul>
      ) : result.notReadTotal === 0 && (
        <p className="mt-1 text-muted" data-testid="live-fetch-result-empty">No values were read from this document.</p>
      )}
      {someNotApplicable && (
        <p className="mt-1 text-muted" data-testid="live-fetch-result-some-not-applicable">
          {heldWords(result.values.filter((v) => v.page !== null).length)}
        </p>
      )}
      {result.values.length < result.valuesTotal && (
        <p className="mt-1 text-muted" data-testid="live-fetch-result-truncated">
          {result.values.length === 0
            ? `None of the ${result.valuesTotal} values fit in this reply. Ask for fewer values.`
            : `Showing the first ${result.values.length} of ${result.valuesTotal} values.`}
        </p>
      )}
      {result.notReadTotal > 0 && (
        <div className="mt-1" data-testid="live-fetch-result-not-read">
          <div className="text-warn">{notReadSummary(result.notReadTotal)}</div>
          {shownNotRead.length > 0 && <ul className="text-muted">
            {shownNotRead.map((n, i) => (
              <li key={i} className="break-words [overflow-wrap:anywhere]">
                {n.label ? `${n.label}: ` : ''}{n.reason ? notReadWords(n.reason) : 'other reason'}
              </li>
            ))}
          </ul>}
          {shownNotRead.length < result.notReadTotal && (
            <div className="text-muted">Showing the first {shownNotRead.length} of {result.notReadTotal} values not read.</div>
          )}
        </div>
      )}
    </div>
  )
}

// --- a refused lookup (point 9) ---------------------------------------------------------

/** What the parse kinds are called; every other kind's words are the Admin page's REASONS. */
const PARSE_KIND_WORDS: Record<string, string> = {
  live_fetch_parse_limit: 'The document was too large or complex to read',
  live_fetch_parse_failed: 'The document could not be read',
  live_fetch_parse_unavailable: 'The reader is not available on this server',
}

/** The next step this user can take, per refusal kind (`live_fetch_tool._ERRORS`, pinned by a parity test). */
export const REFUSAL_NEXT_STEP: Record<string, string> = {
  live_fetch_disabled: 'Use the library default tariff, or ask an administrator to turn live lookup on.',
  live_fetch_host_not_allowed: 'Ask for a source on your organization’s list, or ask an administrator to add it.',
  live_fetch_url_refused: 'Ask for the lookup again from the host’s own document list.',
  live_fetch_address_refused: 'Use the library default tariff, or upload the document instead.',
  live_fetch_redirect_refused: 'Upload the document instead.',
  live_fetch_tls_failed: 'Try again later, or upload the document instead.',
  live_fetch_timeout: 'Try again later, or upload the document instead.',
  live_fetch_too_large: 'Upload the document instead.',
  live_fetch_content_type: 'Upload the document instead.',
  live_fetch_encoding_refused: 'Upload the document instead.',
  live_fetch_audit_failed: 'Nothing was fetched. Try again later.',
  live_fetch_parse_limit: 'Upload the document instead.',
  live_fetch_parse_failed: 'Upload the document instead.',
  live_fetch_parse_unavailable: 'Upload the document instead, or ask an administrator.',
  live_fetch_budget_exhausted: 'Ask again later, or upload the document instead.',
  live_fetch_rate_limited: 'Wait a few seconds and ask again.',
  live_fetch_upstream_error: 'Try again later, or upload the document instead.',
  live_fetch_card_stale: 'Ask for the lookup again and approve the new card.',
  live_fetch_link_refused: 'Ask for the lookup again from the start.',
}

export function refusalWords(kind: string): string {
  return PARSE_KIND_WORDS[kind] ?? (Object.prototype.hasOwnProperty.call(REASONS, kind) ? REASONS[kind] : reasonWords(kind))
}

/** A refused `live_fetch_tariff` call's kind, or null. */
export function fetchRefusalOf(value: unknown): string | null {
  if (!value || typeof value !== 'object') return null
  const kind = (value as Record<string, unknown>).live_fetch_refused
  return typeof kind === 'string' && kind.startsWith('live_fetch_') ? kind : null
}

export function LiveFetchRefusalCard({ kind }: { kind: string }) {
  return (
    <div className="mt-1 text-[11px] border border-border rounded p-2 bg-bg-2" data-testid="live-fetch-refused">
      <div className="text-warn">Live lookup refused: {refusalWords(kind)}.</div>
      <div className="text-muted">{REFUSAL_NEXT_STEP[kind] ?? 'Ask for the lookup again, or upload the document instead.'}</div>
    </div>
  )
}

/** The chat row's slot for a `live_fetch_tariff` call: its values, or why it was refused. */
export function LiveFetchResultSlot({ result }: { result: unknown }) {
  const kind = fetchRefusalOf(result)
  if (kind) return <LiveFetchRefusalCard kind={kind} />
  const parsed = fetchResultOf(result)
  if (parsed) return <LiveFetchResultCard result={parsed} />
  // Second pass at #3043: a result the chat frame still cut short is never silently dropped.
  if (result && typeof result === 'object' && (result as Record<string, unknown>)._truncated === true) {
    return (
      <p className="mt-1 text-[11px] text-muted" data-testid="live-fetch-result-cut">
        The fetched values are too long to show here. Ask the assistant to list them.
      </p>
    )
  }
  return null
}
