// Step 4 — Results (guided-mode spec §5.3, §5.5): the verdict in one
// sentence, the cost, the three costliest risks and what the study could not
// establish — from GET /results/eh_review and the report the Expert panel
// shows. "Show the engineering detail" goes to that panel; "Download report (.docx)" is the Guided way
// to the document.
import { AssumedDataLines } from '../../results/AssumedDataLines'
import { assumedCases, stagesNote } from '../../results/assumedData'
import { Download, FileText } from 'lucide-react'
import Kpi from '../../../components/Kpi'
import ResultState from '../../../components/ResultState'
import { useUIStore } from '../../../store/uiStore'
import { averageLole, judgedLole } from '../../../utils/stageGoal'
import { idleElectrolysersNote } from '../../../utils/idleElectrolysers'
import { BatteryNote } from '../../results/BatteryNote'
import { figureName } from '../../../utils/figureWords'
import { certificationHeadline, certificationPayload, fmeaTopRows, lcohChip, LEVERS_SECTION, notEstablishedNotes } from '../../results/EhReferenceDesignPanel'
import { zeroReasonText } from '../../results/fmea'
import { studyFromEarlierSolve, studyHasResults } from '../flow'
import { headline, riskName } from '../headline'
import { useHubDesignStore } from '../hubDesignStore'
import { CardShell } from '../shared/CardShell'
import { Term, TERM_FALLBACK } from '../shared/Term'
import { useDispatchSolved, useHubLevers, useHubReport, useHubReview, useHubStudy, useHubTemplate } from '../useHubData'
import { cheaperDuration, leversFinding } from '../cheaperDuration'
import { openSectionInGuided, showResultsTab, withReturnFrom } from '../../../layout/flowNavigation'
import { SECTION_META } from '../../../layout/flowSections'
import { FROM_STUDY_HINT } from '../chapters'
import { SECTION_LABEL } from '../sectionLabels'
import { costTileLabel, plainReason } from '../plainWords'
import { SizedDesignTable } from '../../results/SizedDesignTable'
import { useQuery } from '@tanstack/react-query'
import { uncheckedKindsSentence, useUncheckedReason, useUncheckedRunKinds } from '../../../hooks/useStaleRunKinds'
import { networkApi } from '../../../api/network'
import { simulationApi } from '../../../api/simulation'
import { guidedCostWords } from '../../results/costBasis'
import { nk } from '../../../utils/queryKeys'
import StudyChainStepper from '../../../components/studyChain/StudyChainStepper'
import { BusinessCaseTile } from './BusinessCaseTile'
import { ChaptersSection } from '../ChaptersSection'
import DownloadReport from '../DownloadReport'
import FrequencyCutsNote from '../../../components/FrequencyCutsNote'
import SourceRunLine from '../../../components/SourceRunLine'
import { useDispatchRun } from '../../../hooks/useDispatchRun'
import { useProjectRun } from '../../../hooks/useProjectRun'
import { RUN_NAME } from '../../../utils/runStatus'
import { money, signedMoney, unitPrice } from '../../../utils/money'
import GridExtensionCard from '../../results/GridExtensionCard'
import { FrontTile } from './FrontTile'
import { genericCritical } from './SiteCard'
import { hasNoVerdict, NoVerdictNote } from '../noVerdict'
import { HEADLINED, ResultsHeadline } from './ResultsHeadline'
import { Co2LimitRefusal } from '../../results/Co2LimitRefusal'
import { WhyThisNumber } from './WhyThisNumber'
import { PlantResult } from './PlantResult'
import { useNoLoadPlant } from '../../../hooks/useVerdictStudyEntry'
import { CORRECTED_REASON, correctedBannerText, forStudy, studyCorrected, studyOutOfDate } from '../../../utils/correctedStudy'
import { WhatWeAssumed } from './AssumptionsBehindResult'


// It names the figures it covers: the investment case's NPV and LCOE above carry their own state (UX 23).
/** Section 10's intro on a plant with no load (template-e2e 27): no goal, no risks to read. */
export const NO_LOAD_RESULTS_INTRO =
  'Read what the optimisation found: the plant’s net revenue, and the NPV and IRR from its investment case.'
