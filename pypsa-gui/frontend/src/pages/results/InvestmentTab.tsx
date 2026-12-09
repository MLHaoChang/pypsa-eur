// Results → Investment (IC P3 WP3.5; spec §12). The shell of the investment
// case: completeness chips from the commercial results, and the sections the
// P3 editors fill (Participants WP3.6, Library WP3.7a, Tariff WP3.7b, Contracts
// WP3.7c), and the P4 finance case (Finance inputs WP4.7a, Investment case
// WP4.7b). A result the server does not establish is shown as such — never as
// a zero (ADR-0001).
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import EmptyState from '../../components/EmptyState'
import {
  commercialApi, NoCommercialConfigError, SolverInFlightError, type BillingPayload,
  type ValueFlowsPayload,
} from '../../api/commercial'
import { useUIStore } from '../../store/uiStore'
import { openSectionInExpert, openSectionInGuided } from '../../layout/flowNavigation'
import { nk } from '../../utils/queryKeys'
import { CompletenessChips, type CompletenessRow } from '../../components/CompletenessChips'
import { fmtAmount } from './investment/valueFlows'
import ValueFlowsView from './investment/ValueFlowsView'
import { InputsLink } from './commercialResults'
import InvestmentCaseView from './investment/InvestmentCaseView'
import BusinessCaseLines from './investment/BusinessCaseLines'
import { SiteConnectionNeeded, SiteConnectionSummary } from '../economics/SiteConnectionLink'
import { useReliabilityGoal } from '../../hooks/useReliabilityGoal'
import GridExtensionCard, { GRID_EXTENSION_WORDS } from './GridExtensionCard'

const SECTIONS = [
  { id: 'participants', label: 'Participants' },
  { id: 'bill', label: 'Bill' },
  { id: 'case', label: 'Investment case' },
  { id: 'business_case', label: 'Business case' },
  // Island sites only (homer-parity 03d); the same card as Guided's Results.
  { id: 'grid_extension', label: GRID_EXTENSION_WORDS.title },
] as const
type SectionId = typeof SECTIONS[number]['id']
const isSection = (v: string | null): v is SectionId => SECTIONS.some(s => s.id === v)

export { fmtAmount }

/** The error a result query ended in, as the user should read it. */
export function loadFailure(error: unknown): string {
  return error instanceof SolverInFlightError
    ? 'A solve is running; the result follows when it finishes.'
    : error instanceof NoCommercialConfigError
      ? 'Set the site connection first.'
      : 'It could not be loaded.'
}

export function completeness(billing: BillingPayload | null | undefined,
                             flows: ValueFlowsPayload | null | undefined,
                             billingError?: unknown): CompletenessRow[] {
  // `ok` only when EVERY period has a total: one missing period of a
  // multi-period bill is a bill not established (never "ok").
  const periods = Object.entries(billing?.summary ?? {})
  const missing = periods.filter(([, v]) => !v || v.total == null).map(([k]) => k)
  const billOk = !!billing && periods.length > 0 && missing.length === 0
  const participants = flows?.status === 'ok' ? 'ok'
    : flows?.status === 'value_flows_invalid' ? 'failed' : 'not_established'
  const cons = flows?.conservation_ok
  return [
    { name: 'bill', label: 'Bill', status: billingError ? 'failed' : billOk ? 'ok' : 'not_established',
      note: billingError ? loadFailure(billingError)
        : !billing ? 'no bill: solve with a commercial config first'
          : missing.length ? `not established for ${missing.join(', ')}` : null },
    { name: 'participants', label: 'Participants', status: participants,
      note: flows?.status === 'ok' ? null : (flows?.reason ?? 'no value-flow result') },
    { name: 'conservation', label: 'Value-flow balance',
      status: cons === true ? 'ok' : cons === false ? 'failed' : 'not_established' },
  ]
}

/** One next step when the site connection is what is missing: the line above holds its action. */
const CONNECTION_FIRST = 'Needs the site connection first: use the action above.'

