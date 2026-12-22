// The Control card's two study tabs (W10 R3, card-workspaces.md §3.3 C): "Island &
// ride-through" and "Grid-forming". The Run does not request the island study yet
// (island_checks is "not yet available"), so both show what the campus island study already
// holds, read-only and labelled with where it came from (O2): never styled as a Run output,
// no freshness of the solve, no Run button. The study is started where it is run today (Grid
// study); the cuts' loop too. The load-smoothing screen stays in the grid-readiness scorecard
// (RLR-527), so the island tab links to it and copies nothing.
import { useQuery } from '@tanstack/react-query'
import { errorText, isOtherKind } from '../../api/campusElectrical'
import { displayedResultsApi, type Displayed } from '../../api/displayedResults'
import { inScope } from '../../api/flow'
import { useUIStore } from '../../store/uiStore'
import { openPanel } from './openPanel'
import { showGridReadiness, showResultsTab } from '../../layout/flowNavigation'
import { Btn, PageSection } from '../../components/PageKit'
import EmptyState from '../../components/EmptyState'
import ResultState, { StatePill } from '../../components/ResultState'
import { ScopeGate } from '../../components/flowScope/ScopeGate'
import { useFlowScope } from '../../components/flowScope/useFlowScope'
import { ISLAND_REPORT_KEY, IslandReportView } from '../CampusIslandSection'
import CampusIslandCutsSection from '../CampusIslandCutsSection'
import CampusIslandGfmSection, { GFM_KEY } from '../CampusIslandGfmSection'
import CampusControlStrategySection from '../CampusControlStrategySection'

/** Next from the Control results (§3.3 A): Reliability when it is in scope, else Hand-off. */
function ControlNext() {
  const { scope, isSuccess } = useFlowScope()
  if (!isSuccess) return null
  const reliability = inScope(scope, 'reliability')
  const go = () => (reliability ? showResultsTab('adequacy') : openPanel('results', 'reports'))
  return (
    <p data-testid="control-next" className="text-[11px] text-muted">
      Next: {reliability ? 'Reliability' : 'hand off'}{' '}
      <button type="button" data-testid="control-next-open" onClick={go} className="text-link underline underline-offset-2">
        {reliability ? 'Open Adequacy' : 'Open Reports'} ›
      </button>
    </p>
  )
}

function Note({ children, testId = 'control-tab-state' }: { children: React.ReactNode; testId?: string }) {
  return <p className="text-[12px] text-muted" data-testid={testId}>{children}</p>
}

/** The registry's catch-all reason (flow_scope._NOT_HERE): it says nothing a reader can act on. */
const GENERIC_NOT_HERE = "It can't be run from here yet."
const NO_PROJECT = 'Open a project to see its island results.'
const OTHER_KIND = 'The island checks are for capacity-expansion (hub) projects.'

/** "From the island study (run 2026-10-22)": where the numbers come from, with the pill when they moved. */
function Provenance({ at, stale, unchecked, testId }: {
  at: string | null | undefined; stale: boolean; unchecked?: boolean; testId: string
}) {
  const day = at ? at.slice(0, 10) : null
  return (
    <p className="flex flex-wrap items-center gap-2 text-[11px] text-muted" data-testid={testId}>
      <span>From the island study ({day ? `run ${day}` : 'latest run'}).{unchecked && ' Could not check whether it is out of date.'}</span>
      {stale && <span data-testid="control-stale"><StatePill state="stale" /></span>}
    </p>
  )
}

/** The campus routes refuse a project that is not a hub with this kind (409); any other refusal, a campus run
 *  that moved while the view was read among them, is said as it is. */
const isWrongKind = (e: unknown) => isOtherKind(e)
  && (e as { response?: { data?: { detail?: { error_kind?: string } } } }).response?.data?.detail?.error_kind
    === 'campus_wrong_project_kind'

/** A bound part whose source could not be read: said under its own section, never as "not run" (A5.2 S6c). */
function Unreadable({ testId, children }: { testId: string; children: string }) {
  return <div data-testid={testId}><ResultState state="read_failed" reason={children} /></div>
}

/** The tab's bound view (A5.2 S6c): what it renders and the binding its root wears. */
const mark = (tab: string, d: Displayed<unknown>) => ({
  'data-result-tab': tab, 'data-result-binding': JSON.stringify(d.binding),
})

