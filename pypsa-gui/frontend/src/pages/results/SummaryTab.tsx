// M3 (plan 2026-10-14-m3-results-summary.md): the answer-first Results page.
// One status line and four cards (cost, emissions, adequacy, key capacities),
// each read from an endpoint the detailed tabs already use, with the same
// query keys so the cache is shared, and a link into its tab. Absent is never
// shown as zero: a quantity the solve did not model says so, and a standard
// that was not set is not shown as met.
import ResultsOutOfDate, { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { SETTINGS_NOT_KEPT_TEXT, useSettingsNotKept } from '../../hooks/useSettingsNotKept'
import ResultState from '../../components/ResultState'
import { showGridReadiness } from '../../layout/flowNavigation'
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight } from 'lucide-react'
import { resultsApi, simulationApi } from '../../api/simulation'
import { displayedResultsApi } from '../../api/displayedResults'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { useResultsFilter } from './filterContext'
import { COST_UNAVAILABLE, FIGURE_NOT_COMPUTED, fmtCurrency, fmtEnergy } from './shared'
import { inPeriod, judgedLole } from '../../utils/stageGoal'
import { joinFigure, kpiFigure, splitValueUnit } from '../../utils/format'
import {
  capacityRows, costView, hasGridSupply, emissionsView, reserveMarginVerdict,
  type EmissionsPayload, type LostLoadPayload, type ReserveMarginSummary,
} from './summary'
import type { AdequacyReportPayload } from './adequacy'
import { CARD_GROUPS, type CardGroupId } from './groups'
import { freshnessOf } from './GroupHeader'
import ProductionTiles, { processCarrierLabels } from './ProductionTiles'
import OperationalGap from './OperationalGap'
import ScucResult from './ScucResult'
import ContingencyResult from './ContingencyResult'
import FirmPowerResult from './FirmPowerResult'
import { solveWords } from './solveWords'
import HeadlineStrip, { useHeadlineKpis } from './HeadlineStrip'
import { CO2_REMOVAL_CREDIT, COST_WORDS, UNSERVED_PENALTY, co2UnreadWords, totalCostWords } from './headlineWords'
import {
  currencyInScaleOf, gridSupplyWords, objectiveBasis, objectiveConstant, objectiveGapReasons, objectiveName,
  totalCostBasis,
} from './costBasis'
import { getObjectiveDecomposition } from '../../api/results'
import { networkApi } from '../../api/network'
import { costTileLabel } from '../hubDesign/plainWords'
import { NOT_RECORDED, NotRecordedDash, NotRecordedNote } from './NotRecorded'
import { StatePill } from '../../components/ResultState'
import { ScopeGate } from '../../components/flowScope/ScopeGate'
import { CONNECTION_WORDS } from '../../components/gridReadiness/gridConnectionWords'
import { useGridReadiness } from '../../components/gridReadiness/GridReadinessScorecard'
import { useFlowScope } from '../../components/flowScope/useFlowScope'
import { useNoLoadPlant } from '../../hooks/useVerdictStudyEntry'
import { inScope, type ScopeCardId } from '../../api/flow'
import type { SimulationStatus } from '../../api/types'
import SourceRunLine from '../../components/SourceRunLine'
import SiteLocationReason from '../../components/SiteLocationReason'
import { useSiteLocationGate } from '../../hooks/useSiteLocationGate'
import { useDispatchRun } from '../../hooks/useDispatchRun'
import { useProjectFlow } from '../../hooks/useProjectFlow'
import { useProjectRun } from '../../hooks/useProjectRun'
import { RUN_NAME } from '../../utils/runStatus'
import { openReliabilityGoal } from '../../layout/flowNavigation'
import { FROM_EARLIER_SOLVE, studyFromEarlierSolve, studyHasResults } from '../hubDesign/flow'
import { verdictWord } from '../hubDesign/verdictWords'
import { figureName } from '../../utils/figureWords'
import { headline as studyHeadline } from '../hubDesign/headline'
import { CORRECTED_REASON, forStudy, studyCorrected, studyOutOfDate } from '../../utils/correctedStudy'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

/** The Results tabs a card links to. */
export type SummaryLink = 'capex' | 'emissions' | 'lostload' | 'adequacy' | 'economics' | 'loadflow' | 'investment'

const MAX_CAPACITY_ROWS = 6

function fmtTonnes(t: number): string {
  const a = Math.abs(t)
  if (a >= 1e6) return `${(t / 1e6).toFixed(2)} Mt CO₂`
  if (a >= 1e3) return `${(t / 1e3).toFixed(2)} kt CO₂`
  return `${t.toFixed(a >= 1 ? 1 : 3)} t CO₂`
}

function fmtCapacity(v: number, unit: 'MW' | 'MWh'): string {
  if (Math.abs(v) >= 1e3) return `${(v / 1e3).toFixed(2)} ${unit === 'MW' ? 'GW' : 'GWh'}`
  return `${v.toFixed(v >= 10 ? 0 : 1)} ${unit}`
}

