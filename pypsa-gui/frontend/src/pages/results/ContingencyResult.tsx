// ── Normal and emergency events (DC study chain 26 PR4) ─────────────────────
// The normal and emergency co-optimisation result of the last solve, read from
// `/results/contingency_dispatch` (PR3). Shown on Results › Summary under the
// "Cover the loss of a unit" card, in both modes, only when that solve planned
// for events: off renders nothing, and so do nothing solved and a solve or
// write in flight (no card from an earlier run).
//
// The card lays out what the route serves and computes nothing: the total is
// the route's own, never normal + emergency; a figure the route serves as null
// reads "Not recorded", never 0; an event's coverage is only the served flag.
// The scope sentences and the not-modelled labels are the route's plain words
// (UX (57)); the engine's own texts never reach the page. Money is in the
// project currency (GK B (110) P1). After an input edit the card keeps its
// title and shows the shared out-of-date words in place of the figures.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import {
  contingencyDispatchApi, type ContingencyEvent, type ContingencyPayload, type ContingencyReadable, type DisclosureKey,
} from '../../api/contingencyDispatch'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { signedMoney, unitPrice } from '../../utils/money'
import { displayName } from '../../utils/displayName'
import AssetName from '../../components/AssetName'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'
import { openScucSettings } from '../../layout/flowNavigation'
import { currencySymbol, useProjectCurrency } from './commercialResults'

export const TITLE = 'Normal and emergency events'
export const NOT_RECORDED = 'Not recorded'
export const READ_ERROR = 'The normal and emergency events could not be read. Try again in a moment.'
/** The order the route's disclosure sentences are shown in. */
const DISCLOSURES: DisclosureKey[] = ['coverage', 'normal_stage', 'network', 'time_base']
/** What a disclosure the record lacks was about, so its "Not recorded" names its subject. */
export const DISCLOSURE_SUBJECT: Record<DisclosureKey, string> = {
  coverage: 'How an event counts as covered',
  normal_stage: 'How normal operation is costed',
  network: 'How the network is treated during an event',
  time_base: 'Which hours the energy figures cover',
}

/** "Showing the first N of M <things>." when the route cut a list (UX rule cc); null when whole. */
export function showing(shown: number, total: number, things: string): string | null {
  return total > shown ? `Showing the first ${shown} of ${total} ${things}.` : null
}

const num = (v: number, digits = 3) => v.toLocaleString('en', { maximumSignificantDigits: digits })

/** A served fraction as a percent: 0.9995 → "99.95 %". Formatting only. */
export function percent(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return NOT_RECORDED
  return `${(v * 100).toLocaleString('en', { maximumFractionDigits: 2, maximumSignificantDigits: 6 })} %`
}

/** A served share of the year as a percent, small ones kept readable: 0.000913 → "0.0913 %". */
function share(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return NOT_RECORDED
  return `${num(v * 100)} %`
}

/** A served figure in four significant digits, so a small one (0.04 per year) never prints as 0. */
function plain(v: number | null, unit = ''): string {
  if (v == null || !Number.isFinite(v)) return NOT_RECORDED
  return `${v.toLocaleString('en', { maximumSignificantDigits: 4 })}${unit}`
}

/** The energy unit of the shortfall: per year over a full-year time base; else over the served base
 *  (the engine's figures are over the time base, per year only when it is 8,760 h). */
export function energyUnit(timeBaseH: number | null): string {
  if (timeBaseH == null || !Number.isFinite(timeBaseH)) return 'MWh'
  return timeBaseH === 8760 ? 'MWh/yr' : `MWh over ${plain(timeBaseH)} h`
}

function covered(c: boolean | null): string {
  return c === true ? 'Yes' : c === false ? 'Shortfall' : NOT_RECORDED
}