export function BillSection({ billing, error, connectionMissing }: { billing: BillingPayload | null | undefined;
                                           error: unknown; connectionMissing?: boolean }) {
  if (error) {
    return <p className="text-[11px] text-warn py-2" data-testid="ic-bill-error">
      The bill: {loadFailure(error)}</p>
  }
  if (!billing) {
    return <EmptyState testId="ic-bill-state" title="Not yet available">
      {connectionMissing ? CONNECTION_FIRST : 'Solve with a commercial config first to see the bill.'}
    </EmptyState>
  }
  const periods = Object.entries(billing.summary ?? {})
  return (
    <div className="space-y-3" data-testid="ic-bill-table">
      {billing.gap_summary?.gates?.length > 0 && (
        <p className="text-[11px] text-warn">Gates: {billing.gap_summary.gates.join(', ')}</p>
      )}
      {periods.map(([period, s]) => (
        <table key={period} className="text-[11px] w-full max-w-md">
          <caption className="text-left text-muted">{period === '_' ? 'Modelled year' : period}</caption>
          <thead><tr><th scope="col" className="text-left">Item</th>
            <th scope="col" className="text-right">Amount</th></tr></thead>
          <tbody>
            {s === null ? (
              <tr><td colSpan={2} className="text-muted">not established</td></tr>
            ) : Object.entries(s.per_item).map(([item, v]) => (
              <tr key={item}>
                <td>{item}</td>
                <td className="text-right">{fmtAmount(v)}</td>
              </tr>
            ))}
            {s && (
              <tr className="border-t border-border">
                <td>Total</td>
                <td className="text-right">{fmtAmount(s.total)}</td>
              </tr>
            )}
          </tbody>
        </table>
      ))}
    </div>
  )
}