function Card({ title, testId, link, linkLabel, onOpen, hint, children }: {
  title: string; testId: string; link: SummaryLink; linkLabel: string
  onOpen: (t: SummaryLink) => void; hint?: string; children: ReactNode
}) {
  return (
    <section data-testid={testId} title={hint}
      className="rounded-[10px] border border-border bg-bg-2 px-4 py-3 flex flex-col gap-2 min-w-0">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-h3 font-semibold text-muted">{title}</h3>
        <button type="button" onClick={() => onOpen(link)}
          className="text-[10.5px] text-link underline underline-offset-2 hover:text-accent inline-flex items-center gap-1">
          {linkLabel} <ArrowRight size={10} />
        </button>
      </div>
      {children}
    </section>
  )
}

// The card's headline follows the KPI tile standard (UX overhaul S3b,
// components/Kpi.tsx): the figure rounded by kpiFigure (owner sign-off R1),
// its unit smaller on the same unbreakable line. The detail lines below keep
// full precision, as tables do.
function Headline({ value, sub, valueLabel }: { value: string; sub?: ReactNode; valueLabel?: string }) {
  const raw = splitValueUnit(value)
  const parts = kpiFigure(raw.value, raw.unit)
  return (
    <div>
      <div data-kpi-value={joinFigure(parts)}
        role={valueLabel ? 'img' : undefined} title={valueLabel} aria-label={valueLabel}
        className={`flex items-baseline ${parts.unit?.startsWith('/') ? '' : 'gap-1'} whitespace-nowrap`}>
        <span className="text-[22px] font-semibold leading-none text-text tabular-nums">{parts.value}</span>
        {parts.unit && <span className="text-[13px] text-muted">{parts.unit}</span>}
      </div>
      {sub && <div className="mt-1 text-[11px] text-muted">{sub}</div>}
    </div>
  )
}

function Line({ label, value, tone }: { label: string; value: ReactNode; tone?: 'ok' | 'warn' }) {
  const color = tone === 'ok' ? 'text-success' : tone === 'warn' ? 'text-warn' : 'text-text'
  return (
    <div className="flex items-baseline justify-between gap-2 text-[11px]">
      <span className="text-muted">{label}</span>
      <span className={`font-mono tabular-nums whitespace-nowrap ${color}`}>{value}</span>
    </div>
  )
}

function Absent({ children }: { children: ReactNode }) {
  return <p className="text-[11px] text-muted italic">{children}</p>
}

type SummaryPart = 'statistics' | 'cost_breakdown' | 'emissions' | 'lost_load' | 'reserve_margin' | 'adequacy'
/** GK B S1: a part whose source could not be read says so, never "none". */
const SUMMARY_GATES: SummaryPart[] = ['statistics', 'cost_breakdown', 'emissions']
const unreadableText = (what: string) => `${what} could not be read. Try again in a moment.`

