// Template-e2e 27 (TE2E-27-RUN-1): a generation-only plant with no load has no
// reliability study. Its Guided result is the optimisation's net revenue, with
// the NPV and IRR of its investment case beside it; never "Go to Goal".
import { useQuery } from '@tanstack/react-query'
import Kpi from '../../../components/Kpi'
import ResultState from '../../../components/ResultState'
import SourceRunLine, { runStamp } from '../../../components/SourceRunLine'
import { useOutOfDateReasons } from '../../../components/ResultsOutOfDate'
import { getObjectiveDecomposition } from '../../../api/results'
import { simulationApi } from '../../../api/simulation'
import { networkApi } from '../../../api/network'
import { useDispatchRun } from '../../../hooks/useDispatchRun'
import { useProjectRun } from '../../../hooks/useProjectRun'
import { openSectionInGuided, showResultsTab, withReturnFrom } from '../../../layout/flowNavigation'
import { SECTION_META } from '../../../layout/flowSections'
import { useUIStore } from '../../../store/uiStore'
import { signedMoney } from '../../../utils/money'
import { nk } from '../../../utils/queryKeys'
import { RUN_NAME } from '../../../utils/runStatus'
import { figureBasis, figureName } from '../../../utils/figureWords'
import { guidedCostWords, netRevenueBasis } from '../../results/costBasis'
import { ageingOnce } from '../../results/investment/ageingWords'
import { endValueCarries, fmtHeadline, HEADLINES, headlines, costConversion, reportCurrency, studyStale } from '../../results/investment/financeModel'
import InvestmentCaseRunPanel from '../../results/investment/InvestmentCaseRunPanel'
import { useInvestmentCaseRun } from '../../results/investment/useInvestmentCaseRun'
import { useChapterTiles } from '../ChaptersSection'
import { equityNpvBeside, npvWithoutEndValue, npvFigure, preTaxBasis, REPORT_CURRENCY, type ChapterInputs } from '../chapters'
import { plainReason } from '../plainWords'

const READINESS = SECTION_META.find(m => m.id === 'readiness')?.label ?? 'Readiness and run'
export const NET_REVENUE_NOT_RUN = 'The optimisation writes the plant’s net revenue here.'
export const NET_REVENUE_RUNNING = 'The optimisation is running. The net revenue appears here when it finishes.'
export const IC_NOT_RUN = 'NPV and IRR come from the investment case.'
export const IC_WAITS = 'The optimisation is running. The investment case can run when it finishes.'
// The NPV figure's way into the Investment case tab (its sensitivities, cash flows), as the
// data-centre headline's NPV figure; Back returns here (business-case 20).
const OPEN_CASE = { label: 'Investment case ›', onClick: () => showResultsTab('investment', { section: 'case', from: 'Results' }) }
export const IC_NEEDS_SOLVE = 'NPV and IRR come from the investment case. It can run once the optimisation has run.'
// Expert's word map (review-ux: card labels reuse the owning panel's words).
const IRR_POST = HEADLINES.find(h => h.id === 'project_irr_post_tax')!.label


type IcReport = Parameters<typeof headlines>[0]

/** The IRR the investment case established: after tax, else before tax under its own name; the reason in
 *  plain words when neither is (GK B3 P4). */
/** A reason that is already the whole sentence (E5-21, ageing) stands as written. */
const notEstablished = (note: string) =>
  note.startsWith('Not established:') ? note : `Not established: ${plainReason(note)}.`

function irrOf(report: IcReport) {
  const all = headlines(report)
  const post = all.find(h => h.id === 'project_irr_post_tax')
  const pre = all.find(h => h.id === 'project_irr_pre_tax')
  const sound = [post, pre].find(h => h?.value != null && !h.aside)
  if (sound) return { label: sound.label, value: sound.value, note: null, marked: null }
  // An IRR that hangs on its early income is no headline: its note names it (IRR-NOTE-1).
  const marked = [post, pre].find(h => h?.value != null)
  if (marked) return { label: marked.label, value: null, note: null, marked: marked.aside! }
  return { label: IRR_POST, value: null, note: post?.note ?? pre?.note ?? null, marked: null }
}