/** DC-02 (owner): a dispatch solve since the study, with no edit, leaves its figures standing. */
export const EARLIER_SOLVE_TEXT =
  'The verdict, expected shortfall, design cost and risks are from the study before the latest solve. Nothing was edited since, so they still describe this design.'
/** MG-02 (owner): the study's Run lives in section 9, Readiness and run; Goal has none. */
const READINESS = SECTION_META.find(m => m.id === 'readiness')?.label ?? 'Readiness and run'
export const RUN_STUDY_LABEL = `Go to ${READINESS}`
const goToRun = () => withReturnFrom(() => {
  useUIStore.getState().requestRunBlockScroll()
  openSectionInGuided('readiness')
})
/** As a button of its own (PlantResult's words); the source line adds its own › . */
const RUN_STUDY_ACTION = { label: `${RUN_STUDY_LABEL} ›`, onClick: goToRun }
const RUN_STUDY_LINK = { label: RUN_STUDY_LABEL, onClick: goToRun }
export const STALE_TEXT =
  'The verdict, expected shortfall, design cost and risks are from an earlier study; the network was solved since. Run again to refresh.'

/** P33b (D-2): an edit seam was crossed since the study started. Says
 *  "edited", never "changed" — that is all the counter carries. */
export const EDITED_TEXT =
  'The network has been edited since this study, so its verdict, expected shortfall, design cost and risks describe the design as it was. Run again to refresh.'

/** GK B F1 (rulings #1170, #1390 F2): the server says `edited_since_study` is null when it could not
 *  compare, such as a study saved before revisions were captured. Unknown never reads as current. */
export const FRESHNESS_UNKNOWN_TEXT =
  "Can't tell whether the network changed since this study, so its verdict, expected shortfall, design cost and risks may not describe the current design. Run again to check."

export function openFullReport(): void {
  const ui = useUIStore.getState()
  ui.setSlidePanel('results')
  ui.requestResultsTab('adequacy')
  // The Expert panel opens itself and scrolls its report into view.
  ui.requestEhReport()
}

/** "Export & reports" (owner RPT-10): the one Export chooser (SAVE-1),
 *  Results › Hand-off › Exports. Through showResultsTab in both modes, so the
 *  Back pill returns to Results & reports (UX 2 (1) b). */
export function openExports(): void {
  showResultsTab('exports')
}

/** Guided's hand-off (owner RPT-10): one row that opens the Export chooser. */
export function ExportRow() {
  return (
    <div data-testid="hub-results-export-row" className="flex flex-wrap items-center gap-2 text-[12px]">
      <span className="font-medium text-text">Export &amp; reports</span>
      <span className="text-muted">Save the model, tables and case files for other tools.</span>
      <button type="button" data-testid="hub-results-open-export" onClick={openExports}
        className="inline-flex items-center gap-1.5 rounded border border-border px-3 py-1.5 text-text hover:border-accent hover:text-accent">
        <Download size={13} /> Export…
      </button>
    </div>
  )
}

/** "Design options ›": Results › Adequacy, the Energy Hub panel opened and
 *  scrolled to its levers block (request-then-scroll). Guided stays in Guided,
 *  as "Show the engineering detail" does, with the Results panel's own "Back
 *  to Results"; Expert goes through showResultsTab, whose Back pill returns. */
export function openDesignOptions(): void {
  const ui = useUIStore.getState()
  if (ui.uiMode === 'guided') {
    ui.setSlidePanel('results')
    ui.requestResultsTab('adequacy', LEVERS_SECTION)
    return
  }
  showResultsTab('adequacy', { section: LEVERS_SECTION })
}

/** Years the Monte Carlo modelled, from the certification section (UX review N10). */
function horizonYearsOf(report: ReturnType<typeof useHubReport>): number | null {
  const h = report?.sections?.certification?.payload?.horizon_years
  return typeof h === 'number' ? h : null
}

/** The study's likely range for the shortfall in h/yr: `certification.lole_ci` covers the whole
 *  horizon, so it is converted as the headline figure is. */