export default function ContingencyResult() {
  const project = useUIStore(s => s.currentProject)
  const outOfDate = useResultsOutOfDate()
  const { data: status } = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus })
  const { data, error, isPending } = useQuery({
    queryKey: nk(project, 'results', 'contingency_dispatch'),
    queryFn: contingencyDispatchApi.get,
    retry: false,
    refetchOnWindowFocus: false,
  })
  // Hidden until the first read ends and while a solve runs; a background refetch keeps the card in place.
  if (isPending || status?.running) return null
  if (error) {
    // A solve or a write in flight (409) is not a failure: no card, as SCUC.
    if (isAxiosError(error) && error.response?.status === 409) return null
    return (
      <Shell expert={false}>
        <p className="text-[11px] text-muted" data-testid="contingency-error" role="alert">{READ_ERROR}</p>
      </Shell>
    )
  }
  if (!data || !data.on) return null
  return <ContingencyCard payload={data} outOfDate={outOfDate} />
}

function Shell({ title = TITLE, state = 'fresh', expert, children }: {
  title?: string; state?: string; expert: boolean; children: React.ReactNode
}) {
  return (
    <section data-testid="summary-contingency" data-state={state}
      className="rounded-card border border-border bg-bg-2 px-4 py-3 flex flex-col gap-2 min-w-0">
      <h3 className="text-h3 font-semibold text-muted">{title}</h3>
      {children}
      {/* Expert only: the events are set in Solver settings › Reliability; Guided has no home for them (UX 41). */}
      {expert && (
        <button type="button" data-testid="contingency-open-settings" onClick={openScucSettings}
          className="self-start inline-flex items-center gap-1 text-[11px] text-link underline underline-offset-2">
          Reliability settings ›
        </button>
      )}
    </section>
  )
}

export function ContingencyCard({ payload, outOfDate = false }: {
  payload: ContingencyPayload; outOfDate?: boolean
}) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  if (!payload.on) return null
  if (outOfDate) {
    return (
      <Shell title={payload.title} state="stale" expert={expert}>
        <p className="text-[11px] text-muted" data-testid="contingency-out-of-date">{OUT_OF_DATE_TEXT}</p>
      </Shell>
    )
  }
  if (!payload.readable) {
    return (
      <Shell title={payload.title} state="unreadable" expert={expert}>
        <p className="text-[11px] text-muted" data-testid="contingency-unreadable">{payload.message}</p>
      </Shell>
    )
  }
  return (
    <Shell title={payload.title} expert={expert}>
      <Figures r={payload} expert={expert} />
    </Shell>
  )
}