export default function SummaryTab({ onOpenTab, onOpenGroup }: {
  onOpenTab: (t: SummaryLink) => void
  /** A card with no tab yet (Control, Hand-off) opens as a group. */
  onOpenGroup?: (g: CardGroupId) => void
}) {
  const project = useUIStore(s => s.currentProject)
  const setSlidePanel = useUIStore(s => s.setSlidePanel)
  const requestIoModal = useUIStore(s => s.requestIoModal)
  const { selectedPeriod } = useResultsFilter()
  const { scope: flowScope, isSuccess: scopeRead } = useFlowScope()
  const { data: status } = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus })
  // A5.2 S6a: the six result parts the cards show come from one bound view, read together from one
  // run; the root carries its binding, so a chat ACK proves these figures. Each part's state says
  // whether it was shown, not run (204) or could not be read (GK B S1): an unreadable part never
  // reads as "none". `configured: false` maps to none, as the old reserve-margin and adequacy reads did.
  const { data: displayed, isPending: costPending, isError: summaryUnreadable } = useQuery({
    queryKey: nk(project, 'results', 'displayed', 'summary'), queryFn: displayedResultsApi.summary,
  })
  const parts = displayed?.data
  const unreadable = (part: SummaryPart) => displayed?.binding[`${part}_state`] === 'unreadable'
  const configured = (v: unknown) => ((v as { configured?: boolean } | null | undefined)?.configured === false ? null : v)
  const cost = parts?.cost_breakdown ?? null
  const emissions = parts?.emissions ?? null
  const lostLoad = parts?.lost_load ?? null
  const lostLoadRead = displayed?.binding.lost_load_state === 'not_run' || displayed?.binding.lost_load_state === 'shown'
  const margin = configured(parts?.reserve_margin)
  const adequacy = configured(parts?.adequacy)
  const { data: processView } = useQuery({
    queryKey: nk(project, 'results', 'process_view'), queryFn: resultsApi.getProcessView, retry: false,
  })
  const { data: readiness } = useGridReadiness()
  // The grid supply's connection, which Key capacities names in place of the supply's placeholder size.
  const { flow, section: flowSection } = useProjectFlow()
  const gridNote = gridSupplyWords(flowSection('connection'))
  // Under the results root, so a solve's end refreshes it with the other results (issue 18, UX 34 item 2).
  const stats = parts?.statistics ?? null

  // A figure the headline strip shows is not repeated as a card headline below
  // (one figure, one place). A card narrowed to one period keeps its own.
  const { data: headline } = useHeadlineKpis()
  // The strip's unserved-energy card says it already: a view states it once.
  const notKeptInStrip = selectedPeriod == null
    && !!headline?.cards.some(k => k.id === 'unserved_energy' && k.reason === SETTINGS_NOT_KEPT_TEXT)
  const inStrip = (id: string) => selectedPeriod == null && !!headline?.cards.some(k => k.id === id && k.value != null)
  // The same holds for a figure the strip already says could not be computed
  // (ui-modern 06): the card would only repeat the strip's reason. A card
  // unavailable for any other reason (busy, out of date) keeps its figure here.
  const notComputedInStrip = (id: string) => selectedPeriod == null
    && !!headline?.cards.some(k => k.id === id && k.reason === FIGURE_NOT_COMPUTED)

  const c = costView(cost, selectedPeriod)
  const multiPeriod = (cost?.by_period?.length ?? 0) >= 2
  const periods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods,
    enabled: !!project && !!cost?.by_period?.length,
  })
  // One period's capital is its sum over its years: a yearly figure only when that is one year.
  const onePeriod = c?.period ?? (cost?.by_period?.length === 1 ? cost.by_period[0].period : null)
  const periodYears = Number(periods.data?.weightings.find(w => Number(w.period) === Number(onePeriod))?.years)
  const capitalLabel = !cost?.by_period?.length || periodYears === 1 ? COST_WORDS.capital
    : onePeriod == null ? 'Capital cost, all periods' : 'Capital cost, whole period'
  // Why the LP objective is not the total (template-e2e 18); only an LP objective has a gap to explain.
  // Read whenever there is a status: it also says which solve the figures came from (template-e2e 58).
  const { data: decompositionRead, isError: decompositionReadFailed, isPending: decompositionPending } = useQuery({
    queryKey: nk(project, 'results', 'objective_decomposition'), queryFn: getObjectiveDecomposition,
    enabled: status != null, retry: false,
  })
  const explainGap = status?.objective != null && status?.objective_basis !== 'system_cost'
  const decomposition = explainGap ? decompositionRead : undefined
  const decompositionFailed = explainGap && decompositionReadFailed
  // The figures below are the Guided study's own solve (template-e2e 58): the line names it, and the cost is
  // Guided's own figure in Guided's own words, the same number as its cost tile.
  const fromStudy = decompositionRead?.served_from === 'study'
  // Which solve answered is not known until that read settles: name none before then, never the wrong one.
  const sourceKnown = status != null && !decompositionPending
  // Every part of the line in the objective's own scale, so they visibly add up (UX 34 on #2140).
  const lineMoney = currencyInScaleOf(status?.objective)
  const gapReasons = objectiveGapReasons(decomposition, lineMoney)
  const lpConstant = objectiveConstant(decomposition)
  // A plant with no load: Guided shows this same figure, its net revenue (template-e2e 27).
  const noLoad = useNoLoadPlant()
  // The clauses after the figure, each a plain statement joined by "·" (UX 34): its basis, then why it is
  // not the total (the first reason says from which figure), or the constant Guided's figure leaves out.
  const objectiveWords: string[] = decompositionFailed
    ? [objectiveBasis(status), 'The cost breakdown could not be read. Try again in a moment.']
    : gapReasons.length > 0
      ? [`from the total system cost ${lineMoney(decomposition?.cost_breakdown_total)}, ${gapReasons[0].words}`,
        ...gapReasons.slice(1).map(r => r.words)]
      : [objectiveBasis(status),
        ...(lpConstant != null ? [`includes existing assets' fixed cost (${lineMoney(lpConstant)})${noLoad ? '' : ", which Guided's yearly cost leaves out"}`] : [])]
  // Shown beside the strip only when it says something the strip does not (K1: never the same figure twice).
  const objectiveExplains = decompositionFailed || gapReasons.length > 0 || lpConstant != null
    || status?.objective_basis === 'unknown'
  const e = emissionsView(emissions as EmissionsPayload | null | undefined, selectedPeriod)
  const carrierLabels = processCarrierLabels(processView)
  const run = useDispatchRun()
  const { study } = useHubStudy()
  const { review, reading: reviewReading, failed: reviewFailed } = useHubReview(studyHasResults(study))
  const report = useHubReport(study, false)
  const studyPeriods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods,
    enabled: !!project && fromStudy && report?.period_basis === 'npv_multi_period',
  })
  const studyCost = fromStudy ? decompositionRead?.cost_before_shortfall_eur ?? null : null
  const studyCostReason = fromStudy ? decompositionRead?.cost_before_shortfall_reason ?? null : null
  const studyKind = flow?.sections.find(sec => sec.section === 'results')?.freshness_by_kind?.study
  const requestDispatchSolve = useUIStore(st => st.requestDispatchSolve)
  const projectRun = useProjectRun()
  const runBusy = projectRun != null
  const noLocation = useSiteLocationGate()
  // While a run is queued or going, the missing solve's line says so instead of offering it (UX 34 on #2140).
  const solveBusy = projectRun == null ? undefined : projectRun.name === RUN_NAME.solve ? 'self' as const : 'other' as const
  const resultsOutOfDate = useResultsOutOfDate()
  const caps = capacityRows(stats as Record<string, unknown>[] | null | undefined, selectedPeriod)
  const ll = (lostLoad ?? null) as LostLoadPayload | null
  const settingsNotKept = useSettingsNotKept()
  const rm = reserveMarginVerdict(margin as ReserveMarginSummary | null | undefined)
  const target = (adequacy ?? null) as AdequacyReportPayload | null
  // DC-02 (owner): a dispatch solve clears the adequacy payload but not the study; its figure stays, labelled.
  const earlierSolve = studyFromEarlierSolve(review, study)
  const studyWorst = review?.status === 'ok' ? review.summary?.worst_stage : null
  const studyLole = review?.status === 'ok' ? judgedLole(studyWorst, review.summary?.mc_lole_h_per_year) : null
  const studyAssumed = review?.status === 'ok' ? review.summary?.assumed_ranges : null
  const studyFigure = studyLole == null ? null
    : studyAssumed ? `${figureName('expected_shortfall')}: ${studyAssumed.figure}, on assumed failure data`
    : `${figureName('expected_shortfall')} ${studyLole.toFixed(1)} h/yr${inPeriod(studyWorst)}`
  const studyOrigin = earlierSolve ? FROM_EARLIER_SOLVE : 'from the study'
    + (review?.stale === true || studyOutOfDate(study) ? ' (out of date)' : '')
  // A study that certified (or refused to) leads the reliability row: the solve's unserved energy never hides it.
  const studyVerdict = review?.status === 'ok' ? review.summary?.verdict : null
  const studyGoal = review?.status === 'ok' ? review.summary?.target_lole_h : null
  const solveReliability = target
    ? `${fmtEnergy(target.target.system.achieved_ens_mwh)} unserved of ${fmtEnergy(target.target.system.cap_mwh)} allowed`
    : rm ? `Reserve margin ${rm.text}` : null
  // The solve is named only once the read says which one answered: with no dispatch solve it is the study's.
  const solveName = decompositionRead?.served_from === 'study' ? "In the study's solve: "
    : decompositionRead?.served_from === 'live' ? 'In the dispatch solve: ' : ''
  const studyLeads = studyFigure != null
    && (studyVerdict === 'pass' || studyVerdict === 'fail' || studyVerdict === 'inconclusive')
  const reliabilityLine = studyLeads
    ? [`${verdictWord(studyVerdict)}: ${studyFigure.charAt(0).toLowerCase()}${studyFigure.slice(1)}`
        + `${studyGoal != null ? `, goal ${studyGoal} h/yr` : ''}, ${studyOrigin}`,
      solveReliability && `${solveName}${solveReliability}`].filter(Boolean).join(' · ')
    : solveReliability ?? (studyFigure == null ? null : `${studyFigure}, ${studyOrigin}`)

  // A part that could not be read keeps the cards, which say so: never "No results yet" (GK B S1).
  if (!c && !e && !caps.length && !SUMMARY_GATES.some(unreadable)) {
    // Still reading the figures: no verdict yet, so a study's solve is never briefly called missing.
    if (costPending) return <div className="p-6" data-testid="summary-loading" />
    // The whole view failed (a 500, or the run changed twice): say so, never "No results yet" (GK B S1).
    if (summaryUnreadable) {
      return <div className="p-6" data-testid="summary-unreadable"><Absent>{unreadableText('The summary')}</Absent></div>
    }
    // A Guided study with no solve (control-strategy 06 / #1618-01): Guided's verdict, from the study, and
    // that the dispatch solve has not run, with one link to run it, never a bare "No results yet".
    if (studyHasResults(study) && review?.status === 'ok') {
      return (
        <div className="p-4 flex flex-col gap-2" data-testid="summary-study-only">
          <p className="text-[13px] font-semibold text-text" data-testid="summary-study-verdict">{studyHeadline(review, report)}</p>
          <SourceRunLine testId="summary-source" source="study" at={study?.finished_at ?? null}
            outOfDate={(review.stale === true && !earlierSolve) || studyOutOfDate(study)}
            missing={{ run: 'dispatch', action: { label: 'Run the solve', onClick: () => requestDispatchSolve(), kind: 'run', disabled: runBusy || noLocation.missing }, busy: solveBusy }} />
          {studyCorrected(study) && (
            <p className="text-[11px] text-warn" data-testid="summary-study-corrected">{forStudy(study, CORRECTED_REASON)}</p>
          )}
          {noLocation.message && solveBusy == null && <SiteLocationReason message={noLocation.message} testId="summary-site-location" />}
        </div>
      )
    }
    // The stale solve stays named (UX 37 on te 58), so the user knows which one to re-run.
    if (resultsOutOfDate) {
      return (
        <div className="p-6 flex flex-col gap-2" data-testid="summary-empty">
          <ResultsOutOfDate />
          {run?.solved && <SourceRunLine testId="summary-source" source="dispatch" at={run.at} outOfDate />}
        </div>
      )
    }
    return (
      <div className="p-6 text-[12px] text-muted" data-testid="summary-empty">
        No results yet: run the model, and its cost, emissions, reliability and capacities are summarised here.
      </div>
    )
  }

  const scope = selectedPeriod != null ? `period ${selectedPeriod}` : 'horizon'
  // Any "—" below for a value this solve did not record (A1.6 / A1.7).
  const notRecorded = (ll != null && (ll.total_mwh == null || ll.total_cost_eur == null))
    || (e != null && e.caps.some(cap => cap.binding == null || (cap.binding && cap.shadow_price_eur_per_tCO2 == null)))
  // A penalty the solve did not record is there too, as "—" (A1.7).
  const unservedPenalty = (ll?.total_cost_eur ?? 0) > 0 || (ll?.total_cost_eur == null && (ll?.total_mwh ?? 0) > 0)
  const shedHours = ll?.shed_hours == null ? null
    : selectedPeriod != null ? ll.shed_hours.by_period[String(selectedPeriod)] ?? null : ll.shed_hours.total

  return (
    <div className="p-4 flex flex-col gap-3" data-testid="results-summary"
      data-result-tab="summary" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
      <HeadlineStrip />
      {!sourceKnown ? null : fromStudy ? (
        // The study's own solve when the project has no dispatch solve of its own (template-e2e 58).
        <SourceRunLine testId="summary-source" source="study_solve" at={study?.finished_at ?? null}
          outOfDate={study?.edited_since_study === true} />
      ) : run?.solved && (
        // Which run the figures come from (control-strategy improvement 2); the study offered by name when the
        // project has one that has not run.
        <SourceRunLine testId="summary-source" source="dispatch" at={run.at} outOfDate={!run.current}
          missing={studyKind === 'not_run'
            ? { run: 'study', action: { label: 'Reliability goal', onClick: openReliabilityGoal } } : undefined} />
      )}
      {status && (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] text-muted" data-testid="summary-status">
          <span>{status.last_run_note ? 'Last run' : 'Solve'}: <span className="text-text font-medium">{status.condition ? solveWords(status.condition) : status.status ?? 'not run yet'}</span></span>
          {status.solve_time != null && <span>{Number(status.solve_time).toFixed(1)} s</span>}
          {/* Template-e2e 18: the run's figure (the solve toast's and the status bar's) with its basis, and
              why it is not the total system cost above, so the two never read as a contradiction. Where it is
              the strip's figure under another name (no gap to explain), it is not repeated (K1). */}
          {studyCost == null && studyCostReason && !decompositionRead?.cost_before_shortfall_out_of_date && (
            <span data-testid="summary-study-cost-reason">Study cost not established: {studyCostReason}.</span>
          )}
          {studyCost != null && (
            // Guided's cost tile, word for word and the same number (UX 37 on te 58).
            <span data-testid="summary-study-cost">
              {costTileLabel(report?.period_basis, studyPeriods.data?.periods, report?.valued_to_year)}{' '}
              <span className="font-mono text-text">{fmtCurrency(studyCost)}</span>
            </span>
          )}
          {fromStudy && decompositionRead?.cost_before_shortfall_out_of_date && (
            <span data-testid="summary-study-cost-old">
              Cost before shortfall: not shown. This solve is from an older version of the app. Run the study again.
            </span>
          )}
          {!fromStudy && status.objective != null && (!inStrip('system_cost') || objectiveExplains) && (
            <span data-testid="summary-objective"
              title="The solve's own figure, as in the solve message and the status bar. The total system cost is every asset's annualised fixed cost plus operating cost, summed over the periods' years and not discounted; shed load is in neither.">
              {objectiveName(status)} <span className="font-mono text-text">{lineMoney(status.objective)}</span>
              {objectiveWords.map(w => ` · ${w}`).join('')}
            </span>
          )}
          <span>Showing the {scope}</span>
        </div>
      )}
      <CardRows
        status={status} onOpenTab={onOpenTab} onOpenGroup={onOpenGroup}
        isIn={card => !scopeRead || inScope(flowScope, card)}
        corrected={studyCorrected(study) && (studyLeads || (studyFigure != null && solveReliability == null))
          ? forStudy(study, CORRECTED_REASON) : null}
        headline={{
          // The strip above already carries the total cost and the unserved energy.
          capacity: !c ? null
            : [inStrip('system_cost') ? 'What was built, and the cost by asset'
              : [totalCostWords(c.total).value, totalCostBasis(multiPeriod && c.period == null), totalCostWords(c.total).note].filter(Boolean).join(' '),
              ll?.total_mwh != null && ll.total_mwh > 0 && !inStrip('unserved_energy') ? `${fmtEnergy(ll.total_mwh)} unserved` : null,
            ].filter(Boolean).join(' · '),
          // A study whose verdict is not in hand is said so: the solve's line alone reads as a pass.
          reliability: studyHasResults(study) && (reviewReading || reviewFailed)
            ? [reviewFailed ? 'The study\'s verdict could not be read' : 'Reading the study\'s verdict…',
              solveReliability && `${solveName}${solveReliability}`].filter(Boolean).join(' · ')
            : reliabilityLine,
          // The scorecard's own count (its one home is Readiness › Grid readiness).
          grid: readiness && readiness.rows.length > 0 ? readiness.count.text.headline
            : null,
        }}
        openScorecard={showGridReadiness}
        openReports={() => setSlidePanel('reports')}
      />
      <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(240px,1fr))]">
        <Card title="Cost" testId="summary-cost" link="capex" linkLabel="Capacity expansion" onOpen={onOpenTab}
          hint="From /results/cost_breakdown (n.statistics(): annualised capital cost with fixed O&M, plus operating cost with the cost of a CO₂ price). The penalty for unserved energy is not included: see Lost load.">
          {c ? (
            <>
              {!inStrip('system_cost') && <Headline value={totalCostWords(c.total).value}
                sub={[`total system cost ${totalCostBasis(multiPeriod && c.period == null)}`, totalCostWords(c.total).note].filter(Boolean).join(' ')} />}
              {/* With investment periods this is a sum over their years, never a yearly figure. */}
              <Line label={capitalLabel} value={fmtCurrency(c.capital)} />
              {/* Horizon only (new build is not split per period). A null on
                  the horizon is a failed expansion compute: it reads as
                  unavailable, never a missing line (ui-modern 06). */}
              {c.period == null && !inStrip('new_build_capital') && !notComputedInStrip('new_build_capital') && (
                <span title="Annualised capital of capacity this solve built: max(0, optimal − installed) × capital cost, as on the Capacity expansion tab.">
                  <Line label="of which new build" value={c.newBuild == null ? COST_UNAVAILABLE : fmtCurrency(c.newBuild)} />
                  {c.newBuild == null && (
                    <p className="text-[11px] text-muted text-right">{FIGURE_NOT_COMPUTED}</p>
                  )}
                </span>
              )}
              <Line label="Operating cost" value={fmtCurrency(c.operating)} />
              {c.co2 === null ? <Absent>{co2UnreadWords(c.co2Removal)}</Absent>
                : c.co2 !== 0 && <Line label="of which CO₂ price" value={fmtCurrency(c.co2)} />}
              {c.co2Removal !== null && c.co2Removal < 0 && <Line label={`of which ${CO2_REMOVAL_CREDIT}`} value={fmtCurrency(c.co2Removal)} />}
              {c.period == null ? unservedPenalty && (
                <Line label={`${UNSERVED_PENALTY}, not in the total`}
                  value={ll!.total_cost_eur == null ? <NotRecordedDash /> : fmtCurrency(ll!.total_cost_eur)} />
              ) : unservedPenalty && (
                <button type="button" onClick={() => onOpenTab('lostload')}
                  className="self-start text-[10.5px] text-link underline underline-offset-2 hover:text-accent">{UNSERVED_PENALTY}, not in the total: see Lost load</button>
              )}
            </>
          ) : <Absent>{unreadable('cost_breakdown') ? unreadableText('The cost breakdown')
            : resultsOutOfDate ? OUT_OF_DATE_TEXT : 'No cost breakdown for this solve.'}</Absent>}
        </Card>

        <Card title="Emissions" testId="summary-emissions" link="emissions" linkLabel="Emissions" onOpen={onOpenTab}
          hint="From /results/emissions: dispatch × carrier CO₂ intensity ÷ efficiency. Caps are the primary-energy global constraints on co2_emissions; the price is their shadow price.">
          {e ? (
            <>
              <Headline value={`${e.total_tCO2} tCO₂`} sub={totalCostBasis(multiPeriod)} />
              {emissions?.efficiency_note && (
                <p role="note" className="text-[11px] text-warn">{emissions.efficiency_note}</p>
              )}
              {e.caps.length ? e.caps.map(cap => (
                <Line key={cap.name} label={`Cap ${cap.name}${cap.cap_tCO2 != null ? ` (${fmtTonnes(cap.cap_tCO2)})` : ''}`}
                  tone={cap.binding == null ? undefined : cap.binding ? 'warn' : 'ok'}
                  value={cap.binding == null ? <NotRecordedDash />
                    : !cap.binding ? 'not binding'
                    : cap.shadow_price_eur_per_tCO2 != null ? `binding · ${fmtCurrency(cap.shadow_price_eur_per_tCO2)}/t`
                    : <>binding · <NotRecordedDash />/t</>} />
              )) : <Absent>No CO₂ cap set.</Absent>}
            </>
          ) : <Absent>{unreadable('emissions') ? unreadableText('The emissions') : 'No emissions for this solve.'}</Absent>}
        </Card>

        <Card title="Adequacy" testId="summary-adequacy" link="lostload" linkLabel="Lost load" onOpen={onOpenTab}
          hint="Unserved energy is the VoLL slack dispatch the solve captured (/results/lost_load). LOLE and EUE come from an adequacy study: open the Adequacy tab.">
          {ll ? (
            <>
              {!inStrip('unserved_energy') && (
                <Headline value={fmtEnergy(ll.total_mwh)} sub={`unserved energy${selectedPeriod != null ? ' (horizon)' : ''}`}
                  valueLabel={ll.total_mwh == null ? NOT_RECORDED : undefined} />
              )}
              <Line label="Cost at VoLL (not in the total)"
                value={ll.total_cost_eur != null ? fmtCurrency(ll.total_cost_eur) : <NotRecordedDash />} />
              {shedHours != null && <Line label="Hours with shed load" value={shedHours.toFixed(1)} tone={shedHours > 0 ? 'warn' : 'ok'} />}
            </>
          ) : unreadable('lost_load') ? (
            <Absent>{unreadableText('The unserved energy')}</Absent>
          ) : settingsNotKept ? (
            !notKeptInStrip && <ResultState state="unavailable" reason={SETTINGS_NOT_KEPT_TEXT} />
          ) : lostLoadRead ? (
            <Absent>Unserved energy not modelled: no value of lost load was set, so the solve could not shed load.</Absent>
          ) : null}
          {rm ? <Line label="Reserve margin" value={rm.text} tone={rm.met ? 'ok' : 'warn'} />
            : unreadable('reserve_margin') && <Absent>{unreadableText('The reserve margin')}</Absent>}
          {!target && unreadable('adequacy') && <Absent>{unreadableText('The reliability target')}</Absent>}
          {target && (
            <Line label="Reliability target"
              value={`${fmtEnergy(target.target.system.achieved_ens_mwh)} of ${fmtEnergy(target.target.system.cap_mwh)}`}
              tone={target.target.binding === 'voll' ? 'ok' : 'warn'} />
          )}
          <button type="button" onClick={() => onOpenTab('adequacy')}
            className="self-start text-[10.5px] text-link underline underline-offset-2 hover:text-accent">LOLE and EUE: Adequacy</button>
        </Card>

        <Card title="Key capacities" testId="summary-capacity" link="capex" linkLabel="Capacity expansion" onOpen={onOpenTab}
          hint="From /results/statistics (PyPSA n.statistics()): optimal capacity, and new build as max(0, optimal − installed). A multi-period horizon shows the last period's fleet unless a period is selected.">
          {caps.length ? (
            <table className="w-full text-[11px]">
              <thead>
                <tr className="text-[9.5px] text-muted text-left">
                  <th className="font-normal">Carrier</th>
                  <th className="font-normal text-right">Capacity</th>
                  <th className="font-normal text-right">New build</th>
                </tr>
              </thead>
              <tbody>
                {caps.slice(0, MAX_CAPACITY_ROWS).map(r => (
                  <tr key={`${r.component}-${r.carrier}`} data-testid={`summary-cap-${r.component}-${r.carrier}`}>
                    <td className="truncate" title={r.component}>{carrierLabels.get(r.carrier) ?? (r.carrier || r.component)}</td>
                    <td className="text-right font-mono tabular-nums">{fmtCapacity(r.capacity, r.unit)}</td>
                    <td className="text-right font-mono tabular-nums">{r.newBuild > 0 ? fmtCapacity(r.newBuild, r.unit) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Absent>{unreadable('statistics') ? unreadableText('The capacities')
            : resultsOutOfDate ? OUT_OF_DATE_TEXT : 'No capacities for this solve.'}</Absent>}
          {caps.length > MAX_CAPACITY_ROWS && (
            <p className="text-[10px] text-muted">and {caps.length - MAX_CAPACITY_ROWS} more</p>
          )}
          {gridNote != null && hasGridSupply(stats as Record<string, unknown>[] | null | undefined) && (
            <p className="text-[10px] text-muted" data-testid="summary-cap-grid-note">
              {gridNote}
            </p>
          )}
        </Card>
      </div>
      <OperationalGap />
      <ScucResult />
      <ContingencyResult />
      <FirmPowerResult />
      <NotRecordedNote show={notRecorded} />
      <ProductionTiles view={processView} />
      {/* The visible next step (UX-flow rule 3): what follows the answer. */}
      <div data-testid="summary-handoff" className="flex flex-wrap items-center gap-3 text-[11px]">
        <span className="text-muted">Next: hand off</span>
        <button type="button" data-testid="summary-open-reports" onClick={() => setSlidePanel('reports')}
          className="inline-flex items-center gap-1 text-link underline underline-offset-2 hover:text-accent">
          Reports <ArrowRight size={11} />
        </button>
        <button type="button" data-testid="summary-open-export" onClick={() => requestIoModal('export')}
          className="inline-flex items-center gap-1 text-link underline underline-offset-2 hover:text-accent">
          Export <ArrowRight size={11} />
        </button>
      </div>
    </div>
  )
}

// One row per card in scope (card-workspaces.md §4.1): its name, a headline
// when the solve gave one, its state, and "Open ›". Cards outside the scope
// sit under "Not in scope" with "Add" (W4a). The headlines the solve cannot
// give yet (grid, control, commercial) say where to look instead.
const ROW_OPEN: Partial<Record<CardGroupId, SummaryLink>> = {
  capacity: 'capex', grid: 'loadflow', reliability: 'adequacy', commercial: 'investment',
}
const ROW_HINT: Partial<Record<CardGroupId, string>> = {
  grid: 'Line loading and voltages are on the Load Flow tab.',
  reliability: 'No reliability result yet: set a reliability goal, then run the adequacy study on the Adequacy tab.',
  control: 'No control results yet: run the island study on the Island & ride-through tab.',
  commercial: 'NPV and IRR are on the Investment case tab.',
  handoff: 'Reports and exports.',
}

function CardRows({ status, onOpenTab, onOpenGroup, isIn, headline, corrected, openReports, openScorecard }: {
  status: SimulationStatus | undefined
  onOpenTab: (t: SummaryLink) => void
  onOpenGroup?: (g: CardGroupId) => void
  isIn: (card: ScopeCardId) => boolean
  headline: Partial<Record<CardGroupId, string | null>>
  /** The reliability row shows a figure of a study that an app update corrected since. */
  corrected: string | null
  openReports: () => void
  openScorecard: () => void
}) {
  const cards = CARD_GROUPS.filter(g => g.id !== 'summary')
  const inRows = cards.filter(g => isIn(g.id as ScopeCardId))
  const outRows = cards.filter(g => !isIn(g.id as ScopeCardId))
  const fresh = freshnessOf(status)
  return (
    <div data-testid="summary-card-rows" className="rounded-[10px] border border-border bg-bg-2 px-4 py-2">
      <ul className="divide-y divide-border">
        {inRows.map(g => {
          const link = ROW_OPEN[g.id]
          const open = () => (g.id === 'handoff' ? openReports()
            : link ? onOpenTab(link) : onOpenGroup?.(g.id))
          const hasResults = g.id === 'capacity' || g.id === 'grid' || g.id === 'reliability'
          return (
            <li key={g.id} data-testid={`summary-row-${g.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
              <span className="w-44 shrink-0 text-[12px] font-semibold text-text">{g.label}</span>
              <span className="min-w-0 flex-1 text-[11px] text-muted">
                {headline[g.id] ?? ROW_HINT[g.id] ?? ''}
                {g.id === 'grid' && headline.grid && (
                  <>{' '}<button type="button" data-testid="summary-grid-scorecard" onClick={openScorecard}
                    className="text-link underline underline-offset-2 hover:text-accent">{CONNECTION_WORDS.openScorecard}</button></>
                )}
                {g.id === 'reliability' && corrected && (
                  <span className="block text-warn" data-testid="summary-row-corrected">{corrected}</span>
                )}
              </span>
              {hasResults && fresh !== 'fresh' && <StatePill state={fresh} />}
              <button type="button" onClick={open} data-testid={`summary-row-open-${g.id}`}
                className="text-[10.5px] text-link underline underline-offset-2 hover:text-accent inline-flex items-center gap-1">
                Open ›
              </button>
            </li>
          )
        })}
      </ul>
      {outRows.length > 0 && (
        <div data-testid="summary-not-in-scope" className="mt-1 border-t border-border pt-1.5 text-[11px] text-muted">
          <span className="font-semibold">Not in scope</span>
          <ul>
            {outRows.map(g => (
              <li key={g.id} data-testid={`summary-out-${g.id}`} className="flex items-center gap-3 py-0.5">
                <span className="w-44 shrink-0">{g.label}</span>
                <ScopeGate card={g.id as ScopeCardId} testId={`summary-out-gate-${g.id}`}>{null}</ScopeGate>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
