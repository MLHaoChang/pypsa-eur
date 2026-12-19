// Each non-owner party's NPV of the investment case (site-commercial-ux 04,
// K4): read from the report's participants section (`party_npv`). A party the
// owner's case cannot value reads "not established" with its reason in
// words — never 0.
import { useQuery } from '@tanstack/react-query'
import { commercialApi } from '../../../api/commercial'
import type { InvestmentCaseReportPayload } from '../../../api/types'
import { useUIStore } from '../../../store/uiStore'
import { displayName } from '../../../utils/displayName'
import { nk } from '../../../utils/queryKeys'
import { Tag } from '../../../components/PageKit'
import { ISLAND_SOURCE_WORDS } from '../../islandWords'
import { InputsLink } from '../commercialResults'
import { fmtHeadline, payloadOf, reportCurrency } from './financeModel'

export interface PartyNpvRow {
  participant: string
  npv: number | null
  reason: string | null
  incremental: boolean
  basis: string | null
}

/** Why a party's NPV is not established, as the end of a sentence. */
const REASONS: Record<string, string> = {
  party_has_no_lines: 'no money flows to or from it',
  party_lines_outside_owner_case: "it has cash outside the owner's case",
  party_amount_unknown: 'a year of its cash is not established',
  counterfactual_not_established: "the owner's counterfactual is not established",
  wacc_nominal_missing: 'the WACC is not set',
  party_npv_not_established: 'its cash cannot be discounted at the WACC',
}

export function partyReasonWords(code: string | null): string {
  return `Not established: ${(code && REASONS[code]) || 'the case does not say why'}.`
}

/** Where a not-established reason is fixed, when the board or Finance inputs can
 *  fix it (UX rule af): the WACC in Finance inputs, cash outside the owner's case
 *  in section 7. The other reasons have owner-level causes the board does not
 *  edit (or no named field), so they link nowhere. */
export function partyReasonFix(code: string | null): 'finance' | 'parties' | null {
  if (code === 'wacc_nominal_missing') return 'finance'
  if (code === 'party_lines_outside_owner_case') return 'parties'
  return null
}

/** The basis of every party figure, as a sentence. */
export const PARTY_NPV_BASIS = "Pre-tax operating cash with the owner, at the owner case's WACC."

export function partyNpvRows(report: InvestmentCaseReportPayload): PartyNpvRow[] {
  const raw = payloadOf(report, 'participants').party_npv
  if (!Array.isArray(raw)) return []
  return raw.flatMap((r: unknown) => {
    if (typeof r !== 'object' || r === null) return []
    const o = r as Record<string, unknown>
    if (typeof o.participant !== 'string') return []
    return [{
      participant: o.participant,
      npv: typeof o.npv === 'number' && Number.isFinite(o.npv) ? o.npv : null,
      reason: typeof o.reason === 'string' ? o.reason : null,
      incremental: o.incremental === true,
      basis: typeof o.basis === 'string' ? o.basis : null,
    }]
  })
}

/** A party NPV to whole currency units: the residue of two equal legs
 *  (about 1e-5) reads as zero, never as a signed fraction of a cent. */
export function roundedNpv(v: number): number {
  return Math.round(v) || 0
}

/** The block as Results mounts it: party names from the stored value-flow
 *  config (the board's names), ids where a name is not stored. */
export function PartyNpvBlock({ report }: { report: InvestmentCaseReportPayload }) {
  const project = useUIStore(s => s.currentProject)
  const vf = useQuery({ queryKey: nk(project, 'value_flows', 'state'),
                        queryFn: () => commercialApi.getValueFlows(), retry: false })
  const names: Record<string, string> = {}
  for (const p of vf.data?.value_flows?.participants ?? []) {
    if (p && typeof p.id === 'string' && typeof p.name === 'string' && p.name.trim()) names[p.id] = p.name
  }
  return <PartyNpv report={report} names={names} />
}

export default function PartyNpv({ report, names = {} }: {
  report: InvestmentCaseReportPayload
  names?: Record<string, string>
}) {
  const rows = partyNpvRows(report)
  if (rows.length === 0) return null
  const currency = reportCurrency(report)
  const owner = payloadOf(report, 'participants').owner
  return (
    <section aria-labelledby="ic-party-npv" className="space-y-0.5" data-testid="ic-party-npv">
      <div className="flex items-center justify-between">
        <h4 id="ic-party-npv" className="font-semibold">NPV by party</h4>
        <InputsLink block="parties" label="Edit in section 7 ›" testId="ic-party-npv-edit-link"
                    backTo="Investment" back={{ tab: 'investment', section: 'case' }} />
      </div>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
        {typeof owner === 'string' && (
          <div className="contents">
            <dt className="text-muted">{displayName(names[owner] ?? owner)} (owner)</dt>
            <dd className="text-muted">The project NPV above.</dd>
          </div>
        )}
        {rows.map(r => (
          <div key={r.participant} className="contents">
            <dt className="text-muted">{displayName(names[r.participant] ?? r.participant)}</dt>
            <dd data-testid={`ic-party-npv-${r.participant}`} data-established={r.npv !== null}
                className={r.npv === null ? 'text-muted' : ''}>
              {r.npv === null ? partyReasonWords(r.reason) : fmtHeadline('money', roundedNpv(r.npv), currency)}
              {r.npv === null && r.reason === 'wacc_nominal_missing' && <>{' '}
                <InputsLink block="finance" label="Finance inputs ›" testId="ic-party-npv-finance-link"
                            backTo="Investment" back={{ tab: 'investment', section: 'case' }} /></>}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-muted flex items-center gap-1" data-testid="ic-party-npv-basis">
        <span>{PARTY_NPV_BASIS}{rows.some(r => r.incremental)
          ? ' Against the same counterfactual as the owner.' : ''}</span>
        <Tag>{ISLAND_SOURCE_WORDS.assumed}</Tag>
      </p>
    </section>
  )
}
