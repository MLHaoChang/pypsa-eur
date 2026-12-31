// Results → Investment → Investment case (IC P4 WP4.7b): run the finance case
// (progress, abort), then its results — the headline returns, the WACC gate
// chip, the incremental-vs-counterfactual statement, the cashflows by year
// and stream, the revenue by stream and the capture prices (IPP ticket 05),
// the debt schedule with DSCR, the tax by layer, the completeness
// chips — the stale marker, and the xlsx export. A figure the report does not
// establish is shown as "not established", never as 0 or a blank (ADR-0001).
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { financeApi } from '../../../api/finance'
import type { InvestmentCaseReportPayload, ShortLivedCells } from '../../../api/types'
import { CompletenessChips, type CompletenessRow } from '../../../components/CompletenessChips'
import SensitivitiesSection, { NOT_MODELLED, type Blocked } from './SensitivitiesSection'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { blockerMessage } from '../../../utils/blockerMessage'
import { downloadCSV } from '../shared'
import {
  AVOIDED_PREFIX, allNotJudged, basisStatement, cashflowPivot, cashTotals, reportCurrency, completenessRows, missingLines, notJudged, counterfactualStatement, fmtCell, fmtHeadline, gateLegs, inflationNotes,
  baselineCaveats, counterfactualBasis, HEADLINE_KEYS, islandBreakeven, headlines, label, NOT_ESTABLISHED, perYearLists, progressFraction, progressText,
  projectFlagLines, reportFlags, statedFlags, reportYears, sectionOf, stalePartLabel, studyProgress, studyStale, toTable,
  uncheckableReason, waccGate, campusEquipment, costConversion, campusRefusal, unmetNeedsLink,
  type CampusLink,
  type GateState, type Table,
} from './financeModel'
import { AGEING_KEY, ageingNote, ageingWords, seeAbove } from './ageingWords'
import { fmtAmount } from './valueFlows'
import RevenueByStream from './RevenueByStream'
import CaptureTable from './CaptureTable'
import { PartyNpvBlock } from './PartyNpv'
import { PartyViewBlock } from './PartyView'
import { ScopeGate } from '../../../components/flowScope/ScopeGate'
import { Tag } from '../../../components/PageKit'
import { AssumedChip } from '../../../components/AssumedChip'
import { openPanel } from '../openPanel'
import { CellLifeNote } from './cellLife'
import WithoutOwnerLine from './WithoutOwnerLine'
import { openFinanceInputs, openInflationRate } from '../../../layout/flowNavigation'
import InvestmentCaseRunPanel from './InvestmentCaseRunPanel'
import { useInvestmentCaseRun } from './useInvestmentCaseRun'
import { useHeadlineKpis } from '../HeadlineStrip'
import type { HeadlineCard } from '../../../api/simulation'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v)
const isPrim = (v: unknown) => v === null || ['number', 'string', 'boolean'].includes(typeof v)

// ── generic payload rendering ────────────────────────────────────────────

function DataTable({ table, caption, testId }: { table: Table; caption?: string; testId?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="text-[11px] w-full" data-testid={testId}>
        {caption && <caption className="text-left text-muted">{caption}</caption>}
        <thead><tr>{table.columns.map(c => (
          <th key={c} scope="col" className={c === table.columns[0] ? 'text-left' : 'text-right'}>{label(c)}</th>
        ))}</tr></thead>
        <tbody>{table.rows.map((r, i) => (
          <tr key={i}>{table.columns.map(c => (
            <td key={c} className={c === table.columns[0] ? 'text-left' : 'text-right'}>{fmtCell(c, r[c])}</td>
          ))}</tr>
        ))}</tbody>
      </table>
    </div>
  )
}

const nameOf = (v: Obj): string | null => {
  for (const k of ['name', 'layer', 'id', 'kind']) if (typeof v[k] === 'string') return v[k] as string
  return null
}

/** Whatever a section payload holds, defensively: scalars as a list (null →
 *  "not established"), per-year lists as a table, records recursively. */
