// Each non-owner party's NPV of the investment case (site-commercial-ux 04,
// K4): read from the report's participants section (`party_npv`). A party the
// owner's case cannot value reads "not established" with its reason in
// words — never 0.
import type { InvestmentCaseReportPayload } from '../../../api/types'
import { fmtHeadline, payloadOf, reportCurrency } from './financeModel'

export interface PartyNpvRow {
  participant: string
  npv: number | null
  reason: string | null
  incremental: boolean
  basis: string | null
}

const REASONS: Record<string, string> = {
  party_has_no_lines: 'no money flows to or from this party',
  party_lines_outside_owner_case: 'has money flows with parties other than the owner',
  party_amount_unknown: 'a year of its cash is not established',
  wacc_nominal_missing: 'the WACC is not set in Finance inputs',
}

export function partyReasonWords(code: string | null): string {
  if (!code) return ''
  return REASONS[code] ?? code.replace(/_/g, ' ')
}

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

export default function PartyNpv({ report }: { report: InvestmentCaseReportPayload }) {
  const rows = partyNpvRows(report)
  if (rows.length === 0) return null
  const currency = reportCurrency(report)
  const owner = payloadOf(report, 'participants').owner
  const basis = rows.find(r => r.basis)?.basis
  return (
    <section aria-labelledby="ic-party-npv" className="space-y-0.5" data-testid="ic-party-npv">
      <h4 id="ic-party-npv" className="font-semibold">NPV by party</h4>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
        {typeof owner === 'string' && (
          <div className="contents">
            <dt className="text-muted">{owner} (owner)</dt>
            <dd className="text-muted">the project NPV above</dd>
          </div>
        )}
        {rows.map(r => (
          <div key={r.participant} className="contents">
            <dt className="text-muted">{r.participant}</dt>
            <dd data-testid={`ic-party-npv-${r.participant}`} data-established={r.npv !== null}
                className={r.npv === null ? 'text-muted' : ''}>
              {r.npv === null
                ? `not established (${partyReasonWords(r.reason)})`
                : fmtHeadline('money', r.npv, currency)}
            </dd>
          </div>
        ))}
      </dl>
      {basis && (
        <p className="text-muted" data-testid="ic-party-npv-basis">
          Basis: {basis}{rows.some(r => r.incremental) ? ', against the same counterfactual as the owner' : ''}.</p>
      )}
    </section>
  )
}
