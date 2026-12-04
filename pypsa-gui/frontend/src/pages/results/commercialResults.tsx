// Shared by Results › Commercial & finance › Bill and Contracts & revenue (guided-results 08):
// the project currency, the period label and the number cells. Both tabs only lay out what
// GET /results/billing and /results/cfe_score return; nothing is priced here.
import { useQuery } from '@tanstack/react-query'
import { financeApi } from '../../api/finance'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

/** The project's currency: the finance inputs' (blank reads EUR, as their form says). */
export function useProjectCurrency(): string {
  const project = useUIStore(s => s.currentProject)
  const finance = useQuery({ queryKey: nk(project, 'simulation', 'finance'),
                             queryFn: () => financeApi.getFinance(), retry: false })
  return finance.data?.finance?.currency || 'EUR'
}

/** A period key: "_" is the whole run (a single-period solve), else the investment year. */
export const periodLabel = (k: string) => (k === '_' ? 'Whole run' : k)

const NUM = { minimumFractionDigits: 0, maximumFractionDigits: 0 } as const
export const fmtAmount = (v: number | null | undefined) =>
  (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, NUM))
export const fmtMwh = (v: number | null | undefined) =>
  (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 }))
export const fmtPrice = (v: number | null | undefined) =>
  (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }))

export const NOT_RUN = 'Run a study first: the bill and the contracts are read from the last run.'
