import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ReliabilityGoalSummary } from '../../components/reliabilityGoal/ReliabilityGoalSummary'
import { FileText } from 'lucide-react'
import { resultsApi } from '../../api/simulation'
import { openReliabilityGoal } from '../../layout/flowNavigation'
import { SETTINGS_NOT_KEPT_TEXT, useSettingsNotKept } from '../../hooks/useSettingsNotKept'
import ResultState from '../../components/ResultState'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import {
  AdequacyChips, CoptChips,
  type AdequacyReportPayload, type CoptPayload,
} from './adequacy'
import { AssumptionsTable } from '../hubDesign/cards/AssumptionsBehindResult'
import { FrontPanel } from './FrontPanel'
import { FrontierPanel } from './FrontierPanel'
import { ReserveMarginPanel } from './ReserveMarginPanel'
import { McPanel } from './McPanel'
import { LoopPanel } from './LoopPanel'
import { MarginLoopPanel } from './MarginLoopPanel'
import { certificationHeadline, EhReferenceDesignPanel, verdictTone } from './EhReferenceDesignPanel'
import { studyVerdictLine } from './studyVerdict'
import { CORRECTED_REASON, forStudy, studyCorrected } from '../../utils/correctedStudy'
import { interval } from '../hubDesign/headline'
import { studyFromEarlierSolve, studyHasResults } from '../hubDesign/flow'
import { useHubReport, useHubReview, useHubStudy } from '../hubDesign/useHubData'

// ── Results → Adequacy ──────────────────────────────────────────────────────
//
// The IA split the Phase-6 record made conditional and Phase 7 triggered: the
// adequacy surfaces used to ride on the Lost load tab, beside the evidence
// they are read against, with the revisit condition recorded verbatim in
// McPanel.tsx — "when the Phase-7 coupling loop or a fourth study lands, this
// tab has tipped and the adequacy surfaces split into a dedicated
// Results→Adequacy tab". The loop landed; this is that tab.
//
// ★ THE INVARIANT THIS TAB EXISTS TO KEEP: there is NO early return here.
// Not on a solve existing, not on a reliability target being set, and above
// all not on lost load — the tab it split from gated its whole body on
// `totals.mwh > 0`, which hid the studies exactly when the plan had succeeded.
// A reliable system is precisely where these surfaces must still render: the
// COPT screening needs no solve at all, the frontier and the MC are studies
// the user starts FROM this tab, and the loop's whole purpose is to be run on
// a plan that already looks fine to the LP. Every panel below therefore mounts
// unconditionally and states its own empty case in its own words.
//
// Reading order is the ANALYSIS order: what standard actually bound, the
// storage-blind screening beside it, the firm-capacity standard that is the
// OTHER thing the last solve may have been held to, the cost-vs-availability
// curve those points sit on, the sampler that answers what the convolution
// cannot, and finally the two loops that drive the sampler's verdict back
// into the plan — the energy cap first, then the reserve margin, which is the
// lever to reach for when the cap loop reports that no cap can get there. The reserve margin sits with the standards rather than with the
// studies because it is one: it shaped the plan every study below is measured
// on, and reading a Monte-Carlo LOLE without knowing a margin forced 200 MW
// of peaker into the fleet is reading half the answer.

/** The failed verdict's next step, naming where each part of it is done. */
const FAIL_NEXT = 'Next: tighten the energy target in the reliability goal and run the study again, '
  + 'or open the study and press Ask the assistant to review.'

