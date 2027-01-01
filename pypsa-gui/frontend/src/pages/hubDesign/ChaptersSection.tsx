// The Guided report entry (UX overhaul S6, G4/G6): the four category tiles
// under the Results card, at Guided density, each opening its own detail.
// Reads share the Expert views' query keys, so one cache serves both.
import { failedReadState } from '../../components/ResultState'
import { OpenScorecardLink } from '../../components/gridReadiness/GridConnectionCard'
import { useEffect, useRef } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import Kpi from '../../components/Kpi'
import { useOutOfDateReasons } from '../../components/ResultsOutOfDate'
import { campusApi, isActiveRun } from '../../api/campusElectrical'
import { financeApi } from '../../api/finance'
import { resultsApi, simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { CAMPUS_KEY, CAMPUS_RUN_POLL_MS } from '../CampusElectricalPanel'
import { isRunJob, useTick } from '../campusRunProgress'
import { GFM_KEY } from '../CampusIslandGfmSection'
import { chapterTiles, dispatchSolved, tileHint, type ChapterId, type ChapterInputs, type ChapterOpen } from './chapters'
import { useHubDesignStore } from './hubDesignStore'
import RunGridChecks from './RunGridChecks'
import CampusBayRatings from '../CampusBayRatings'
import ProductionTiles from '../results/ProductionTiles'
import { useInScope } from '../../components/flowScope/useFlowScope'
import { useDispatchRun } from '../../hooks/useDispatchRun'
import { useProjectRun } from '../../hooks/useProjectRun'
import { RUN_NAME } from '../../utils/runStatus'
import { useNoLoadPlant } from '../../hooks/useVerdictStudyEntry'
import { ControlChapter } from './ControlChapter'
import { AddToScope } from '../../components/flowScope/ScopeCards'
import InvestmentCaseRunPanel from '../results/investment/InvestmentCaseRunPanel'
import { useInvestmentCaseRun } from '../results/investment/useInvestmentCaseRun'

const OPEN_LABEL = (o: ChapterOpen) =>
  'step' in o ? 'Go to Goal' : o.panel === 'campusResults' || o.panel === 'campusStudy' ? 'Open the grid checks' : 'Open the detail'

function is409(e: unknown): boolean {
  return (e as { response?: { status?: number } } | null)?.response?.status === 409
}

/** The four tiles and the reads behind them. The Results headline calls it too: the
 *  query keys are shared, so both read one cache and never disagree (guided-results 01). */
export function useChapterTiles(reliability: ChapterInputs['reliability'], noCost = false) {
  const staleReason = useOutOfDateReasons().figures
  const project = useUIStore(s => s.currentProject)
  const icStudy = useQuery({
    queryKey: nk(project, 'results', 'investment_case'),
    queryFn: () => financeApi.getInvestmentCase(), enabled: !!project,
  })
  const icRunning = icStudy.data?.status === 'running'
  const icReport = useQuery({
    queryKey: nk(project, 'results', 'investment_case', 'report'),
    queryFn: () => financeApi.getReport(), enabled: !!project && !icRunning,
  })
  // A case that finishes has a new report: the read made while it ran (empty) is replaced, even
  // inside the cache's fresh window (template-e2e 27: the tile kept "Not run yet" until a reload).
  const qc = useQueryClient()
  const wasRunning = useRef(false)
  useEffect(() => {
    // Each reader of the tiles sees the same transition: the first marks the report invalid, the others skip.
    const reportKey = nk(project, 'results', 'investment_case', 'report')
    if (wasRunning.current && !icRunning && !qc.getQueryState(reportKey)?.isInvalidated) {
      void qc.invalidateQueries({ queryKey: reportKey, exact: true })
    }
    wasRunning.current = icRunning
  }, [icRunning, project, qc])
  const campus = useQuery({
    queryKey: CAMPUS_KEY(project ?? ''), queryFn: () => campusApi.state(project ?? ''),
    enabled: !!project, retry: false,
    // A running study takes up to an hour: follow it, so the tile shows its stage and time.
    refetchInterval: q => (isRunJob(q.state.data?.run_job) && isActiveRun(q.state.data?.run_job)
      ? CAMPUS_RUN_POLL_MS : false),
  })
  useTick(isRunJob(campus.data?.run_job) && isActiveRun(campus.data?.run_job))
  const status = useQuery({
    queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus, enabled: !!project,
  })
  // The Production group (grid-to-process 07): absent when the network has no product bus.
  const processView = useQuery({
    queryKey: nk(project, 'results', 'process_view'), queryFn: resultsApi.getProcessView,
    enabled: !!project, retry: false,
  })
  // The campus GFM settings, for the operation tile's control line (GFM-b);
  // only for a hub with a campus run (the island section's own key).
  const gfm = useQuery({
    queryKey: GFM_KEY(project ?? ''), queryFn: () => campusApi.gfmSettings(project ?? ''),
    enabled: !!project && !!campus.data, retry: false,
  })

  // The grid-checks line reads the backend's one count (coherence 07). No edit-counter poll here: Expert
  // never watches it (P33b), and a campus run's invalidation (this key's root) refreshes the count.
  const readiness = useQuery({
    queryKey: ['campusElectrical', 'grid_readiness', project, 'count'],
    queryFn: () => campusApi.gridReadiness(project ?? ''),
    enabled: !!project && !is409(campus.error), retry: false,
  })
  const noLoad = useNoLoadPlant()
  const dispatchRun = useDispatchRun()
  const solving = useProjectRun()?.name === RUN_NAME.solve
  const tiles = chapterTiles({
    investment: { study: icStudy.data ?? null, report: icRunning ? null : icReport.data ?? null },
    grid: { campus: campus.data ?? null, notHub: is409(campus.error), count: readiness.data?.count ?? null,
      countRead: readiness.isLoading ? 'reading' : readiness.isError ? failedReadState(readiness.error) : undefined },
    reliability: { ...reliability, solved: status.isSuccess ? dispatchSolved(status.data) : undefined },
    operation: { status: status.data ?? null, gfm: gfm.data ?? null, noLoad, solving, noCost,
      current: dispatchRun?.solved ? dispatchRun.current : undefined, staleReason },
  })
  // The stored report as the run panel reads it: null before a run (or while
  // one runs), undefined while it is not read yet (issue 22, S2b).
  const report = icRunning ? null : icReport.isSuccess ? (icReport.data ?? null) : undefined
  return { tiles, processView: processView.data, icReport: report, icStudy: icStudy.data ?? null }
}

/** `headlined`: tiles whose figure, state and Expert link the Results headline shows; here
 *  they keep their group and say so (one number, one place; one entry point per destination). */
export function ChaptersSection({ reliability, headlined = [], noCost = false }: {
  reliability: ChapterInputs['reliability']; headlined?: ChapterId[]
  /** The study's cost tile above reads not established. */
  noCost?: boolean
}) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const setStep = useHubDesignStore(s => s.setStep)
  const { tiles, processView, icReport } = useChapterTiles(reliability, noCost)
  // Before the study has results the Investment tile is not headlined: it runs
  // the investment case itself (issue 22, S2b), as the headline's NPV does after.
  const icRun = useInvestmentCaseRun()

  // The grid checks are Grid › Grid code & electrical design's (W4a).
  const gridInScope = useInScope('grid', 'grid_code')
  // The grid-forming line is Control's: none when Control is out of scope (control-strategy 06).
  const controlInScope = useInScope('control')

  const open = (o: ChapterOpen) => {
    if ('step' in o) { setStep(o.step, { user: true }); return }
    const ui = useUIStore.getState()
    ui.setSlidePanel(o.panel)
    if (o.panel === 'results') ui.requestResultsTab(o.tab, o.section)
  }

  return (
    <section data-testid="hub-chapters" className="flex flex-col gap-2">
      <h3 className="text-h3 font-semibold text-text">The whole picture</h3>
      <div className="grid grid-cols-2 gap-2">
        {tiles.map(t => (
          <div key={t.id} className="flex flex-col gap-1.5 rounded-card border border-border/70 p-2" data-testid={`hub-chapter-${t.id}`}>
            <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">{t.group}</span>
            {headlined.includes(t.id) ? (
              <p className="text-[11.5px] text-muted" data-testid={`hub-chapter-${t.id}-headlined`}>
                {t.label}: in the headline above.
              </p>
            ) : (
              <Kpi lead={t.lead} label={t.label} value={t.value} unit={t.unit} basis={t.basis} caveat={t.caveat}
                state={t.state} fromStudy={t.fromStudy}
                // The run panel states "not run yet" and a refusal's needs itself.
                reason={t.id === 'investment' && (t.state === 'not_run' || icRun.blocker) ? undefined : t.reason}
                hint={tileHint(t)} testId={`hub-chapter-${t.id}-kpi`} />
            )}
            {t.warning && !headlined.includes(t.id) && (
              <p className="text-[11.5px] text-warn" data-testid={`hub-chapter-${t.id}-warning`}>{t.warning}</p>
            )}
            {t.control && controlInScope && (
              <p className="text-[11.5px] text-muted" data-testid={`hub-chapter-${t.id}-control`}>
                {t.control.text}{' '}
                {t.control.resolve && (
                  <button type="button" data-testid={`hub-chapter-${t.id}-solve`}
                    onClick={() => useUIStore.getState().requestRunSolve()}
                    className="text-link underline underline-offset-2">Solve</button>
                )}
              </p>
            )}
            {t.id === 'investment' && !headlined.includes(t.id) && (
              <InvestmentCaseRunPanel run={icRun} mode="guided" report={icReport} stateShown />
            )}
            {t.id === 'grid_plan' && project && ['not_run', 'stale', 'unavailable', 'read_failed'].includes(t.state) && (
              gridInScope
                ? <RunGridChecks project={project} again={t.state !== 'not_run'} disabled={t.state === 'running'} />
                : <AddToScope card="grid" option="grid_code" testId="hub-run-grid-checks-out-of-scope" />
            )}
            {t.id === 'grid_plan' && project && gridInScope && ['not_run', 'stale', 'unavailable', 'read_failed', 'ready'].includes(t.state) && (
              <details data-testid="hub-switchgear-bays">
                <summary className="text-[11.5px] text-link cursor-pointer">Switchgear bays</summary>
                <CampusBayRatings name={project}
                  onChanged={() => qc.invalidateQueries({ queryKey: ['campusElectrical'] })} />
              </details>
            )}
            {t.id === 'grid_plan' && ['ready', 'stale'].includes(t.state) && (
              <OpenScorecardLink testId="hub-chapter-grid_plan-scorecard" className="self-start text-[11.5px]" />
            )}
            {/* A headlined figure's way in is its link in the headline: one entry point per destination. */}
            {!headlined.includes(t.id) && (
              <button type="button" data-testid={`hub-chapter-${t.id}-open`} onClick={() => open(t.open)}
                className="self-start text-[11.5px] text-link underline underline-offset-2">
                {OPEN_LABEL(t.open)}
              </button>
            )}
          </div>
        ))}
        <ControlChapter />
      </div>
      <ProductionTiles view={processView} />
    </section>
  )
}