export function loleCi(report: ReturnType<typeof useHubReport>): [number, number | null] | null {
  return report ? certificationHeadline(report)?.ci ?? null : null
}

/** One line per product the plan leaves short, or whose delivery is not known (UX 59 on #3060).
 *  `short` is false under 0.1 % of demand, which the review does not raise either. */
export function productShortLines(
  report: ReturnType<typeof useHubReport>, hasCost: boolean,
): { text: string; short: boolean }[] {
  const rows = report?.sections?.multi_energy?.payload?.unmet_products
  if (!Array.isArray(rows)) return []
  return rows.map((r: { product: string; name?: string; share: number | null }) => {
    const name = r.name ?? r.product
    if (r.share == null) return { short: true, text: `${name} delivery not known: the solve did not record it. Run the study again.` }
    const pct = 100 * r.share
    return { short: pct >= 0.1,
      text: `${name} delivery not met: ${pct >= 0.1 ? pct.toFixed(1) : 'under 0.1'} % of demand is missing${hasCost ? ', and this cost leaves it out' : ''}.` }
  })
}

/** The study's own reason for a missing cost (its cost section's note), as a sentence; null when there is a cost. */
export function noCostReason(report: ReturnType<typeof useHubReport>): string | null {
  const note = report?.sections?.cost?.note
  if (!report || report.cost_at_target_eur != null || report.completeness?.cost !== 'not_established' || !note) return null
  const why = plainReason(note).replace(/^(Study|Total system) cost not established: /, '').replace(/\.$/, '')
  return `Not established: ${why}.`
}

