// Results › Commercial & finance › Bill (guided-results 08): the site's energy bill of the last
// run, one row per tariff component, per period, in the project currency. The figure is
// `per_item_sampled`, the one the investment case takes as its electricity cost
// (services/results/value_flows.py), so the two tabs agree.
import { useQuery } from '@tanstack/react-query'
import EmptyState from '../../components/EmptyState'
import ResultsOutOfDate from '../../components/ResultsOutOfDate'
import { commercialApi, type BillingPayload } from '../../api/commercial'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { InputsLink, NoFigures, amountText, currencySymbol, idWords, periodLabel, useProjectCurrency, useTariffUnits } from './commercialResults'

type Period = { per_item?: Record<string, number | null>; per_item_sampled?: Record<string, number | null> }

export function BillTable({ payload, currency, units = {} }: {
  payload: BillingPayload; currency: string; units?: Record<string, string> }) {
  const periods = Object.entries(payload.per_period).filter(([, p]) => p != null) as Array<[string, Period]>
  if (periods.length === 0) {
    return (
      <EmptyState testId="bill-empty" title="Not yet available">
        No tariff is set in Tariffs and contracts, so there is no bill. <InputsLink />
      </EmptyState>
    )
  }
  return (
    <div className="space-y-3" data-testid="bill">
      <div className="flex justify-end"><InputsLink /></div>
      {periods.map(([k, p]) => {
        const items = Object.entries(p.per_item_sampled ?? p.per_item ?? {})
        const known = items.filter(([, v]) => v != null) as Array<[string, number]>
        const total = known.reduce((a, [, v]) => a + v, 0)
        return (
          <section key={k} className="rounded-card border border-border bg-bg overflow-hidden" data-testid={`bill-period-${k}`}>
            <header className="px-4 py-2.5 border-b border-border bg-bg-2 flex justify-between items-center">
              <span className="text-[12.5px] font-semibold text-text tracking-[-0.005em]">Bill · {periodLabel(k)}</span>
            </header>
            <div className="p-3 space-y-2">
              <table className="w-full text-[11.5px]">
                <thead>
                  <tr className="border-b border-border text-muted">
                    <th className="text-left py-1 font-medium">Tariff component</th>
                    <th className="text-left py-1 font-medium">Charged</th>
                    <th className="text-right py-1 font-medium">Amount ({currencySymbol(currency)})</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map(([id, v]) => (
                    <tr key={id} className="border-b border-border/40" data-testid={`bill-item-${id}`}>
                      <td className="py-1 text-text">{idWords(id)}</td>
                      <td className="py-1 text-muted">{units[id] ?? '—'}</td>
                      <td className="py-1 text-right font-mono text-text">{amountText(v, currency)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr data-testid="bill-total">
                    <td className="py-1 font-semibold text-text">Total</td>
                    <td />
                    <td className="py-1 text-right font-mono font-semibold text-text">{amountText(total, currency)}</td>
                  </tr>
                </tfoot>
              </table>
              {known.length < items.length && (
                <p className="text-[11px] text-muted" data-testid="bill-unpriced">
                  —: {items.length - known.length === 1 ? '1 component is' : `${items.length - known.length} components are`} not
                  priced for this run, so {items.length - known.length === 1 ? 'it is' : 'they are'} left out of the total.</p>
              )}
              <p className="text-[11px] text-muted" data-testid="bill-matches-case">
                The same figures are the electricity cost lines in Investment case, for the months the run covers.</p>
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
  const units = useTariffUnits()
  const stale = useResultsOutOfDate()
  const { data, isSuccess, isError } = useQuery({ queryKey: nk(project, 'results', 'billing'),
                                                  queryFn: () => commercialApi.getBilling() })
  if (!isSuccess && !isError) return null
  return (
    <div data-testid="results-view-bill">
      {isError ? <NoFigures failed what="bill" />
        : stale ? <ResultsOutOfDate />
        : data ? <BillTable payload={data} currency={currency} units={units} /> : <NoFigures failed={false} what="bill" />}
    </div>
  )
}
