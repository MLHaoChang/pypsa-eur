// Template-e2e 27 (TE2E-27-RUN-1): a generation-only plant with no load has no
// reliability study. Its Guided result is the optimisation's net revenue, with
// the NPV and IRR of its investment case beside it; never "Go to Goal".
import { useQuery } from '@tanstack/react-query'
import Kpi from '../../../components/Kpi'
import ResultState from '../../../components/ResultState'
import SourceRunLine from '../../../components/SourceRunLine'
import { simulationApi } from '../../../api/simulation'
import { networkApi } from '../../../api/network'
import { useDispatchRun } from '../../../hooks/useDispatchRun'
import { openSectionInGuided } from '../../../layout/flowNavigation'
import { SECTION_META } from '../../../layout/flowSections'
import { useUIStore } from '../../../store/uiStore'
import { money } from '../../../utils/money'
import { nk } from '../../../utils/queryKeys'
import { guidedCostWords } from '../../results/costBasis'
import { fmtHeadline, headlines } from '../../results/investment/financeModel'
import InvestmentCaseRunPanel from '../../results/investment/InvestmentCaseRunPanel'
import { useInvestmentCaseRun } from '../../results/investment/useInvestmentCaseRun'
import { useChapterTiles } from '../ChaptersSection'
import type { ChapterInputs } from '../chapters'

const READINESS = SECTION_META.find(m => m.id === 'readiness')?.label ?? 'Readiness and run'
export const NET_REVENUE_NOT_RUN = 'The optimisation writes the plant’s net revenue here.'
export const NET_REVENUE_BASIS = 'revenue minus cost in the optimisation, not the business case'

/** The signed figure as the KPI tiles write it: the minus before the €. */
const signed = (v: number) => `${v < 0 ? '−' : ''}${money(Math.abs(v), 'EUR')}`

/** The IRR the investment case established: after tax, else before tax under its own name. */
function irrOf(report: Parameters<typeof headlines>[0] | null | undefined) {
  if (!report) return null
  const all = headlines(report)
  const post = all.find(h => h.id === 'project_irr_post_tax')
  const pre = all.find(h => h.id === 'project_irr_pre_tax')
  return post?.value != null ? post : pre?.value != null ? pre : post ?? null
}

export function PlantResult({ reliability }: { reliability: ChapterInputs['reliability'] }) {
  const project = useUIStore(s => s.currentProject)
  const run = useDispatchRun()
  const simStatus = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus, enabled: !!project })
  const periods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods, enabled: !!project,
  })
  const words = guidedCostWords(simStatus.data, (periods.data?.periods?.length ?? 0) > 1, { net: true })
  // The Investment tile's own figure and states (shared queries), and its run in place.
  const { tiles, icReport } = useChapterTiles(reliability)
  const npv = tiles.find(t => t.id === 'investment')
  const icRun = useInvestmentCaseRun()
  const irr = irrOf(icReport)
  const solved = run?.solved && run.objective != null

  return (
    <div className="flex flex-col gap-2" data-testid="hub-plant-result">
      {solved ? (
        <div className="flex flex-col gap-1.5">
          <Kpi testId="hub-plant-net-revenue" headline label={words.label}
            value={signed(-run.objective!)} state={run.current ? 'ready' : 'stale'}
            basis={[NET_REVENUE_BASIS, words.basis].filter(Boolean).join('; ')} />
          <SourceRunLine testId="hub-plant-source" mode="guided" source="dispatch" at={run.at} outOfDate={!run.current} />
        </div>
      ) : (
        <ResultState state="not_run" reason={NET_REVENUE_NOT_RUN}
          action={{ label: `Go to ${READINESS}`, onClick: () => openSectionInGuided('readiness') }} />
      )}
      <div className="grid grid-cols-2 gap-2">
        {npv && (
          <Kpi testId="hub-plant-npv" label={npv.label} value={npv.value} basis={npv.basis} state={npv.state}
            reason={npv.state === 'not_run' ? undefined : npv.reason} />
        )}
        {npv?.state === 'ready' || npv?.state === 'stale' ? (
          <Kpi testId="hub-plant-irr" label={irr?.label ?? 'Unlevered project IRR, post-tax'}
            value={irr?.value != null ? fmtHeadline('pct', irr.value) : ''}
            state={irr?.value != null ? npv.state : 'unavailable'}
            reason={irr?.value != null ? undefined : `Not established${irr?.note ? `: ${irr.note}` : ''}.`} />
        ) : (
          <Kpi testId="hub-plant-irr" label="Unlevered project IRR, post-tax" value=""
            state={npv?.state ?? 'not_run'} />
        )}
      </div>
      <InvestmentCaseRunPanel run={icRun} mode="guided" report={icReport} stateShown />
    </div>
  )
}