export function PlantResult({ reliability }: { reliability: ChapterInputs['reliability'] }) {
  const project = useUIStore(s => s.currentProject)
  const run = useDispatchRun()
  const projectRun = useProjectRun()
  const solving = projectRun?.name === RUN_NAME.solve
  const simStatus = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus, enabled: !!project })
  const periods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods, enabled: !!project,
  })
  const solved = !!run?.solved && run.objective != null
  // What the figure holds (GK B3 P1): Summary's decomposition, the same cache entry.
  const dec = useQuery({
    queryKey: nk(project, 'results', 'objective_decomposition'), queryFn: getObjectiveDecomposition,
    enabled: !!project && solved,
  })
  const words = guidedCostWords(simStatus.data, (periods.data?.periods?.length ?? 0) > 1, { net: true })
  // A run that did not record its basis claims none (GK B3 on #2140): no "revenue minus cost" either.
  const basisUnknown = simStatus.data?.objective_basis === 'unknown'
  const basis = [basisUnknown ? null : netRevenueBasis(dec.data), words.basis].filter(Boolean).join('; ') || undefined
  // The Investment tile's states (the shared record rule, #2129) and its run in place.
  const { tiles, icReport, icStudy } = useChapterTiles(reliability)
  const tile = tiles.find(t => t.id === 'investment')
  const icRun = useInvestmentCaseRun()
  const outOfDate = solved && !run!.current
  const why = useOutOfDateReasons()
  // The case values the solved dispatch: out of date with it, or on its own. Read from the report's own
  // verdict, as Expert does: after a failed re-run the tile says why it failed, not that the case is stale.
  const icOutOfDate = (outOfDate || studyStale(icStudy).stale) && !!icReport
  // A case that records no currency reads "report currency", as the report chapters do, never a silent €.
  const icCurrency = (icReport && reportCurrency(icReport)) ?? REPORT_CURRENCY
  const npv = icReport ? npvFigure(icReport) : null
  // FIN-10 (owner): the equity NPV beside the project NPV when the cost of equity differs from the WACC.
  // END-VALUE-1: also beside an NPV that only its missing end value keeps from being established.
  const bareNpv = icReport ? npvWithoutEndValue(icReport) : null
  const equityNpv = icReport && npv?.id === 'project_npv' && npv.value != null ? equityNpvBeside(icReport) : null
  // Why the NPV is not established, in the case's own words (UX 35 #4).
  const npvNote = icReport ? headlines(icReport).find(h => h.id === 'npv_at_wacc')?.note ?? null : null
  const irr = icReport ? irrOf(icReport) : null
  const conversionWarning = costConversion(icReport)?.warning
  // The report's own time, not the last run's: a failed or stopped run stored no case.
  const finished = icReport?.created_at
  // The same stamp as the optimisation's source line (UX 35): ISO date and time.
  const icAt = finished ? runStamp(finished) : null

  const figureKpis = () => {
    // The optimisation is running: IC_WAITS below states it; no "Not run yet" on the case's figures (UX 35 #2).
    if (solving) return null
    if (tile?.state === 'running' || icRun.running) {
      return <p className="col-span-2 text-[11.5px] text-muted" data-testid="hub-plant-ic-running">The investment case is running…</p>
    }
    if (icOutOfDate) {
      return (<>
        <Kpi testId="hub-plant-npv" label={figureName(npv?.id ?? 'project_npv')} value="" state="stale" reason={why.reason} />
        <Kpi testId="hub-plant-irr" label={irr?.label ?? IRR_POST} value="" state="stale" reason={why.reason} />
      </>)
    }
    if (!icReport || !npv || !irr) {
      return (<>
        <Kpi testId="hub-plant-npv" label={figureName('project_npv')} value="" state={tile?.state === 'unavailable' ? 'unavailable' : 'not_run'} />
        <Kpi testId="hub-plant-irr" label={IRR_POST} value="" state={tile?.state === 'unavailable' ? 'unavailable' : 'not_run'} />
      </>)
    }
    // A blocker's reason stands in the run panel below, once (as the study headline does).
    // E5-21: the ageing sentence once on the card.
    const [npvReason, irrReason] = ageingOnce([
      npv.value != null || icRun.blocker ? undefined
        : npvNote ? notEstablished(npvNote) : 'Not established: the investment case says why in Expert.',
      irr.value != null || irr.marked || icRun.blocker ? undefined
        : irr.note ? notEstablished(irr.note) : 'Not established.',
    ])
    return (<>
      <Kpi testId="hub-plant-npv" label={figureName(npv.id)}
        value={npv.value != null ? signedMoney(npv.value, icCurrency) : '—'} state={npv.value != null ? 'ready' : 'unavailable'}
        basis={npv.id === 'project_npv' ? figureBasis('project_npv') : preTaxBasis(icReport)}
        caveat={endValueCarries(npv.value, bareNpv?.value)}
        reason={npvReason}
        link={OPEN_CASE} />
      {bareNpv && (
        <Kpi testId="hub-plant-npv-no-end-value" label={figureName(bareNpv.id)}
          value={signedMoney(bareNpv.value, icCurrency)} state="ready" basis={figureBasis(bareNpv.id)} link={OPEN_CASE} />
      )}
      <Kpi testId="hub-plant-irr" label={irr.label}
        value={irr.value != null ? fmtHeadline('pct', irr.value) : '—'} state={irr.value != null || irr.marked ? 'ready' : 'unavailable'}
        caveat={irr.marked && `Not shown as a main figure. ${irr.marked}`}
        reason={irrReason} />
      {equityNpv != null && (
        <Kpi testId="hub-plant-equity-npv" label={figureName('equity_npv')}
          value={signedMoney(equityNpv, icCurrency)} state="ready" basis={figureBasis('equity_npv')} link={OPEN_CASE} />
      )}
    </>)
  }

  return (
    <div className="flex flex-col gap-2" data-testid="hub-plant-result">
      {solving ? (
        <ResultState state="running" reason={NET_REVENUE_RUNNING} />
      ) : solved ? (
        // Out of date: still the last run's own figure, shown stale (provenance-graph 14).
        <div className="flex flex-col gap-1.5">
          <Kpi testId="hub-plant-net-revenue" headline label={words.label}
            value={signedMoney(-run!.objective!, 'EUR')} state={outOfDate ? 'stale' : 'ready'} basis={basis}
            reason={outOfDate ? why.figures : undefined} />
          <SourceRunLine testId="hub-plant-source" mode="guided" source="dispatch" at={run!.at} />
        </div>
      ) : (
        <ResultState state="not_run" reason={NET_REVENUE_NOT_RUN}
          action={{ label: `Go to ${READINESS} ›`,
            onClick: () => withReturnFrom(() => {
              useUIStore.getState().requestRunBlockScroll()
              openSectionInGuided('readiness')
            }) }} />
      )}
      <div className="grid grid-cols-2 gap-2">{figureKpis()}</div>
      {/* Where the figures are shown: a cost counted in the wrong currency changes each of them (MONEY-YEAR-2). */}
      {conversionWarning && !solving && !icOutOfDate && tile?.state !== 'running' && !icRun.running && (
        <p className="text-[11.5px] text-warn" data-testid="hub-plant-npv-warning">{conversionWarning}</p>
      )}
      {icAt && icReport && !icOutOfDate && (
        <p className="text-[11px] text-muted" data-testid="hub-plant-ic-source">From the investment case, {icAt}</p>
      )}
      {solving ? (
        <p className="text-[11px] text-muted" data-testid="hub-plant-ic-waits">{IC_WAITS}</p>
      ) : (
        <InvestmentCaseRunPanel run={icRun} mode="guided" report={icReport} inline
          notRunText={solved ? IC_NOT_RUN : IC_NEEDS_SOLVE} disabled={!solved} />
      )}
    </div>
  )
}
