// Results › Commercial & finance › Contracts & revenue (guided-results 08): each contract of the
// last run with its volume, what it settled per MWh and the amount, plus the CFE score where the
// run has one. All read from GET /results/billing (`contracts.lines`) and /results/cfe_score; the
// price is the settled amount over the volume, so a contract-for-difference shows its spread.
import { useQuery } from '@tanstack/react-query'
import { commercialApi, type BillingPayload, type CfeScorePayload } from '../../api/commercial'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { figureHint, figureName } from '../../utils/figureWords'
import EmptyState from '../../components/EmptyState'
import { InputsLink, NoFigures, amountText, currencySymbol, idWords, fmtMwh, fmtPrice, periodLabel, useProjectCurrency } from './commercialResults'

type Line = BillingPayload['contracts']['lines'][number]

export const STREAM_LABEL: Record<string, string> = {
  ppa_energy: 'PPA energy', ppa_excess_mwh: 'PPA volume over the cap (not settled)',
  ppa_sleeving_fee: 'PPA sleeving fee', lease_payment: 'Lease payment',
  cfd_difference: 'Contract for difference', dr_availability: 'Demand response availability',
  dr_activation: 'Demand response activation', eaas_fee: 'Energy-as-a-service fee',
}
/** Every value stream the settlement emits has words (a test reads participants.py); an unknown one shows a dash, never its key. */
const streamLabel = (s: string) => STREAM_LABEL[s] ?? '—'
const partyWords = (p: string | null) => (p ? idWords(p) : '—')

/** Settled amount per MWh; blank when the line has no volume. */
export const settledPrice = (l: Line): number | null =>
  (l.quantity_mwh != null && l.amount != null && l.quantity_mwh > 0 ? l.amount / l.quantity_mwh : null)

const periodKey = (l: Line) => (l.period == null ? '_' : String(l.period))

export const CFE_LABEL = figureName('cfe_score')

export function CfeScoreLine({ cfe }: { cfe: CfeScorePayload | null }) {
  const rows = Object.entries(cfe?.per_period ?? {})
    .map(([k, v]) => [k, v.score as number | null | undefined] as const)
    .filter(([, s]) => s != null && Number.isFinite(s))
  if (rows.length === 0) return null
  return (
    <div>
    <p className="text-[11.5px] text-text" data-testid="cfe-score" title={figureHint('cfe_score')}>
      {CFE_LABEL}:{' '}
      {rows.map(([k, s], i) => (
        <span key={k} className="font-mono">{i > 0 ? ', ' : ''}{rows.length > 1 || k !== '_' ? `${periodLabel(k)} ` : ''}{(s! * 100).toFixed(1)} %</span>
      ))}</p>
    {!!cfe?.words?.length && (
      <p className="text-[10px] text-muted" data-testid="cfe-score-words">{cfe.words.join(' ')}</p>
    )}
    </div>
  )
}

interface Row { key: string; contract: string; line: string; parties: string; mwh: number | null
                price: number | null; amount: number | null; oldSolve?: string }

/** The rows of one period: each settled contract line, then the export when it is priced. */
function rowsOf(payload: BillingPayload, k: string): Row[] {
  const rows: Row[] = payload.contracts.lines.filter(l => periodKey(l) === k).map((l, i) => ({
    key: `${l.contract_id}-${l.value_stream}-${i}`, contract: idWords(l.contract_id),
    line: streamLabel(l.value_stream), parties: `${partyWords(l.payer)} → ${partyWords(l.payee)}`,
    mwh: l.quantity_mwh, price: settledPrice(l), amount: l.amount,
    oldSolve: l.flags.includes('ppa_recipe_changed') ? l.contract_id : undefined }))
  const ex = payload.export?.[k]
  if (ex) {
    rows.push({ key: 'export', contract: 'Export', line: 'Export revenue', parties: '—',
                mwh: ex.volume_mwh, price: ex.avg_price, amount: ex.revenue })
  }
  return rows
}