export default function AdequacyTab() {
  const currentProject = useUIStore(s => s.currentProject)
  const setSlidePanel = useUIStore(s => s.setSlidePanel)
  const requestReportGenerate = useUIStore(s => s.requestReportGenerate)
  // Achieved-vs-target readout (adequacy plan Phase 1 Task 5). 204 → null.
  // Same query keys McPanel and LoopPanel use, so the three surfaces share one
  // round-trip per project rather than issuing their own.
  const { data: adequacy } = useQuery({
    queryKey: nk(currentProject, 'results', 'adequacy'),
    queryFn: () => resultsApi.getAdequacy(),
  })
  // COPT screening — side by side with the proxy; the divergence is the
  // diagnostic (spec §5.3). Needs no solve, so it is often the only number
  // here on a fresh session.
  const { data: copt } = useQuery({
    queryKey: nk(currentProject, 'results', 'copt'),
    queryFn: () => resultsApi.getCopt(),
  })
  const report = (adequacy ?? null) as AdequacyReportPayload | null
  // The reference design study's verdict leads the page (microgrid walkthrough 17): the screening's
  // figure below answers another question, and alone it reads as a pass.
  const { study, running } = useHubStudy()
  const { review, reading, failed } = useHubReview(studyHasResults(study))
  const studyReport = useHubReport(study, running)
  const verdict = studyVerdictLine({ review, study, reading, failed })
  // On assumed failure data the figure is a range of cases: its reason stands here, not one case's sampling range.
  const assumed = review?.status === 'ok' ? review.summary?.assumed_ranges : null
  const range = verdict?.state === 'verdict' && review?.status === 'ok' && !assumed ? interval(review, studyReport) : null
  // A study that is out of date is run again before its verdict is acted on.
  const rerun = studyCorrected(study) ? forStudy(study, CORRECTED_REASON)
    : study?.edited_since_study === true ? 'The network has been edited since this study. Run the study again to refresh.'
      : review?.status === 'ok' && review.stale === true && !studyFromEarlierSolve(review, study)
        ? 'This study is out of date. Run it again to refresh.' : null
  const next = verdict?.state === 'failed' ? 'Reload the page.'
    : verdict?.state !== 'verdict' ? null
    : rerun ? rerun
      : verdict.verdict === 'fail' ? [assumed?.text, FAIL_NEXT].filter(Boolean).join(' ')
        : assumed?.text ? assumed.text : studyReport ? certificationHeadline(studyReport)?.next ?? null : null
  const [showStudy, setShowStudy] = useState(0)
  const settingsNotKept = useSettingsNotKept()

  return (
    <div data-testid="results-view-adequacy" className="flex flex-col h-full overflow-auto p-4 gap-4">
      <header>
        <div className="flex items-center gap-2">
          <h3 className="text-h3 font-semibold text-text">
            Adequacy
          </h3>
          {/* WP7b: the studies on this tab are the report's evidence. Same
              control as the EH panel's, but "pre-armed": the Reports panel
              opens with the Generate dialog already up. */}
          <button
            type="button"
            onClick={() => { requestReportGenerate(); setSlidePanel('reports') }}
            data-testid="adequacy-open-reports"
            title="Open the Reports panel and generate a report from these studies"
            className="ml-auto inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent"
          >
            <FileText size={10} /> Reports
          </button>
        </div>
        <p className="text-[11px] text-muted mt-1">
          Reliability targets, screening, the cost-vs-availability frontier,
          sequential Monte Carlo, the planning loops that couple them, and the
          Energy Hub reference-design study that packages an archetype into one
          report. The engines answer different questions about the same system.
          Where they disagree is the diagnostic, not a bug.
        </p>
      </header>

      {verdict && (
        <div data-testid="adequacy-study-verdict" className="flex flex-col gap-0.5">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <p data-testid="adequacy-study-verdict-line"
              className={`text-[13px] font-semibold ${verdict.state === 'verdict' ? verdictTone(verdict.verdict) : 'text-muted'}`}>
              {verdict.text}
            </p>
            <button type="button" data-testid="adequacy-study-verdict-open"
              className="text-[11px] font-medium text-link underline underline-offset-2"
              onClick={() => setShowStudy(n => n + 1)}>Reference design study ›</button>
          </div>
          {(range || next) && (
            <p className={`text-[11px] ${verdict.state === 'verdict' && rerun ? 'text-warn' : 'text-muted'}`} data-testid="adequacy-study-verdict-detail">
              {[range && `Likely range ${range[0].toFixed(1)}–${range[1].toFixed(1)} h/yr.`, next].filter(Boolean).join(' ')}
            </p>
          )}
        </div>
      )}

      <AssumptionsTable testId="adequacy-assumptions-table" />

      {report ? (
        <AdequacyChips report={report} />
      ) : settingsNotKept ? (
        <div data-testid="adequacy-settings-not-kept"><ResultState state="unavailable" reason={SETTINGS_NOT_KEPT_TEXT} /></div>
      ) : (
        // Not an empty tab and not a stub: "no target" is an ANSWER, and the
        // next action differs by why. Everything below still runs.
        <p className="text-[11px] text-muted" data-testid="adequacy-no-target">
          {verdict
            ? 'The last solve itself had no unserved-energy target, so there is no achieved-vs-target readout for it.'
            : 'No reliability target was applied to the last solve, so there is no achieved-vs-target readout yet.'}
          {' '}Set the ENS target in the{' '}
          <button type="button" data-testid="adequacy-no-target-goal"
            className="font-medium text-link underline underline-offset-2"
            onClick={openReliabilityGoal}>reliability goal ›</button>{' '}
          and re-solve to get one. Or run the screening or the frontier below,
          neither of which needs a target to say something useful about this
          network.
        </p>
      )}
      {/* The LOLE goal the studies below judge against (walkthrough asset-investment 01). */}
      <ReliabilityGoalSummary testId="adequacy-goal" items={['target']} />

      <CoptChips
        copt={(copt ?? null) as CoptPayload | null}
        proxyEnsMwh={report?.metrics?.ens_mwh ?? null}
        besideVerdict={verdict != null}
      />

      <ReserveMarginPanel />
      <FrontierPanel goalMwh={report?.target?.system.cap_mwh ?? null} />
      {/* The two-axis front beside the one-axis frontier (DC review 01). */}
      <FrontPanel />
      <McPanel />
      <LoopPanel />
      {/* The SAME coupled search on the other lever (Phase 9). It sits after
          the energy-cap loop because it is read against that verdict: where
          the cap loop reports `unreachable`, the margin loop asks how much
          firm capacity would meet the target. Mounts unconditionally; 204 is
          ordinary before anything has been run. */}
      <MarginLoopPanel />
      {/* Energy Hub packaging study (P5 leftover): mounts last — consumes the
          standards and studies above into one ReferenceDesignReport. */}
      <EhReferenceDesignPanel showRequest={showStudy} />
    </div>
  )
}
