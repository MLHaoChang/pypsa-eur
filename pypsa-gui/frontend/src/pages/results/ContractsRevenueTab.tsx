// Results › Commercial & finance › Contracts & revenue (guided-results 08): each contract of the
// last run with its volume, what it settled per MWh and the amount, plus the CFE score where the
// run has one. All read from GET /results/billing (`contracts.lines`) and /results/cfe_score; the
// price is the settled amount over the volume, so a contract-for-difference shows its spread.
import { useQuery } from '@tanstack/react-query'
import { commercialApi, type BillingPayload, type CfeScorePayload } from '../../api/commercial'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { NOT_RUN, fmtAmount, fmtMwh, fmtPrice, periodLabel, useProjectCurrency } from './commercialResults'

type Line = BillingPayload['contracts']['lines'][number]

export const STREAM_LABEL: Record<string, string> = {
  ppa_energy: 'PPA energy', ppa_excess_mwh: 'PPA volume over the cap (not settled)',
  ppa_sleeving_fee: 'PPA sleeving fee', lease_payment: 'Lease payment',
}
const streamLabel = (s: string) => STREAM_LABEL[s] ?? s.replace(/_/g, ' ')

/** Settled amount per MWh; blank when the line has no volume. */
export const settledPrice = (l: Line): number | null =>
  (l.quantity_mwh != null && l.amount != null && l.quantity_mwh > 0 ? l.amount / l.quantity_mwh : null)

const periodKey = (l: Line) => (l.period == null ? '_' : String(l.period))

export function CfeScoreLine({ cfe }: { cfe: CfeScorePayload | null }) {
  const rows = Object.entries(cfe?.per_period ?? {})
    .map(([k, v]) => [k, v.score as number | null | undefined] as const)
    .filter(([, s]) => s != null && Number.isFinite(s))
  if (rows.length === 0) return null
  return (
    <p className="text-[11.5px] text-text" data-testid="cfe-score">
      CFE score (hourly carbon-free matching of the site's load):{' '}
      {rows.map(([k, s], i) => (
        <span key={k} className="font-mono">{i > 0 ? ', ' : ''}{rows.length > 1 || k !== '_' ? `${periodLabel(k)} ` : ''}{(s! * 100).toFixed(1)} %</span>
      ))}</p>
  )
}

export function ContractsTable({ payload, cfe, currency }: {
  payload: BillingPayload; cfe: CfeScorePayload | null; currency: string }) {
  const lines = payload.contracts.lines
  const periods = [...new Set(lines.map(periodKey))]
  if (lines.length === 0) {
    return (
      <div className="space-y-2" data-testid="contracts-revenue">
        <p className="text-[11px] text-muted" data-testid="contracts-empty">
          No contract settled in this run. Add a PPA or lease in the commercial section.</p>
        <CfeScoreLine cfe={cfe} />
      </div>
    )
  }
  return (
    <div className="space-y-3" data-testid="contracts-revenue">
      <CfeScoreLine cfe={cfe} />
      {periods.map(k => (
        <section key={k} className="rounded-card border border-border bg-bg overflow-hidden" data-testid={`contracts-period-${k}`}>
          <header className="px-4 py-2.5 border-b border-border bg-bg-2 flex justify-between items-center">
            <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">Contracts · {periodLabel(k)}</span>
            <span className="text-[11px] text-muted">{currency}</span>
          </header>
          <div className="p-3 space-y-2">
            <table className="w-full text-[11.5px]">
              <thead>
                <tr className="border-b border-border text-muted">
                  <th className="text-left py-1 font-medium">Contract</th>
                  <th className="text-left py-1 font-medium">Line</th>
                  <th className="text-left py-1 font-medium">Paid by → to</th>
                  <th className="text-right py-1 font-medium">Volume (MWh)</th>
                  <th className="text-right py-1 font-medium">Settled ({currency}/MWh)</th>
                  <th className="text-right py-1 font-medium">Amount ({currency})</th>
                </tr>
              </thead>
              <tbody>
                {lines.filter(l => periodKey(l) === k).map((l, i) => (
                  <tr key={`${l.contract_id}-${l.value_stream}-${i}`} className="border-b border-border/40"
                      data-testid={`contract-line-${l.contract_id}-${l.value_stream}`}>
                    <td className="py-1 text-text font-mono">{l.contract_id}</td>
                    <td className="py-1 text-text">{streamLabel(l.value_stream)}</td>
                    <td className="py-1 text-muted">{l.payer ?? '—'} → {l.payee ?? '—'}</td>
                    <td className="py-1 text-right font-mono text-text">{fmtMwh(l.quantity_mwh)}</td>
                    <td className="py-1 text-right font-mono text-text">{fmtPrice(settledPrice(l))}</td>
                    <td className="py-1 text-right font-mono text-text">{fmtAmount(l.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="text-[11px] text-muted">
              The payer pays the payee the amount. The price is the amount over the volume, so a
              contract for difference shows its spread to the reference price.</p>
          </div>
        </section>
      ))}
    </div>
  )
}

export default function ContractsRevenueTab() {
  const project = useUIStore(s => s.currentProject)
  const currency = useProjectCurrency()
  const bill = useQuery({ queryKey: nk(project, 'results', 'billing'), queryFn: () => commercialApi.getBilling() })
  const cfe = useQuery({ queryKey: nk(project, 'results', 'cfe_score'), queryFn: () => commercialApi.getCfeScore() })
  if (!bill.isSuccess) return null
  return bill.data ? <ContractsTable payload={bill.data} cfe={cfe.data ?? null} currency={currency} />
    : <p className="text-[11px] text-muted" data-testid="contracts-not-run">{NOT_RUN}</p>
}