function Figures({ r, expert }: { r: ContingencyReadable; expert: boolean }) {
  const currency = useProjectCurrency()
  const [sources, setSources] = useState(false)
  const amount = (v: number | null) => (v == null || !Number.isFinite(v) ? NOT_RECORDED : signedMoney(v, currency))
  const unit = energyUnit(r.time_base_h)
  const loadsCut = showing(r.critical_loads.length, r.critical_loads_total, 'critical loads')
  const sourcesCut = showing(r.common_cause.length, r.common_cause_total, 'common-cause groups')
  const cell = 'text-right font-mono tabular-nums'
  return (
    <>
      <dl data-testid="contingency-costs" className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-[11px] max-w-sm">
        <dt className="text-muted">Normal operation</dt>
        <dd data-testid="contingency-normal" className={cell}>{amount(r.normal_cost)}</dd>
        <dt className="text-muted">Emergency events</dt>
        <dd data-testid="contingency-emergency" className={cell}>{amount(r.emergency_cost)}</dd>
        <dt className="text-text font-semibold">Total</dt>
        <dd data-testid="contingency-total" className={`${cell} font-semibold`}>{amount(r.total)}</dd>
      </dl>
      <p className="text-[11px] text-muted" data-testid="contingency-shortfall">
        Expected shortfall: <span className="text-text">{plain(r.expected_shortfall_mwh_per_yr, ` ${unit}`)}</span>
        {' · '}Critical energy served: <span className="text-text">{percent(r.availability)}</span>
        {' · '}Value of lost load:{' '}
        <span className="text-text">
          {r.voll == null || !Number.isFinite(r.voll) ? NOT_RECORDED : `${unitPrice(r.voll, currency)} per MWh`}
        </span>
      </p>
      <p className="text-[11px] text-muted" data-testid="contingency-critical-loads">
        Critical loads:{' '}
        {r.critical_loads.length
          ? r.critical_loads.map((n, i) => <span key={i}>{i ? ', ' : ''}<AssetName id={n} className="text-text" /></span>)
          : <span className="text-text">{NOT_RECORDED}</span>}
        {loadsCut && <> {loadsCut}</>}
      </p>
      <table className="w-full text-[11px]" data-testid="contingency-events" aria-label="Events">
        <thead>
          <tr className="text-[9.5px] text-muted text-left">
            <th scope="col" className="font-normal">Event</th>
            <th scope="col" className="font-normal">Out of service</th>
            <th scope="col" className="font-normal text-right">Frequency (per year)</th>
            <th scope="col" className="font-normal text-right">Duration (h)</th>
            <th scope="col" className="font-normal text-right">Share of the year (%)</th>
            <th scope="col" className="font-normal text-right">Cost ({currencySymbol(currency)})</th>
            <th scope="col" className="font-normal text-right">Expected shortfall ({unit})</th>
            <th scope="col" className="font-normal text-right">Covered</th>
          </tr>
        </thead>
        <tbody>
          {/* The currency is in the header, so the cells carry none. */}
          {r.events.map((e, i) => <EventRow key={i} e={e} i={i}
            amount={v => (v == null || !Number.isFinite(v) ? NOT_RECORDED : signedMoney(v, null))} />)}
        </tbody>
      </table>
      {!r.events.length && (
        <p className="text-[11px] text-muted" data-testid="contingency-no-events">This run's record holds no events.</p>
      )}
      {expert && r.common_cause_total > 0 && (
        <>
          <button type="button" data-testid="contingency-sources-fold" aria-expanded={sources}
            onClick={() => setSources(o => !o)} className="self-start text-[11px] text-muted underline underline-offset-2">
            {sources ? '▾ Hide common-cause groups' : '▸ Common-cause groups'}
          </button>
          {sources && (
            <div data-testid="contingency-sources" className="flex flex-col gap-1">
              {r.common_cause.map((s, i) => (
                <table key={i} className="w-full max-w-md text-[11px]">
                  <caption className="text-left text-text">
                    {s.group ?? NOT_RECORDED} · Common-cause share (β): {s.beta == null ? NOT_RECORDED : num(s.beta)}
                  </caption>
                  <thead>
                    <tr className="text-[9.5px] text-muted text-left">
                      <th scope="col" className="font-normal">Member</th>
                      <th scope="col" className="font-normal text-right">Frequency (per year)</th>
                      <th scope="col" className="font-normal text-right">Duration (h)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(s.members).map(([m, fd]) => (
                      <tr key={m}>
                        <td className="py-0.5 pr-2"><AssetName id={m} className="text-text" /></td>
                        <td className={cell}>{plain(fd[0] ?? null)}</td>
                        <td className={cell}>{plain(fd[1] ?? null)}</td>
                      </tr>
                    ))}
                  </tbody>
                  {showing(Object.keys(s.members).length, s.members_total, 'members') && (
                    <tfoot><tr><td colSpan={3} className="text-muted">
                      {showing(Object.keys(s.members).length, s.members_total, 'members')}
                    </td></tr></tfoot>
                  )}
                </table>
              ))}
              {sourcesCut && <p className="text-[10.5px] text-muted">{sourcesCut}</p>}
            </div>
          )}
        </>
      )}
      <div data-testid="contingency-scope" className="flex flex-col gap-0.5">
        <h4 className="text-[11px] font-semibold text-muted">What this result covers</h4>
        <ul className="list-disc pl-4 text-[11px] text-text">
          {DISCLOSURES.map(k => (
            <li key={k} data-testid={`contingency-disclosure-${k}`}>{disclosure(r, k)}</li>
          ))}
          {r.events.some(e => e.kind === 'unit_trip') && (
            <li data-testid="contingency-whole-plant">
              A unit trip takes out a whole plant, also one made of several units, so the result is on the safe side.
            </li>
          )}
          {r.not_modelled.filter(x => x.total > 0).map(x => (
            <li key={x.component} data-testid={`contingency-not-modelled-${x.component}`}>
              {x.label}: {x.names.map(displayName).join(', ')}.
              {showing(x.names.length, x.total, 'names') && <> {showing(x.names.length, x.total, 'names')}</>}
            </li>
          ))}
        </ul>
      </div>
    </>
  )
}

