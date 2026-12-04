// Results › Commercial & finance › Bill (guided-results 08): the site's energy bill of the last
// run, one row per tariff component, per period, in the project currency. The figure is
// `per_item_sampled`, the one the investment case takes as its electricity cost
// (services/results/value_flows.py), so the two tabs agree.
import { useQuery } from '@tanstack/react-query'
import { commercialApi, type BillingPayload } from '../../api/commercial'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { NOT_RUN, fmtAmount, periodLabel, useProjectCurrency } from './commercialResults'

type Period = { per_item?: Record<string, number | null>; per_item_sampled?: Record<string, number | null>;
                unsupported_items?: string[]; complete?: boolean }

export function BillTable({ payload, currency }: { payload: BillingPayload; currency: string }) {
  const periods = Object.entries(payload.per_period).filter(([, p]) => p != null) as Array<[string, Period]>
  if (periods.length === 0) {
    return <p className="text-[11px] text-muted" data-testid="bill-empty">
      No tariff is set, so there is no bill. Set one in the commercial section.</p>
  }
  return (
    <div className="space-y-3" data-testid="bill">
      {periods.map(([k, p]) => {
        const items = Object.entries(p.per_item_sampled ?? p.per_item ?? {})
        const known = items.filter(([, v]) => v != null) as Array<[string, number]>
        const total = known.reduce((a, [, v]) => a + v, 0)
        return (
          <section key={k} className="rounded-card border border-border bg-bg overflow-hidden" data-testid={`bill-period-${k}`}>
            <header className="px-4 py-2.5 border-b border-border bg-bg-2 flex justify-between items-center">
              <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">Bill · {periodLabel(k)}</span>
              <span className="text-[11px] text-muted">{currency}</span>
            </header>
            <div className="p-3 space-y-2">
              <table className="w-full text-[11.5px]">
                <thead>
                  <tr className="border-b border-border text-muted">
                    <th className="text-left py-1 font-medium">Tariff component</th>
                    <th className="text-right py-1 font-medium">Amount ({currency})</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map(([id, v]) => (
                    <tr key={id} className="border-b border-border/40" data-testid={`bill-item-${id}`}>
                      <td className="py-1 text-text font-mono">{id}</td>
                      <td className="py-1 text-right font-mono text-text">{fmtAmount(v)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr data-testid="bill-total">
                    <td className="py-1 font-semibold text-text">Total</td>
                    <td className="py-1 text-right font-mono font-semibold text-text">{fmtAmount(total)}</td>
                  </tr>
                </tfoot>
              </table>
              {known.length < items.length && (
                <p className="text-[11px] text-muted" data-testid="bill-unpriced">
                  {items.length - known.length} component(s) could not be priced and are left out of the total.</p>
              )}
              <p className="text-[11px] text-muted">
                The months the run covers, unscaled: the same electricity cost the investment case uses.</p>
            </div>
          </section>
        )
      })}
    </div>
  )
}

export default function BillTab() {
  const project = useUIStore(s => s.currentProject)
  const currency = useProjectCurrency()
  const { data, isSuccess } = useQuery({ queryKey: nk(project, 'results', 'billing'),
                                         queryFn: () => commercialApi.getBilling() })
  if (!isSuccess) return null
  return data ? <BillTable payload={data} currency={currency} />
    : <p className="text-[11px] text-muted" data-testid="bill-not-run">{NOT_RUN}</p>
}