export function IslandTab() {
  const name = useUIStore(s => s.currentProject)
  // Under the report's key, so the cuts and the control strategy refresh it when they change the island study.
  const view = useQuery({ queryKey: [...ISLAND_REPORT_KEY(name ?? ''), 'displayed'], queryFn: displayedResultsApi.island,
    retry: false, enabled: !!name })
  if (!name) return <div className="p-4"><EmptyState testId="control-tab-state" title="No project open">{NO_PROJECT}</EmptyState></div>
  if (view.isError) {
    return <div className="p-4">{isWrongKind(view.error) ? <EmptyState testId="control-tab-state" title="Not available for this project">{OTHER_KIND}</EmptyState> : <Note>{errorText(view.error)}</Note>}</div>
  }
  if (view.isPending) return <div className="p-4"><Note>Loading…</Note></div>
  // 204: no study, no table of the island hours (the report's `inputs` tables are the island data the project
  // carries, not a result) and no cuts. Any part shown or unreadable is served and shown, never this gate.
  const displayed = view.data
  const b = displayed?.binding
  return (
    <div className="space-y-3 p-4 h-full overflow-y-auto" data-testid="island-tab" {...(displayed ? mark('island', displayed) : {})}>
      {displayed && b ? (
        <>
          {b.study_state === 'unreadable'
            ? <Unreadable testId="island-study-unreadable">The island study could not be read. Try again in a moment.</Unreadable>
            : <Provenance at={b.study_at} stale={b.freshness === 'stale'}
                unchecked={b.freshness === 'unreadable'} testId="island-from" />}
          <PageSection title="Island & ride-through" hint="Ride-through, the instant of islanding, and the cost of island capability">
            {b.report_state === 'unreadable'
              ? <Unreadable testId="island-report-unreadable">The island report could not be read. Try again in a moment.</Unreadable>
              : <IslandReportView report={displayed.data.report ?? undefined} />}
          </PageSection>
          <PageSection title="Frequency cuts" hint="Proposed by the last campus run">
            <CampusIslandCutsSection name={name} mode="read"
              shown={{ data: displayed.data.cuts, state: b.cuts_state ?? 'unreadable' }} />
            <div className="mt-2"><Btn data-testid="island-cuts-open"
              onClick={() => openPanel('scenarios', 'campusStudy')}>Apply or take back cuts in Grid study ›</Btn></div>
          </PageSection>
          <PageSection title="Load smoothing" hint="Whether the battery holds the load's steps inside the connection's limits">
            <p className="text-[12px] text-muted">
              The smoothing screen is judged with the grid-code verdicts, before and after the battery.{' '}
              <button type="button" data-testid="island-scorecard-link" className="text-link underline underline-offset-2"
                onClick={showGridReadiness}>Readiness › Grid readiness ›</button>
            </p>
          </PageSection>
        </>
      ) : (
        <NoIslandResults>
          <Btn onClick={() => openPanel('scenarios', 'campusStudy')} data-testid="island-run-link">
            Run the island study in Grid study ›
          </Btn>
        </NoIslandResults>
      )}
      <ControlNext />
    </div>
  )
}

/** No island results. island_checks is "not yet available" in the scope (the Run does not request
 *  it), so the tab says "Not yet available" with its why (§2.3); a site that does not offer it, or
 *  one where it can be switched on, gets ScopeGate's own words. */
function NoIslandResults({ children }: { children: React.ReactNode }) {
  const { registry } = useFlowScope()
  const opt = registry?.cards.find(c => c.id === 'control')?.options.find(o => o.id === 'island_checks')
  if (opt?.status === 'not_yet_available') {
    return (
      <div className="space-y-2" data-testid="island-tab-state">
        <EmptyState testId="island-gate-why" title="Not yet available">
          {opt.reason && opt.reason !== GENERIC_NOT_HERE ? `${opt.reason} ` : ''}The island study has not been run for this project. Run it in Grid study.
        </EmptyState>
        {children}
      </div>
    )
  }
  return <ScopeGate card="control" option="island_checks" testId="island-gate">{children}</ScopeGate>
}

export function GridFormingTab() {
  const name = useUIStore(s => s.currentProject)
  // Under the settings' key, so a search, an apply or a control-strategy apply refreshes it.
  const view = useQuery({ queryKey: [...GFM_KEY(name ?? ''), 'displayed'], queryFn: displayedResultsApi.gridForming,
    retry: false, enabled: !!name })
  if (!name) return <div className="p-4"><EmptyState testId="control-tab-state" title="No project open">{NO_PROJECT}</EmptyState></div>
  if (view.isError) {
    return <div className="p-4">{isWrongKind(view.error) ? <EmptyState testId="control-tab-state" title="Not available for this project">{OTHER_KIND}</EmptyState> : <Note>{errorText(view.error)}</Note>}</div>
  }
  if (view.isPending) return <div className="p-4"><Note>Loading…</Note></div>
  // Never 204: with nothing run, the sections say so in their own words, with their actions.
  const displayed = view.data
  if (!displayed) {
    return <div className="p-4"><Unreadable testId="control-tab-state">The grid-forming results could not be read. Try again in a moment.</Unreadable></div>
  }
  const b = displayed.binding
  const gfm = displayed.data.gfm
  return (
    <div className="space-y-3 p-4 h-full overflow-y-auto" data-testid="grid-forming-tab" {...mark('grid_forming', displayed)}>
      {/* the section below wears the one Out of date pill, with its reason */}
      {gfm?.recommendation && (
        <Provenance at={gfm.recommended_at} stale={false} testId="grid-forming-from" />
      )}
      <p className="text-[11px] text-muted" data-testid="grid-forming-label">Heuristic screening, not a certificate.</p>
      <CampusControlStrategySection name={name}
        shown={{ data: displayed.data.control_strategy, state: b.control_strategy_state ?? 'unreadable' }} />
      <CampusIslandGfmSection name={name} shown={{ data: gfm, state: b.gfm_state ?? 'unreadable' }} />
      <ControlNext />
    </div>
  )
}