/** The route's plain sentence; else the stored words, which were recorded (GK B (110) P7); else Not recorded. */
function disclosure(r: ContingencyReadable, k: DisclosureKey): string {
  return r.disclosures[k] ?? r.scope[k] ?? `${DISCLOSURE_SUBJECT[k]}: ${NOT_RECORDED}`
}

/** The route's asset nouns (Unit, Battery, Grid link, Asset) in lower case, singular and plural. */
const KIND_WORDS: Record<string, [string, string]> = {
  Unit: ['unit', 'units'], Battery: ['battery', 'batteries'], 'Grid link': ['grid link', 'grid links'], Asset: ['asset', 'assets'],
}

/** The outaged assets grouped by kind, in first-seen order: the names first, the kind once in brackets
 *  ("GT 1, GT 2 (units); Grid import (grid link)"), UX (57). */
export function outagedGroups(outaged: { kind: string; name: string }[]): { names: string[]; kind: string }[] {
  const groups = new Map<string, string[]>()
  for (const o of outaged) groups.set(o.kind, [...(groups.get(o.kind) ?? []), o.name])
  return [...groups].map(([kind, names]) => {
    const [one, many] = KIND_WORDS[kind] ?? [kind.toLowerCase(), kind.toLowerCase()]
    return { names, kind: names.length > 1 ? many : one }
  })
}

function EventRow({ e, i, amount }: { e: ContingencyEvent; i: number; amount: (v: number | null) => string }) {
  const cell = 'text-right font-mono tabular-nums'
  const cut = showing(e.outaged.length, e.outaged_total, 'assets')
  return (
    <tr data-testid={`contingency-event-${i}`} data-covered={String(e.covered)}>
      <td className="py-0.5 pr-2 text-text">
        {e.kind_label}
        {/* The name only when it says more than the label ("Grid loss: Grid loss" says nothing twice). */}
        {e.name && displayName(e.name) !== e.kind_label ? <>: <AssetName id={e.name} /></> : null}
      </td>
      <td className="py-0.5 pr-2 text-text">
        {e.outaged.length
          ? outagedGroups(e.outaged).map((g, j) => (
            <span key={j}>
              {j ? '; ' : ''}
              {g.names.map((n, k) => <span key={k}>{k ? ', ' : ''}<AssetName id={n} /></span>)}
              {` (${g.kind})`}
            </span>
          ))
          : 'None listed'}
        {cut && <span className="text-muted"> {cut}</span>}
      </td>
      <td className={cell}>{plain(e.frequency_per_year)}</td>
      <td className={cell}>{plain(e.duration_h)}</td>
      <td className={cell}>{share(e.weight)}</td>
      <td className={cell}>{amount(e.cost)}</td>
      <td className={cell}>{plain(e.expected_shortfall_mwh_per_yr)}</td>
      <td className={`${cell} ${e.covered === false ? 'text-warn font-semibold' : ''}`}>{covered(e.covered)}</td>
    </tr>
  )
}