export function ResultsCard() {
  const { study, running } = useHubStudy()
  const { review } = useHubReview(studyHasResults(study))
  const report = useHubReport(study, running)
  const { template } = useHubTemplate()
  const criticalKeptOn = template ? genericCritical(template) : null
  const solved = useDispatchSolved()
  // The dispatch solve, for the source-run line (control-strategy 06, improvement 2).
  const run = useDispatchRun()
  const requestDispatchSolve = useUIStore(s => s.requestDispatchSolve)
  const projectRun = useProjectRun()
  const runBusy = projectRun != null
  // While a run is queued or going, the missing solve's line says so instead of offering it (UX 34 on #2140).
  const solveBusy = projectRun == null ? undefined : projectRun.name === RUN_NAME.solve ? 'self' as const : 'other' as const
  // A unit whose loss causes no shortfall is not a risk (UX S6, G3): it is
  // named once under the list, never ranked in it.
  const rows = report ? fmeaTopRows(report) : []
  const isNoShortfall = (r: (typeof rows)[number]) =>
    r.zero_reason === 'no_shortfall' && !r.criticality_eur_per_year
  const risks = rows.filter(r => !isNoShortfall(r)).slice(0, 3)
  const coped = rows.filter(isNoShortfall).map(r => riskName(r.name || r.mode_id))
  // Machines the ranking left out because the study had too few calculation steps for all of them.
  const unexamined = (report?.sections?.fmea_top?.payload as { not_examined?: string[] } | null | undefined)?.not_examined ?? []
  const noCost = noCostReason(report)
  // An older study's cost is withheld with its own note.
  const costNote = report?.cost_note ?? noCost
  // The cost's reason is on its own tile, so it is not repeated among the gaps.
  const gaps = report ? notEstablishedNotes(report).filter(g => !(g.name === 'cost' && noCost)) : []
  // A cheaper battery duration the study's levers already found (WALK-IMPROVE-1).
  const levers = useHubLevers(!running && leversFinding(review?.findings) != null)
  const cheaper = cheaperDuration(review?.findings, levers, report)
  const cost = report?.cost_at_target_eur
  const lcoh = report ? lcohChip(report) : null
  // The cost of ammonia per t, where the design synthesises it (issue 28a); the study's figure only.
  const lcoa = report?.tea?.lcoa_eur_per_t ?? null
  // A cost from before the app counted plants for their years in service only: withheld, with the reason.
  const oldCosts = report?.tea?.unit_costs_out_of_date === true
  const lcohReason = oldCosts && lcoh?.status === 'not_established' ? lcoh.note : null
  const lcoaReason = oldCosts && report?.tea?.lcoa_status === 'not_established' ? report.tea.lcoa_note : null
  const teaCurrency = report?.tea?.currency || 'EUR'
  const project = useUIStore(s => s.currentProject)
  const multiPeriod = report?.period_basis === 'npv_multi_period'
  const periods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods,
    enabled: !!project && multiPeriod,
  })
  // The dispatch solve's cost in Guided's words (UX 34 on #2140): its basis from the status, its periods
  // from the network (the study's report is not there before the study ran).
  const simStatus = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus, enabled: !!project })
  const networkPeriods = useQuery({
    queryKey: nk(project, 'investmentPeriods'), queryFn: networkApi.getInvestmentPeriods, enabled: !!project,
  })
  const dispatchWords = guidedCostWords(simStatus.data, (networkPeriods.data?.periods?.length ?? 0) > 1)
  const setStep = useHubDesignStore(s => s.setStep)
  // A plant with no load (template-e2e 27, TE2E-27-RUN-1): no study; its result is the optimisation's.
  const noLoad = useNoLoadPlant()
  // Results that came with the project, never checked against its inputs (PG-12): never read as current.
  const uncheckedKinds = useUncheckedRunKinds()
  const uncheckedReason = useUncheckedReason()
  // The four category tiles (UX S6, G4/G6), shown whether or not the study ran.
  const summary = review?.summary ?? {}
  const verdict = summary.verdict
  // Out-of-date figures are marked on the tiles too, not only above them (UX review N4, L5).
  // DC-02 (owner): a dispatch solve with no edit since keeps the study's figures, labelled as from the earlier solve.
  const earlierSolve = studyFromEarlierSolve(review, study)
  // Known out of date, by an edit or a correction: the banner says which.
  const outOfDate = studyOutOfDate(study)
  const stale = review?.stale === true && !outOfDate && !earlierSolve
  // Null or missing means the server could not compare (GK B F1): only a strict `false` reads as current.
  const freshnessUnknown = !outOfDate && study?.edited_since_study !== false && !stale
  const reliability = {
    hasResults: studyHasResults(study), running,
    lole: judgedLole(summary.worst_stage, summary.mc_lole_h_per_year ?? averageLole(report)),
    period: summary.worst_stage?.period ?? null,
    stages: report ? certificationPayload(report)?.stages : null,
    worstStage: report ? certificationPayload(report)?.worst_stage : null,
    stagesNote: report ? stagesNote(certificationPayload(report)) : null,
    target: summary.target_lole_h ?? null,
    horizonYears: horizonYearsOf(report),
    stale,
    earlierSolve,
    corrected: studyCorrected(study) ? forStudy(study, CORRECTED_REASON) : null,
    noVerdict: hasNoVerdict(template?.id),
    verdict: verdict === 'pass' || verdict === 'fail' || verdict === 'inconclusive' ? verdict : null,
    feederBound: summary.feeder_bound != null
      || (report ? certificationPayload(report) : null)?.undecided != null || summary.rare_outages_held != null,
    criticalLoadShort: !!summary.critical_load_note,
    noFailureData: summary.no_failure_data_holds === true,
    assumed: assumedCases(summary.assumed_ranges, summary.verdict),
    belowFloor: (report ? certificationPayload(report) : null)?.below_floor === true,
  } as const

  if (!studyHasResults(study)) {
    // Never an empty or greyed card (UX S6, G2): say why, and how to get there.
    return (
      <CardShell step="results" next="improve" testId="hub-card-results" title="Results"
        intro={noLoad ? NO_LOAD_RESULTS_INTRO : undefined}>
        {/* The study chain heads §10 (DC COH 17); a project without a chain shows nothing. */}
        <StudyChainStepper />
        {/* A solve under the CO₂ limit that found no design says so first (DC review 02). */}
        <Co2LimitRefusal mode="guided" />
        <FrequencyCutsNote />
        {noLoad ? (
          <PlantResult reliability={reliability} />
        ) : running ? (
          <ResultState state="running" reason="The study is running; its verdict, cost and risks appear here when it finishes." />
        ) : run?.solved && run.objective != null ? (
          // An Expert solve with no study is never "Not run yet" (control-strategy 06): its cost, from the
          // dispatch solve, out of date when the backend says so, and the study offered by name.
          <div className="flex flex-col gap-1.5" data-testid="hub-results-dispatch">
            <Kpi testId="hub-results-dispatch-cost" headline label={dispatchWords.label}
              value={`${run.objective < 0 ? '−' : ''}${money(run.objective, 'EUR')}`}
              state={run.current ? 'ready' : 'stale'} basis={dispatchWords.basis} />
            <SourceRunLine testId="hub-results-source" mode="guided" source="dispatch" at={run.at} outOfDate={!run.current}
              missing={{ run: 'study', action: RUN_STUDY_LINK }} />
          </div>
        ) : (
          <ResultState state="not_run" reason="The study writes its verdict, cost and risks here."
            action={RUN_STUDY_ACTION} />
        )}
        <NoVerdictNote templateId={template?.id} testId="hub-results-no-verdict" />
        {/* The model and its inputs can be handed off before any solve or study (reports walk 10). */}
        <ExportRow />
        <GridExtensionCard />
        {/* The front trades reliability against cost and CO₂: a plant with no load has none to trade. */}
        {!noLoad && <FrontTile />}
        {/* No headline yet, so every tile keeps its figure; a plant's NPV is in its result above. */}
        <ChaptersSection reliability={reliability} headlined={noLoad ? ['investment'] : []} />
      </CardShell>
    )
  }

  return (
    <CardShell step="results" next="improve" testId="hub-card-results" title="Results">
      <StudyChainStepper />
      <Co2LimitRefusal mode="guided" />
      <FrequencyCutsNote />
      {/* One amber line (D-3): the edited fact subsumes solved-since. */}
      {outOfDate && (
        <p data-testid="hub-results-edited"
          className="rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] text-warn">
          {/* One cause: the correction first. A second app update also reads as edited, so it can't say "edited since". */}
          {studyCorrected(study) ? forStudy(study, correctedBannerText(study?.out_of_date_note ? null : study?.edited_since_study))
            : study?.out_of_date_note ? `Out of date: ${study.out_of_date_note}` : EDITED_TEXT}
        </p>
      )}
      {freshnessUnknown && (
        <p data-testid="hub-results-freshness-unknown"
          className="rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] text-warn">
          {FRESHNESS_UNKNOWN_TEXT}
        </p>
      )}
      {uncheckedKinds.length > 0 && (
        // One visible mark per card, the header tooltip's words (PG-04b).
        <p data-testid="hub-results-unchecked"
          className="rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] text-warn">
          {uncheckedKindsSentence(uncheckedKinds, uncheckedReason)}
        </p>
      )}
      {earlierSolve && (
        <p data-testid="hub-results-earlier-solve" className="text-[12px] text-muted">{EARLIER_SOLVE_TEXT}</p>
      )}
      {stale && (
        // The shared stale state (UX audit L5), with the way to refresh it (UX review N4).
        <div data-testid="hub-results-stale"><ResultState state="stale" reason={STALE_TEXT}
          action={RUN_STUDY_ACTION} /></div>
      )}

      {review ? (
        <div className="flex flex-col gap-1">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">
            <Term k="verdict">Verdict</Term>
          </span>
          {!hasNoVerdict(template?.id) && (<>
            <p data-testid="hub-results-verdict" className="text-[14px] font-semibold text-text">
              {headline(review, report)}
            </p>
            {review.status === 'ok' && <AssumedDataLines said={review.summary?.assumed_ranges}
              noData={review.summary?.no_failure_data_holds ? null : review.summary?.no_failure_data}
              notCounted={review.summary?.not_counted} feeds={review.summary?.feeds_note} testId="hub-results-assumed-data" />}
            <WhyThisNumber figure="verdict" />
            <BatteryNote batteries={summary.batteries} unit="h/yr" perYear stage={summary.worst_stage} figureName={figureName('expected_shortfall')} />
          </>)}
          <WhatWeAssumed testId="hub-results-what-we-assumed" />
          <NoVerdictNote templateId={template?.id} testId="hub-results-no-verdict" />
          {cheaper && (
            <p data-testid="hub-results-cheaper-duration" className="text-[12px] text-text">
              {cheaper}{' '}
              <button type="button" data-testid="hub-results-design-options" onClick={openDesignOptions}
                className="text-accent hover:underline">
                {SECTION_LABEL.levers} ›
              </button>
            </p>
          )}
          {/* P26 gate: with no goal the headline asks for one — take the user there. */}
          {review.status === 'ok' && review.summary?.target_lole_h == null && !hasNoVerdict(template?.id) && (
            <button type="button" data-testid="hub-results-set-goal"
              onClick={() => setStep('goal', { user: true })}
              className="self-start mt-1 inline-flex items-center gap-1 rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white">
              Set a goal
            </button>
          )}
        </div>
      ) : (
        <p data-testid="hub-results-loading" className="text-[12px] text-muted">
          Reading the study's findings…
        </p>
      )}

      {/* Which run the verdict and figures come from; the dispatch solve offered when it has not run. */}
      <SourceRunLine testId="hub-results-source" mode="guided" source="study" at={study?.finished_at ?? null}
        outOfDate={stale || outOfDate}
        missing={run && !run.solved ? { run: 'dispatch', action: { label: 'Run the optimisation', onClick: () => requestDispatchSolve(), kind: 'run', disabled: runBusy }, busy: solveBusy } : undefined} />

      {/* An edit since the study makes the study's figures out of date too: the edited banner is their
          mark, and the headline's mixed-source line and chart then say so (review P1, GK B G1). */}
      <ResultsHeadline reliability={{ ...reliability, stale: stale || outOfDate }}
        freshnessUnknown={freshnessUnknown} ci={loleCi(report)} costEur={cost ?? null} cost={(cost != null || costNote != null) && (<>
        {/* The cost of the planned design at the pack's energy target, without shortfall costs, never "the
            cost of your goal" (P24-FE gate B1). The shared KPI tile (UX S6, G-item 2), glossary text on hover. */}
        <Kpi testId="hub-results-cost" headline
          label={costTileLabel(report?.period_basis, periods.data?.periods, report?.valued_to_year)}
          value={cost != null ? signedMoney(cost, 'EUR') : report?.cost_note ? '' : '—'} fromStudy={cost != null && solved === false && !stale && !freshnessUnknown}
          hint={solved === false && !stale && !freshnessUnknown ? `${TERM_FALLBACK.cost_at_target} ${FROM_STUDY_HINT}` : TERM_FALLBACK.cost_at_target}
          // The banner above says "Out of date" once for the card; the tile only dims.
          state={cost != null ? 'ready' : report?.cost_note ? 'stale' : 'unavailable'} reason={costNote ?? undefined} dimmed={stale || freshnessUnknown} />
        {productShortLines(report, cost != null).map(l => (
          <p key={l.text} data-testid="hub-results-product-short"
            className={`text-[12px] ${l.short ? 'text-warn' : 'text-muted'}`}>{l.text}</p>
        ))}
      </>)} />

      {/* The load kept on in an outage, once and muted, in SiteCard's own words (te-24, UX 32 GO);
          no line when the template has no must-stay-on share. */}
      {criticalKeptOn && (
        <p data-testid="hub-results-critical" className="text-[12px] text-muted">
          Kept on in an outage: {criticalKeptOn}
        </p>
      )}

      {/* The product costs share the headline's two-column grid (UX 31): hydrogen left, ammonia right,
          a lone tile in the left column. */}
      {(lcoh?.value != null || lcoa != null || lcohReason || lcoaReason) && (
        <div data-testid="hub-results-products" className="grid grid-cols-2 gap-2">
          {/* The cost of the product, where the design makes one (issue 28): hydrogen's levelised cost per kg,
              from the study report's TEA block; absent for a design with no electrolyser. */}
          {lcoh?.value != null && (
            <Kpi testId="hub-results-lcoh" label="Cost of hydrogen"
              value={`${unitPrice(lcoh.value, teaCurrency)}/kg`}
              hint="Levelised cost of the hydrogen this design produces, per kilogram, as the study priced it."
              state="ready" dimmed={stale || freshnessUnknown} />
          )}
          {lcohReason && <Kpi testId="hub-results-lcoh" label="Cost of hydrogen" value="" state="stale" reason={lcohReason} />}
          {/* Ammonia's cost per tonne (issue 28a), the unit of the template's Haber-Bosch flows (t/d);
              absent for a design with no ammonia synthesis. */}
          {lcoa != null && (
            <Kpi testId="hub-results-lcoa" label="Cost of ammonia"
              value={`${unitPrice(lcoa, teaCurrency)}/t`}
              hint="Levelised cost of the ammonia this design produces, per tonne, as the study priced it."
              state="ready" dimmed={stale || freshnessUnknown} />
          )}
          {lcoaReason && <Kpi testId="hub-results-lcoa" label="Cost of ammonia" value="" state="stale" reason={lcoaReason} />}
          {lcoh?.value != null && !!report?.tea?.idle_electrolysers?.length && (
            <p data-testid="hub-results-lcoh-idle" className="col-span-2 text-[11px] text-muted">
              {idleElectrolysersNote(report.tea.idle_electrolysers)}
            </p>
          )}
        </div>
      )}

      {/* What the study chose to build (walkthrough asset-investment 03). */}
      <SizedDesignTable report={report} mode="guided" testId="hub-results-sized" />

      {(risks.length > 0 || coped.length > 0) && (
        <div className="flex flex-col gap-1 text-[12px]">
          <span className="font-semibold text-text"><Term k="top_risks">Biggest risks</Term></span>
          {risks.length > 0 && <ol data-testid="hub-results-risks" className="ml-4 list-decimal">
            {risks.map((r, i) => (
              <li key={r.mode_id} data-testid={`hub-results-risks-${i}`}>
                {riskName(r.name || r.mode_id)}
                {r.criticality_eur_per_year != null && (
                  <span className="text-muted">
                    {' · '}{r.criticality_eur_per_year > 0
                      ? `about ${money(r.criticality_eur_per_year, 'EUR')} per year`
                      // P29 (B3): the same reason text as the FMEA tab.
                      : (zeroReasonText(r.zero_reason) ?? 'no measurable cost')}
                  </span>
                )}
              </li>
            ))}
          </ol>}
          {coped.length > 0 && (
            <span className="text-muted" data-testid="hub-results-no-shortfall">
              Also checked: {coped.join(', ')}: no shortfall, the site copes without {coped.length > 1 ? 'them' : 'it'}.
            </span>
          )}
          {unexamined.length > 0 && (
            <span className="text-muted" data-testid="hub-results-unexamined">
              Not checked, for lack of calculation steps: {[...new Set(unexamined.map(riskName))].join(', ')}. To check {unexamined.length > 1 ? 'them' : 'it'}, raise Calculation steps before you run the study.
            </span>
          )}
        </div>
      )}

      {gaps.length > 0 && (
        <div className="flex flex-col gap-1 text-[12px]">
          <span className="font-semibold text-text">
            <Term k="not_established">What the study could not establish</Term>
          </span>
          <ul data-testid="hub-results-gaps" className="ml-4 list-disc">
            {gaps.map(g => (
              <li key={g.name}>
                <span className="text-text">{SECTION_LABEL[g.name] ?? 'Another part of the study'}</span>
                <span className="text-muted">: {plainReason(g.note)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-start gap-2">
        {project && <DownloadReport project={project} />}
        <button type="button" data-testid="hub-results-open-report" onClick={openFullReport}
          className="self-start inline-flex items-center gap-1.5 rounded border border-border px-3 py-1.5 text-[12px] text-text hover:border-accent hover:text-accent">
          <FileText size={13} /> Show the engineering detail
        </button>
      </div>
      <BusinessCaseTile />
      <ExportRow />
      <GridExtensionCard />
      <FrontTile />
      <ChaptersSection reliability={reliability} headlined={[...HEADLINED]} noCost={cost == null} />
    </CardShell>
  )
}