function PayloadView({ value, caption, depth = 0, omit, axis }: {
  value: unknown; caption?: string; depth?: number; omit?: Set<string>; axis?: number[] | null
}) {
  // A list of flat records is one table; a record goes through its parts
  // below, so its scalars are shown beside its per-year lists.
  const table = Array.isArray(value) ? toTable(value, axis) : null
  if (table) return <DataTable table={table} caption={caption} />
  if (Array.isArray(value)) {
    if (value.every(isObj) && depth < 4) {
      return <>{(value as Obj[]).map((v, i) => (
        <PayloadView key={i} value={v} depth={depth + 1} axis={axis}
                     caption={`${caption ? `${caption}: ` : ''}${nameOf(v) ?? i + 1}`} />
      ))}</>
    }
    return <p><span className="text-muted">{caption}: </span>
      {value.length ? value.map(v => fmtCell(caption ?? '', v)).join(', ') : 'none'}</p>
  }
  if (!isObj(value)) return <p><span className="text-muted">{caption}: </span>{fmtCell(caption ?? '', value)}</p>
  const entries = Object.entries(value).filter(([k]) => !omit?.has(k))
  const scalars = entries.filter(([, v]) => isPrim(v) || v === undefined)
  // The per-year number lists become one table (a row per year); any other
  // list of values (flags, a rate list) is written out.
  const perYear = perYearLists(Object.fromEntries(entries), axis)
  const columnar = Object.keys(perYear).length ? toTable(perYear, axis) : null
  const lists = entries.filter(([k, v]) => Array.isArray(v) && v.length > 0 && v.every(isPrim) && !(k in perYear))
  const nested = entries.filter(([, v]) => isObj(v) || (Array.isArray(v) && !(v.length > 0 && v.every(isPrim))))
  return (
    <div className="space-y-1">
      {caption && <h4 className="font-semibold">{caption}</h4>}
      {scalars.length > 0 && (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-3">
          {scalars.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted">{label(k)}</dt><dd>{fmtCell(k, v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {columnar && <DataTable table={columnar} />}
      {lists.map(([k, v]) => (
        <p key={k}><span className="text-muted">{label(k)}: </span>
          {(v as unknown[]).map(x => fmtCell(k, x)).join(', ')}</p>
      ))}
      {depth < 4 && nested.map(([k, v]) => (
        Array.isArray(v) && v.length === 0
          ? <p key={k}><span className="text-muted">{label(k)}: </span>none</p>
          : <PayloadView key={k} value={v} caption={label(k)} depth={depth + 1} axis={axis} />
      ))}
    </div>
  )
}

/** The case's one ageing sentence, said above the headline rows (E5-21); the rest point back to it. */
function ageingAbove(report: InvestmentCaseReportPayload): string | null {
  const flag = reportFlags(report, 'project').find(f => f.startsWith(AGEING_KEY))
  return flag ? ageingWords(flag.slice(AGEING_KEY.length)) : null
}

/** A report section: its status and note, then its payload when it has one. */
function SectionBlock({ report, name, title, testId, omit }: {
  report: InvestmentCaseReportPayload; name: string; title: string; testId: string; omit?: Set<string>
}) {
  const s = sectionOf(report, name)
  const status = s?.status ?? report.completeness?.[name] ?? null
  const note = s?.note ? seeAbove(ageingNote(s.note), ageingAbove(report)) : null
  return (
    <section className="space-y-1" data-testid={testId} data-status={status ?? 'absent'}>
      <h3 className="text-[11px] font-semibold">{title}</h3>
      {status !== 'ok' && (
        note?.startsWith('Not established:')
          ? <p className="text-muted" title={s?.note ?? undefined}>{note}</p>
          : <p className="text-muted">
              {status === 'skipped' ? 'Skipped' : 'Not established'}{note ? `: ${note}` : '.'}</p>
      )}
      {s?.payload && Object.keys(s.payload).length > 0 ? (
        <PayloadView value={s.payload} omit={omit} axis={reportYears(report)} />
      ) : status === 'ok' && (
        <p className="text-muted">The report serves no detail for this section.</p>
      )}
    </section>
  )
}

// ── the parts of the results ─────────────────────────────────────────────

export function WaccGateChip({ state, legs }: { state: GateState; legs: Array<[string, string]> }) {
  const text = state === 'consistent' ? 'WACC gate: consistent with the LP discount rate'
    : state === 'differs' ? 'WACC gate: differs from the LP discount rate'
      : 'WACC gate: not established'
  const tone = state === 'consistent' ? 'text-success border-success/40'
    : state === 'differs' ? 'text-warn border-warn/40' : 'text-muted border-border'
  return (
    <span role="status" data-testid="ic-wacc-gate" data-state={state}
          title={legs.map(([k, v]) => `${k}: ${v}`).join('; ') || undefined}
          className={`inline-block rounded border px-2 py-0.5 text-[11px] ${tone}`}>
      {text}{legs.length > 0 && <span className="text-muted"> ({legs.map(([k, v]) => `${k} ${v}`).join(', ')})</span>}
    </span>
  )
}

/** The headline LCOE card's caveat (te-24, LCOE-CAVEAT-1), shown under "LCOE (real)" only when
 *  the card holds this same figure, so Expert never says less than Guided (UX rule 46). */
export function sameFigureCaveat(card: HeadlineCard | undefined, value: number | null | undefined): string | null {
  if (!card?.caveat || card.state !== 'ready' || card.value == null || value == null) return null
  return Math.abs(card.value - value) <= 1e-6 * Math.max(1, Math.abs(value)) ? card.caveat : null
}

export function Headlines({ report }: { report: InvestmentCaseReportPayload }) {
  const rows = headlines(report)
  const ageing = ageingAbove(report)
  const currency = reportCurrency(report)
  const caveats = baselineCaveats(report)
  const cf = counterfactualBasis(report)
  const breakeven = islandBreakeven(report)
  const lcoeCaveat = sameFigureCaveat(useHeadlineKpis().data?.cards.find(c => c.id === 'lcoe'),
    rows.find(h => h.id === 'lcoe_real')?.value)
  return (
    <>
    {ageing && <p data-testid="ic-ageing-not-known">{ageing}</p>}
    <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5" data-testid="ic-headlines">
      {rows.map(h => (
        <div key={h.id} className="contents">
          <dt className="text-muted">{h.label}</dt>
          <dd data-testid={`ic-headline-${h.id}`} data-established={h.value !== null}
              className={h.value === null ? 'text-muted' : ''} title={h.notApplicable ? undefined : h.noteCode ?? h.note ?? undefined}>
            {h.notApplicable ? `n/a: ${h.notApplicable}`
              : h.value === null && h.note?.startsWith('Not established:') ? seeAbove(h.note, ageing)
              : <>{fmtHeadline(h.kind, h.value, currency)}{h.value === null && h.note ? ` (${h.note})` : ''}</>}
          </dd>
          {h.asks && <dd className="col-span-2 text-muted pl-3 pb-0.5" data-testid={`ic-headline-asks-${h.id}`}>{h.asks}</dd>}
          {h.aside && <dd className="col-span-2 text-muted pl-3 pb-0.5" data-testid={`ic-headline-aside-${h.id}`}>{h.aside}</dd>}
          {h.id === 'lcoe_real' && lcoeCaveat && (
            <dd className="col-span-2 text-muted pl-3 pb-0.5" data-testid="ic-headline-caveat-lcoe_real">{lcoeCaveat}</dd>
          )}
        </div>
      ))}
    </dl>
    {cf && (
      <p className="text-muted" data-testid="ic-cf-basis" data-basis={cf.basis}>{cf.text}</p>
    )}
    {breakeven && <p data-testid="ic-island-breakeven">{breakeven}</p>}
    {cf && cf.notes.length > 0 && (
      <ul role="note" className="text-warn pl-3 list-disc" data-testid="ic-cf-notes">
        {cf.notes.map(n => <li key={n}>{n}</li>)}
      </ul>
    )}
    <PartyNpvBlock report={report} />
    <PartyViewBlock report={report} />
    <WithoutOwnerLine flags={reportFlags(report, 'project')} section="case" testId="ic-without-owner" />
    {caveats.length > 0 && (
      <div role="note" className="text-warn space-y-0.5" data-testid="ic-baseline-caveat">
        {caveats.map(c => <p key={c}>{c}</p>)}
      </div>
    )}
    </>
  )
}

function Counterfactual({ report }: { report: InvestmentCaseReportPayload }) {
  const stated = counterfactualStatement(report)
  const flags = projectFlagLines(reportFlags(report, 'project'), statedFlags(report))
    .filter(f => f.text !== ageingAbove(report))
  return (
    <div className="space-y-1" data-testid="ic-counterfactual">
      <h3 className="text-[11px] font-semibold">Incremental against the counterfactual</h3>
      <p>
        The returns, NPV, payback and the solved PPA price are on the incremental cash: the site with
        the owner's assets against the same site, tariff and connection without them. The lifecycle-cost
        NPV is on the owner's total cash with the investment, not incremental.
      </p>
      <p className={stated ? '' : 'text-muted'} data-testid="ic-counterfactual-statement">
        {stated ?? 'The report states no counterfactual for this case.'}</p>
      {flags.length > 0 && (
        <ul className="text-muted pl-3 list-disc" data-testid="ic-project-flags">
          {flags.slice(0, 20).map((f, i) => <li key={`${i}-${f.text}`} title={f.code ?? undefined}>{f.text}</li>)}
          {flags.length > 20 && <li>+{flags.length - 20} more</li>}
        </ul>
      )}
    </div>
  )
}

/** A campus line's way to the panel that fixes it (UX: `openPanel`, never a
 *  bare slide panel; Guided stays Guided). */
function CampusLinkButton({ link }: { link: CampusLink }) {
  const requestResultsTab = useUIStore(st => st.requestResultsTab)
  return (
    <button type="button" className="underline"
            onClick={() => {
              openPanel(link.section, link.panel)
              if (link.resultsTab) requestResultsTab(link.resultsTab)
            }}>{link.label}</button>
  )
}

/** Rows of a list before it folds behind "(N more) Show all". */
const MONEY_ROWS = 5

/** `rows` folded after `MONEY_ROWS`, and the button that shows the rest (null when nothing is hidden). */
function useFold<T>(rows: T[], what: string): [T[], ReactNode] {
  const [all, setAll] = useState(false)
  if (all || rows.length <= MONEY_ROWS) return [rows, null]
  return [rows.slice(0, MONEY_ROWS), (
    <button type="button" aria-label={`(${rows.length - MONEY_ROWS} more) Show all ${what}`} className="text-link underline"
            onClick={() => setAll(true)}>({rows.length - MONEY_ROWS} more) Show all</button>
  )]
}

/** The costs recorded in another year's money (MONEY-YEAR-2, -3): what the case
 *  converted, and what it used as recorded, with the reason. */
function CostConversionBlock({ report }: { report: InvestmentCaseReportPayload }) {
  const m = costConversion(report)
  const project = useUIStore(s => s.currentProject)
  // A template's escalation nobody changed is the default's, not the user's.
  const finance = useQuery({ queryKey: nk(project, 'simulation', 'finance'), queryFn: () => financeApi.getFinance(),
                             enabled: !!m?.lead })
  const [converted, moreConverted] = useFold(m?.converted ?? [], 'converted costs')
  const [kept, moreKept] = useFold(m?.kept ?? [], 'costs used as recorded')
  if (!m) return null
  const lead = finance.data?.assumed?.escalation?.current ? m.leadDefaultRate ?? m.lead : m.lead
  return (
    <section className="space-y-1" data-testid="ic-money-conversion">
      <h3 className="text-[11px] font-semibold">{m.title}</h3>
      {lead && <p data-testid="ic-money-lead">{lead}</p>}
      {converted.length > 0 && (
        <div className="overflow-x-auto">
          <table className="text-[11px] w-full" data-testid="ic-money-converted">
            <thead><tr>
              <th scope="col" className="text-left">Asset</th>
              <th scope="col" className="text-left">Cost</th>
              <th scope="col" className="text-right">Recorded</th>
              <th scope="col" className="text-left pl-3">Money year</th>
              <th scope="col" className="text-right">In {m.to}</th>
            </tr></thead>
            <tbody>{converted.map(c => (
              <tr key={c.id}>
                <td className="text-left">{c.name}</td>
                <td className="text-left">{c.item}</td>
                <td className="text-right font-mono whitespace-nowrap">{c.amount}</td>
                <td className="text-left pl-3">{c.year}
                  {c.yearAssumed && <>, taken from its investment cost <AssumedChip bare /></>}</td>
                <td className="text-right font-mono whitespace-nowrap">{c.converted}</td>
              </tr>
            ))}</tbody>
          </table>
          {moreConverted}
        </div>
      )}
      {kept.length > 0 && (
        <div data-testid="ic-money-kept">
          {m.converted.length > 0 && <p>Used as recorded:</p>}
          <ul className="list-disc pl-4">{kept.map(t => <li key={t}>{t}</li>)}</ul>
          {moreKept}
        </div>
      )}
    </section>
  )
}

/** The campus equipment the case took as owner capex (campus-IC 02), which
 *  campus result it came from, and the needs that study could not meet (05).
 *  The costs are the report's own, in its money year; no total and no
 *  freshness line of its own (the report's stale line names the campus study). */
const MAX_NEEDS_LISTED = 20

/** The need under which the grid study lists hours without a load flow solution (`campus_invest.py`). */
const LOAD_FLOW_NEED = 'load flow'

function CampusEquipmentBlock({ report }: { report: InvestmentCaseReportPayload }) {
  const expert = useUIStore(st => st.uiMode) !== 'guided'
  const c = campusEquipment(report)
  if (!c) return null
  // an hour without a load flow solution is no missing equipment, and proves no miss of the grid code
  const unsolved = c.unresolved.filter(u => u.need === LOAD_FLOW_NEED)
  const needs = c.unresolved.filter(u => u.need !== LOAD_FLOW_NEED)
  const n = needs.length
  return (
    <section className="space-y-1" data-testid="ic-campus">
      <h3 className="text-[11px] font-semibold flex items-center gap-1">Campus electrical equipment
        {c.preliminary && <Tag>preliminary</Tag>}
        {n > 0 && <Tag>incomplete</Tag>}</h3>
      <p data-testid="ic-campus-method">
        {c.method ? `From the grid study's ${c.method} result.`
          : 'The report does not say which grid study result this came from.'}
        {c.rows.length > 0 && ' Bought as owner capex, beside the network assets.'}</p>
      {c.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="text-[11px] w-full" data-testid="ic-campus-assets">
            {c.money && <caption className="text-left text-muted">{c.money}</caption>}
            <thead><tr>
              <th scope="col" className="text-left">Item</th>
              <th scope="col" className="text-left">Kind</th>
              <th scope="col" className="text-right">Quantity</th>
              <th scope="col" className="text-right">Overnight cost</th>
              <th scope="col" className="text-right">Build year</th>
              <th scope="col" className="text-left pl-3">COD</th>
            </tr></thead>
            <tbody>{c.rows.map(r => (
              <tr key={r.id} data-testid={`ic-campus-asset-${r.id}`}>
                <td className="text-left">{r.name}
                  {r.illustrative && <> <Tag>assumed</Tag></>}</td>
                <td className="text-left">{r.kind}</td>
                <td className="text-right">{r.quantity}</td>
                <td className="text-right" data-established={r.overnight !== null}>
                  {r.overnight === null ? NOT_ESTABLISHED : fmtAmount(r.overnight)}</td>
                <td className="text-right">{r.buildYear ?? NOT_ESTABLISHED}</td>
                <td className="text-left pl-3 text-muted">{r.cod ?? NOT_ESTABLISHED}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {c.illustrative > 0 && (
        <p className="text-muted" data-testid="ic-campus-illustrative">
          Generic default (illustrative): {c.illustrative === c.rows.length ? 'the campus costs are'
            : `${c.illustrative} of ${c.rows.length} campus costs are`} assumed in the campus asset
          {' '}library, not quotes.</p>
      )}
      {c.notCosted !== 0 && (
        <p className={c.notCosted == null ? 'text-muted' : ''} data-testid="ic-campus-not-costed">
          {c.notCosted == null
            ? `The ${c.studyRun} did not record which campus items have no cost. Run it again to see them.`
            : `${c.notCosted === 1 ? '1 campus item has no cost and is' : `${c.notCosted} campus items have no cost and are`} not in this case. The ${c.studyRun}’s investment table gives the ${c.notCosted === 1 ? 'reason' : 'reasons'}.`}
        </p>
      )}
      {c.lifeNotes.map((t, i) => (
        <p key={i} className="text-muted" data-testid="ic-campus-life">{t}</p>
      ))}
      {unsolved.length > 0 && (
        <div role="note" className="text-warn" data-testid="ic-campus-load-flow">
          <p>The load flow found no solution in at least one studied hour, so the grid study does not
            {' '}confirm this equipment or its cost. See the hours in the grid study results.</p>
          {n === 0 && <p><CampusLinkButton link={unmetNeedsLink(expert)} /></p>}
        </div>
      )}
      {n > 0 && (
        <div role="note" className="text-warn" data-testid="ic-campus-unresolved">
          <p>The grid study {needs.some(notJudged) ? (allNotJudged(needs)
            ? 'could not judge' : 'could not meet or judge') : 'found no equipment for'} {n === 1 ? '1 need' : `${n} needs`},
            {' '}so by this screening {allNotJudged(needs) ? 'it is not shown that the design meets'
              : 'the design does not meet'} the grid-code profile:</p>
          <ul className="pl-3 list-disc">
            {needs.slice(0, MAX_NEEDS_LISTED).map((u, i) => <li key={i}>{u.need}: {u.reason}</li>)}
            {n > MAX_NEEDS_LISTED && <li>+{n - MAX_NEEDS_LISTED} more</li>}
          </ul>
          <p><CampusLinkButton link={unmetNeedsLink(expert)} /></p>
        </div>
      )}
    </section>
  )
}

function Cashflows({ report }: { report: InvestmentCaseReportPayload }) {
  const lines = report.cashflow_lines
  const projectPayload = sectionOf(report, 'project')?.payload as Record<string, unknown> | undefined
  const pivot = cashflowPivot(lines, missingLines(report),
                              typeof projectPayload?.owner === 'string' ? projectPayload.owner : null)
  const { totals, reason: incomplete, mismatch } = cashTotals(report, pivot)
  const hasAvoided = pivot.columns.some(c => c.includes(AVOIDED_PREFIX))
  if (!pivot.years.length) {
    return (
      <section data-testid="ic-cashflows-unavailable" className="space-y-1">
        <h3 className="text-[11px] font-semibold">Cashflows by year and stream</h3>
        <p className="text-muted">{Array.isArray(lines) ? 'No cashflow lines: ' : ''}{NOT_ESTABLISHED}.</p>
      </section>
    )
  }
  const csv = () => downloadCSV('investment_case_cashflows.csv',
    ['year', 'participant', 'counterparty', 'value_stream', 'asset', 'tariff_item', 'amount', 'source',
     'source_id', 'contract_id'],
    (lines ?? []).map(l => [l.year, l.participant, l.counterparty, l.value_stream, l.asset ?? '',
                            l.tariff_item ?? '', l.amount, l.provenance?.source ?? '',
                            l.provenance?.source_id ?? '', l.provenance?.contract_id ?? '']))
  return (
    <section className="space-y-1">
      <div className="flex justify-between items-center">
        <h3 className="text-[11px] font-semibold">Cashflows by year and stream</h3>
        <button type="button" className="text-[11px] underline" onClick={csv}>Export the cashflows (CSV)</button>
      </div>
      <div className="overflow-x-auto">
        <table className="text-[11px] w-full" data-testid="ic-cashflows">
          <caption className="text-left text-muted">
            + cash in, − cash out; a dash is a stream with no line that year; Total = the post-tax equity cash
            {hasAvoided && <span data-testid="ic-cashflows-avoided">; “{AVOIDED_PREFIX}” columns are the
              supply cost the site would pay without the investment, negated (returns are on the incremental
              cash) — avoided cost, not money received</span>}
            {incomplete && <span className="text-warn" data-testid="ic-cashflows-incomplete">
              {' '}{ageingNote(incomplete).startsWith('Not established:')
                ? <>— incomplete, those totals are {NOT_ESTABLISHED}. {seeAbove(ageingNote(incomplete), ageingAbove(report))}</>
                : <>— incomplete: {incomplete}; those totals are {NOT_ESTABLISHED}</>}</span>}
            {mismatch.length > 0 && <span className="text-warn" data-testid="ic-cashflows-mismatch">
              {' '}— the lines do not sum to the equity cash in {mismatch.join(', ')}</span>}</caption>
          <thead><tr>
            <th scope="col" className="text-left">Year</th>
            {pivot.columns.map(c => <th key={c} scope="col" className="text-right">{label(c)}</th>)}
            <th scope="col" className="text-right">Total</th>
          </tr></thead>
          <tbody>{pivot.years.map(y => (
            <tr key={y} data-testid={`ic-cashflow-${y}`}>
              <th scope="row" className="text-left font-normal">{y}</th>
              {pivot.columns.map(c => {
                const v = pivot.cells[y]?.[c]
                if (pivot.unknown[y]?.includes(c)) {
                  return <td key={c} className="text-right text-warn" data-established="false"
                             title="a line in this cell is not established">{NOT_ESTABLISHED}</td>
                }
                return <td key={c} className="text-right" title={v === undefined ? 'no line' : undefined}>
                  {v === undefined ? '—' : fmtAmount(v)}</td>
              })}
              <td className="text-right" data-established={totals[y] !== null}>
                {totals[y] === null ? NOT_ESTABLISHED : fmtAmount(totals[y] as number)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  )
}

/** The uncertainty chip in words (RAW-NAMES-1): the case runs one-driver
 *  sensitivities, and nothing probabilistic (business-case 20). */
export function withUncertaintyWords(rows: CompletenessRow[]): CompletenessRow[] {
  return rows.map(r => (r.name === 'uncertainty' && r.status === 'skipped'
    ? { ...r, statusText: 'sensitivities only', note: NOT_MODELLED } : r))
}

function InflationNotes({ report }: { report: InvestmentCaseReportPayload }) {
  const notes = inflationNotes(report)
  if (notes.length === 0) return null
  return (
    <div className="space-y-1 text-[11px] text-warn" data-testid="ic-inflation-notes">
      {notes.map(note => (
        <p key={note.fix}>{note.text}{' '}
          {note.fix === 'inflation_rate'
            ? <button type="button" className="underline" onClick={openInflationRate}>Inflation rate ›</button>
            : <button type="button" className="underline"
                onClick={openFinanceInputs}>Finance inputs ›</button>}
        </p>
      ))}
    </div>
  )
}

function Report({ report, sensitivities, cells }:
  { report: InvestmentCaseReportPayload; sensitivities: Blocked; cells?: ShortLivedCells[] }) {
  const rows = withUncertaintyWords(completenessRows(report))
  return (
    <div className="space-y-4" data-testid="ic-report">
      <CompletenessChips rows={rows} testId="ic-case-completeness" itemTestIdPrefix="ic-case-section-"
                         label="Investment case report completeness" />
      <div className="flex flex-wrap items-center gap-2">
        <WaccGateChip state={waccGate(report)} legs={gateLegs(report)} />
        <a href={financeApi.exportXlsxUrl()} download data-testid="ic-export-xlsx"
           className="text-[11px] underline">Export (xlsx)</a>
      </div>
      <InflationNotes report={report} />
      <section className="space-y-1">
        <h3 className="text-[11px] font-semibold">Headline returns</h3>
        <p className={basisStatement(report) ? '' : 'text-muted'} data-testid="ic-basis">
          Price basis: {basisStatement(report) ?? 'not stated'}</p>
        <Headlines report={report} />
        {costConversion(report)?.warning && (
          <p role="note" className="text-warn" data-testid="ic-currency-warning">{costConversion(report)?.warning}</p>
        )}
        <CellLifeNote cells={cells} />
      </section>
      <SensitivitiesSection blocked={sensitivities} />
      <Counterfactual report={report} />
      <CampusEquipmentBlock report={report} />
      <CostConversionBlock report={report} />
      <Cashflows report={report} />
      {/* Commercial & finance owns the revenue and capture tables (W4a; #515). */}
      <ScopeGate card="commercial" testId="ic-revenue-scope">
        <RevenueByStream report={report} />
        <CaptureTable />
      </ScopeGate>
      <SectionBlock report={report} name="debt" title="Debt schedule and DSCR" testId="ic-debt" />
      <SectionBlock report={report} name="tax" title="Tax by layer" testId="ic-tax" />
      <details>
        <summary className="text-[11px]">More from the project section</summary>
        <SectionBlock report={report} name="project" title="Project" testId="ic-project"
                      omit={new Set([...HEADLINE_KEYS, 'flags', 'counterfactual_statement', 'revenue_streams',
                                     'extra_assets', 'campus_study', 'money_conversion',
                                     // DC chain 44: its Guided and Expert surfaces come with the study chain's views.
                                     'lifecycle_cost'])} />
      </details>
      {(report.case_id || report.assumptions_hash) && (
        <p className="text-[10px] text-muted">
          Case {report.case_id ?? NOT_ESTABLISHED}; assumptions {String(report.assumptions_hash ?? '').slice(0, 12)}
          {report.packs && Object.keys(report.packs).length > 0
            ? `; packs ${Object.entries(report.packs).map(([k, v]) => `${k} ${v}`).join(', ')}` : ''}</p>
      )}
    </div>
  )
}

// ── the tab ──────────────────────────────────────────────────────────────

/** `connectionMissing`: the commercial config's own refusal (no site
 *  connection) — the run panel lists it, the only "needs" on the tab (UX 2). */
export default function InvestmentCaseView({ connectionMissing = false }: { connectionMissing?: boolean } = {}) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const studyKey = nk(project, 'results', 'investment_case')
  const reportKey = nk(project, 'results', 'investment_case', 'report')
  const run = useInvestmentCaseRun()
  const s = run.study
  const running = run.running
  const report = useQuery({ queryKey: reportKey, queryFn: () => financeApi.getReport(), enabled: !running })
  const [blocked, setBlocked] = useState<string | null>(null)

  // A run that ends while mounted brings its report in.
  const prev = useRef<string | null>(null)
  useEffect(() => {
    const before = prev.current
    prev.current = s?.status ?? null
    if (before === 'running' && s?.status !== 'running') void qc.invalidateQueries({ queryKey: reportKey })
  }, [s?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  const abort = useMutation({
    mutationFn: () => financeApi.abortInvestmentCase(),
    onMutate: () => setBlocked(null),
    onSuccess: () => void qc.invalidateQueries({ queryKey: studyKey }),
    onError: (e: unknown) => setBlocked(blockerMessage(e)),
  })

  // While a run is under way, the previous report describes other inputs.
  const r = running ? null : (report.data ?? null)
  const staleness = studyStale(s)
  const stale = !running && staleness.stale
  const fraction = progressFraction(studyProgress(s))
  const progress = progressText(studyProgress(s))
  const campusLine = running ? null : campusRefusal(s, r)

  return (
    <div className="space-y-3 text-[11px]" data-testid="investment-case">
      <InvestmentCaseRunPanel run={run} mode="expert" known={connectionMissing ? ['connection'] : []}
                              report={running ? null : report.isSuccess ? (report.data ?? null) : undefined} />
      <div className="flex flex-wrap items-center gap-2">
        {running && (
          <button type="button" data-testid="ic-abort" disabled={abort.isPending}
                  className="px-2 py-1 rounded border border-border hover:border-danger hover:text-danger"
                  onClick={() => abort.mutate()}>Abort</button>
        )}
        {running && (
          <span role="status" data-testid="ic-progress" className="flex items-center gap-1 text-muted">
            {fraction !== null && <progress aria-label="Investment case progress" max={1} value={fraction} />}
            {progress ?? 'Running…'}
          </span>
        )}
        {s?.status === 'aborted' && (
          <span className="text-warn" data-testid="ic-aborted">
            Stopped: the run was aborted; the report below, if any, is from an earlier run.</span>
        )}
        {campusLine && (
          <span className="text-warn" data-testid="ic-campus-refusal">{campusLine.text}
            {campusLine.links.map(l => <span key={l.label}>{' '}{l.lead && `${l.lead} `}<CampusLinkButton link={l} /></span>)}</span>
        )}
        {blocked && <span className="text-warn" data-testid="ic-abort-blocked">Blocked: {blocked}</span>}
      </div>
      {stale && (
        <p role="alert" className="text-warn" data-testid="ic-stale">
          {uncheckableReason(staleness.reason)
            ? <>Unconfirmed: {uncheckableReason(staleness.reason)}.</>
            : staleness.changed.length === 1 && staleness.changed[0] === 'solve_rules'
              // The case alone would read the same old plan again.
              ? 'Out of date: the app now solves this project more accurately. Run the solve again, then the investment case.'
            : <>Out of date: {staleness.changed.length
                ? `${staleness.changed.map(stalePartLabel).join(', ')} changed`
                : 'the finance inputs, the value flows, the commercial terms, the solver settings, the dispatch, '
                  + "the tax pack, the owner assets' investment columns, the grid checks' equipment or the run it reads changed"}
              {' '}since this report was computed. {staleness.changed.includes('solve_rules')
                ? 'Run the solve again, then the investment case.'
                : 'Run the investment case again for current figures.'}</>}</p>
      )}
      {report.isError && !running && (
        <p className="text-warn" data-testid="ic-report-error">The report could not be loaded.</p>
      )}
      {r && <Report report={r} cells={stale ? undefined : s?.short_lived_cells} sensitivities={r.npv_at_wacc == null ? 'refused' : stale ? 'out_of_date' : null} />}
      {!r && !report.isLoading && <SensitivitiesSection blocked={running ? 'running' : 'not_run'} />}
    </div>
  )
}