export function ContractsTable({ payload, cfe, currency }: {
  payload: BillingPayload; cfe: CfeScorePayload | null; currency: string }) {
  const periods = [...new Set([...payload.contracts.lines.map(periodKey), ...Object.keys(payload.export ?? {})])]
  if (periods.length === 0) {
    return (
      <div className="space-y-2" data-testid="contracts-revenue">
        <EmptyState testId="contracts-empty" title="Not yet available">
          No contracts are set in Tariffs and contracts. <InputsLink />
        </EmptyState>
        <CfeScoreLine cfe={cfe} />
      </div>
    )
  }
  const sym = currencySymbol(currency)
  return (
    <div className="space-y-3" data-testid="contracts-revenue">
      <div className="flex justify-between items-baseline gap-3 px-1">
        <CfeScoreLine cfe={cfe} />
        <InputsLink />
      </div>
      {periods.map(k => {
        const rows = rowsOf(payload, k)
        const noPrice = rows.some(r => r.price == null && !r.oldSolve)
        const oldSolve = rows.flatMap(r => r.oldSolve ?? [])
        return (
          <section key={k} className="rounded-card border border-border bg-bg overflow-hidden" data-testid={`contracts-period-${k}`}>
            <header className="px-4 py-2.5 border-b border-border bg-bg-2 flex justify-between items-center">
              <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">Contracts · {periodLabel(k)}</span>
            </header>
            <div className="p-3 space-y-2">
              <table className="w-full text-[11.5px]">
                <thead>
                  <tr className="border-b border-border text-muted">
                    <th className="text-left py-1 font-medium">Contract</th>
                    <th className="text-left py-1 font-medium">Line</th>
                    <th className="text-left py-1 font-medium">Paid by → to</th>
                    <th className="text-right py-1 font-medium">Volume (MWh)</th>
                    <th className="text-right py-1 font-medium">Price ({sym}/MWh)</th>
                    <th className="text-right py-1 font-medium">Amount ({sym})</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(r => (
                    <tr key={r.key} className="border-b border-border/40" data-testid={`contract-row-${r.key}`}>
                      <td className="py-1 text-text">{r.contract}</td>
                      <td className="py-1 text-text">{r.line}</td>
                      <td className="py-1 text-muted">{r.parties}</td>
                      <td className="py-1 text-right font-mono text-text">{fmtMwh(r.mwh)}</td>
                      <td className="py-1 text-right font-mono text-text">{fmtPrice(r.price)}</td>
                      <td className="py-1 text-right font-mono text-text">{amountText(r.amount, currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {noPrice && <p className="text-[11px] text-muted" data-testid="contracts-no-price">—: no volume, so no price.</p>}
              {oldSolve.length > 0 && (
                <p className="text-[11px] text-warn" data-testid="contracts-old-solve">
                  No price or amount for {[...new Set(oldSolve)].map(id => `“${id}”`).join(', ')}: the last solve charged it on the plant's whole output,
                  though it covers only a part. Run the solve again to see them.</p>)}
              <p className="text-[11px] text-muted">
                The payer pays the payee the amount; — marks a party the run does not name. The price is the amount over the volume, so a
                contract for difference shows its spread to the reference price.</p>
            </div>
          </section>
        )
      })}
    </div>
  )
}

export default function ContractsRevenueTab() {
  const project = useUIStore(s => s.currentProject)
  const currency = useProjectCurrency()
  const bill = useQuery({ queryKey: nk(project, 'results', 'billing'), queryFn: () => commercialApi.getBilling() })
  const cfe = useQuery({ queryKey: nk(project, 'results', 'cfe_score'), queryFn: () => commercialApi.getCfeScore() })
  if (!bill.isSuccess && !bill.isError) return null
  return (
    <div data-testid="results-view-contracts_revenue">
      {bill.isError ? <NoFigures failed error={bill.error} what="contracts" />
        : bill.data ? <ContractsTable payload={bill.data} cfe={cfe.data ?? null} currency={currency} />
        : <NoFigures failed={false} what="contracts" />}
    </div>
  )
}