export default function InvestmentTab() {
  const project = useUIStore(s => s.currentProject)
  const billing = useQuery({ queryKey: nk(project, 'results', 'billing'),
                             queryFn: () => commercialApi.getBilling() })
  const flows = useQuery({ queryKey: nk(project, 'results', 'value_flows'),
                           queryFn: () => commercialApi.getValueFlowsResult() })
  const commercial = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                                queryFn: () => commercialApi.getCommercial() })
  // An open PoC (the island's normally open tie, H4): no grid in operation, so
  // no connection, tariff or export to set.
  const poc = useQuery({ queryKey: nk(project, 'commercial', 'poc'),
                         queryFn: () => commercialApi.getPocState() })
  const island = poc.data?.open === true
  // A section asked for with the tab (`requestResultsTab('investment', 'case')`)
  // opens once, then the user's choice holds.
  const sectionRequest = useUIStore(s => s.resultsSectionRequest)
  const clearSectionRequest = useUIStore(s => s.clearResultsSectionRequest)
  const [chosen, setSection] = useState<SectionId>(
    () => (isSection(sectionRequest) ? sectionRequest : 'participants'))
  useEffect(() => {
    if (!sectionRequest) return
    if (isSection(sectionRequest)) setSection(sectionRequest)
    clearSectionRequest()
  }, [sectionRequest, clearSectionRequest])
  // The grid-extension section exists for an island site only.
  const goal = useReliabilityGoal()
  const offGrid = !goal.isPending && goal.archetype === 'off_grid'
  const shown = SECTIONS.filter(s => s.id !== 'grid_extension' || offGrid)
  const section: SectionId = shown.some(s => s.id === chosen) ? chosen : 'participants'
  const expert = useUIStore(s => s.uiMode === 'expert')
  const openCommercial = () => {
    if (expert) openSectionInExpert('commercial')
    else openSectionInGuided('commercial')
  }
  const tabs = useRef<Array<HTMLButtonElement | null>>([])

  const onKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const last = shown.length - 1
    const next = e.key === 'ArrowRight' ? (i + 1) % shown.length
      : e.key === 'ArrowLeft' ? (i + last) % shown.length
        : e.key === 'Home' ? 0 : e.key === 'End' ? last : null
    if (next === null) return
    e.preventDefault()
    setSection(shown[next].id)
    tabs.current[next]?.focus()
  }

  const participantsText = flows.isError
    ? `The value-flow result: ${loadFailure(flows.error)}`
    : flows.data == null
      ? 'No value-flow result yet: solve the project with a commercial config.'
      : flows.data.status === 'ok'
        ? 'Participants and value flows are set.'
        : flows.data.status === 'value_flows_invalid'
          ? `The stored participants do not validate${flows.data.reason ? `: ${flows.data.reason}` : '.'}`
          : (flows.data.reason ?? 'No participants are set for this project.')

  // A result that says there is no (valid) commercial config is not a dead end:
  // a line points at the one editor, in Connection & grid.
  const rootMissing = [billing.error, flows.error].some(e => e instanceof NoCommercialConfigError)
    || (commercial.isSuccess && !commercial.data?.poc_link)

  return (
    <div className="space-y-3" data-testid="investment-tab">
      {island ? (
        <p className="text-[11px] text-muted" data-testid="ic-island">
          Island: no grid in operation; compared with the island as it stands today. The tie
          {' '}{poc.data?.poc_link} is open, so there is no connection, tariff or export to set.
        </p>
      ) : rootMissing ? (section !== 'case' && <SiteConnectionNeeded />) : commercial.isSuccess && <SiteConnectionSummary />}
      <CompletenessChips rows={completeness(billing.data, flows.data,
                                            billing.isError ? billing.error : undefined)}
                         testId="ic-completeness"
                         itemTestIdPrefix="ic-section-" label="Investment case completeness" />
      <div role="tablist" aria-label="Investment case sections" className="flex gap-1 border-b border-border">
        {shown.map((s, i) => (
          <button key={s.id} ref={el => { tabs.current[i] = el }} type="button" role="tab"
                  id={`ic-tab-${s.id}`} aria-selected={section === s.id}
                  aria-controls={section === s.id ? `ic-panel-${s.id}` : undefined}
                  tabIndex={section === s.id ? 0 : -1}
                  onClick={() => setSection(s.id)} onKeyDown={e => onKey(e, i)}
                  className={`text-[11px] px-2 py-1 ${section === s.id ? 'border-b-2 border-accent' : 'text-muted'}`}>
            {s.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`ic-panel-${section}`} aria-labelledby={`ic-tab-${section}`}
           tabIndex={0}>
        {section === 'bill' && (
          <BillSection billing={billing.data} error={billing.isError ? billing.error : null}
            connectionMissing={!island && rootMissing} />
        )}
        {section === 'participants' && (
          <div className="space-y-3">
            {/* Read only: the participants are edited in section 7, block 7e (K1). */}
            <div className="flex justify-end">
              <InputsLink block="parties" label="Edit in section 7 ›" testId="ic-participants-edit-link"
                          backTo="Participants" back={{ tab: 'investment', section: 'participants' }} />
            </div>
            {flows.data?.status === 'ok' ? <ValueFlowsView payload={flows.data} /> : (
              <EmptyState testId="ic-participants-state"
                title={flows.isError ? 'Not available' : flows.data == null ? 'Not yet available' : 'Not set'}>
                {flows.data == null && !flows.isError && !island && rootMissing ? CONNECTION_FIRST : participantsText}</EmptyState>
            )}
            <p className="text-[11px] text-muted" data-testid="ic-edit-in-economics">
              The tariff, contracts, finance inputs and participants are set in Commercial &amp; parties.{' '}
              <button type="button" className="underline" onClick={openCommercial}>
                Open Commercial &amp; parties
              </button>
            </p>
          </div>
        )}
        {section === 'case' && <InvestmentCaseView connectionMissing={!island && rootMissing} />}
        {section === 'business_case' && <BusinessCaseLines />}
        {section === 'grid_extension' && <GridExtensionCard />}
      </div>
    </div>
  )
}
