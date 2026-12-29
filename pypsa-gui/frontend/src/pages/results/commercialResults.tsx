// Shared by Results › Commercial & finance › Bill and Contracts & revenue (guided-results 08):
// the project currency, the tariff units, the empty/failed/out-of-date states, the link to the
// inputs and the figure formats. Both tabs only lay out what GET /results/billing and
// /results/cfe_score return; nothing is priced here.
import { useQuery } from '@tanstack/react-query'
import ResultState from '../../components/ResultState'
import ResultsOutOfDate from '../../components/ResultsOutOfDate'
import { financeApi } from '../../api/finance'
import { simulationApi } from '../../api/simulation'
import { useUIStore, type EconomicsTab } from '../../store/uiStore'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { displayName } from '../../utils/displayName'
import { nk } from '../../utils/queryKeys'
import { signedMoney } from '../../utils/money'
import { openSectionInGuided, withReturnFrom } from '../../layout/flowNavigation'
import { openPanel } from './openPanel'
import { failedReadState } from '../../components/ResultState'

/** The project's currency: the finance inputs' (blank reads EUR, as their form says). */
export function useProjectCurrency(): string {
  const project = useUIStore(s => s.currentProject)
  const finance = useQuery({ queryKey: nk(project, 'simulation', 'finance'),
                             queryFn: () => financeApi.getFinance(), retry: false })
  return finance.data?.finance?.currency || 'EUR'
}

/** Every `TariffUnit` of models/commercial.py has its words here (a test reads the model). */
export const UNIT_WORDS: Record<string, string> = {
  per_kwh: 'per kWh', per_kw_month: 'per kW and month', per_kw_year: 'per kW and year',
  per_month: 'per month', per_kva_year: 'per kVA and year', per_day: 'per day',
}
/** Each import-tariff item's charging unit, by item id (the bill mixes them). */
export function useTariffUnits(): Record<string, string> {
  const project = useUIStore(s => s.currentProject)
  const { data } = useQuery({ queryKey: nk(project, 'simulation', 'solver_config'),
                              queryFn: () => simulationApi.getSolverConfig(), retry: false })
  const items = ((data?.commercial as { import_tariff?: { items?: Array<{ id: string; unit?: string }> } } | undefined)
    ?.import_tariff?.items ?? [])
  return Object.fromEntries(items.map(i => [i.id, (i.unit && UNIT_WORDS[i.unit]) || '—']))
}

/** An id as words, with the commercial acronyms `displayName` does not know. */
export const idWords = (id: string) => displayName(id).replace(/\bPpa\b/g, 'PPA').replace(/\bIpp\b/g, 'IPP')

/** A period key: "_" is the whole run (a single-period solve), else the investment year. */
export const periodLabel = (k: string) => (k === '_' ? 'Whole run' : k)

/** One notation per tab: money() with the minus before the symbol. */
export const amountText = (v: number | null | undefined, currency: string) =>
  (v == null || !Number.isFinite(v) ? '—' : signedMoney(v, currency))
/** The currency's symbol for a header ("€"), the code when it has none. */
export const currencySymbol = (currency: string) => signedMoney(0, currency).replace(/[\s\u00a0]*0$/, '') || currency
export const fmtMwh = (v: number | null | undefined) =>
  (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 }))
export const fmtPrice = (v: number | null | undefined) =>
  (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }))

/** Bring the block into view; with `openAt`, unfold its editors and go on to that heading, which stands there once
 *  they have loaded. */
function showBlock(block: EconomicsTab, openAt?: string): void {
  document.querySelector(`[data-testid="commercial-block-${block}"]`)?.scrollIntoView?.({ block: 'start' })
  if (!openAt) return
  const edit = document.querySelector<HTMLDetailsElement>(`[data-testid="commercial-edit-${block}"]`)
  if (edit) edit.open = true
  const toHeading = (tries: number) => {
    const heading = document.getElementById(openAt)
    if (heading) heading.scrollIntoView?.({ block: 'start' })
    else if (tries > 0) setTimeout(() => toHeading(tries - 1), 100)
  }
  toHeading(30)
}

/** Link to a section-7 block (default 7a, the tariffs), with a Back pill to
 *  where it was clicked. Guided opens section 7 in place at that block; Expert
 *  opens the block's tab. */
export function InputsLink({ block = 'prices', label = 'Tariffs and contracts ›', testId = 'commercial-inputs-link',
  backTo = 'Results & reports', back, openAt }:
  { block?: EconomicsTab; label?: string; testId?: string; backTo?: string
    /** The id of a heading in the block's editors to open at. */
    openAt?: string
    /** The Results tab (and block) the link sits in, which Back shows again. */
    back?: { tab: string; section?: string } } = {}) {
  return (
    <button type="button" className="text-[11px] underline text-link" data-testid={testId}
            onClick={() => { withReturnFrom(() => {
              if (useUIStore.getState().uiMode === 'guided') {
                openSectionInGuided('commercial')
                // The block renders on the next frame; bring it into view.
                setTimeout(() => showBlock(block, openAt), 0)
                return
              }
              useUIStore.getState().requestEconomicsTab(block)
              openPanel('commercial', 'economics')
              if (openAt) setTimeout(() => showBlock(block, openAt), 0)
            }, backTo)
            // Without it, Back reopens Results on its first tab (as showResultsTab's `back`).
            const o = useUIStore.getState().flowReturn
            if (back && o) useUIStore.setState({ flowReturn: { ...o, resultsBack: back } }) }}>
      {label}</button>
  )
}

/** What a tab shows instead of figures: not run, out of date, or the read failed. */
export function NoFigures({ failed, error, what }:
  ({ failed: true; error: unknown } | { failed: false; error?: undefined }) & { what: string }) {
  const stale = useResultsOutOfDate()
  if (failed) {
    return <ResultState state={failedReadState(error)} reason={`The ${what} could not be read. Try again in a moment.`} />
  }
  if (stale) return <ResultsOutOfDate />
  return <ResultState state="not_run" reason={`Run the optimisation to see the ${what}.`} />
}
