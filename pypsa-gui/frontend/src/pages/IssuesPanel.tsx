import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, AlertCircle, CheckCircle2, RefreshCw, ArrowRight, XCircle, X, Lightbulb, Wrench, Info } from 'lucide-react'
import toast from 'react-hot-toast'
import { simulationApi } from '../api/simulation'
import { networkApi } from '../api/network'
import { useSimulationStore } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { parseSuggestedCo2Value } from '../utils/carrierZeroCo2'
import type { Carrier, ValidationIssue } from '../api/types'
import { PageBody, PageSection, RowGrid, StatCard, Btn } from '../components/PageKit'
import { componentOfKey, usePlacementFindings } from '../site3d/placementFindingsStore'
import type { FindingKind, NativeFinding, NativeFindingKind, PlacementFinding } from '../site3d/placementCheck'
import { RunFromReadiness } from '../components/RunFromReadiness'
import { IntegratedRunCard } from './hubDesign/IntegratedCards'
import { FlowStateDot } from '../components/FlowStateDot'
import { FLOW_SECTIONS, type FlowSectionId } from '../api/flow'
import { useProjectFlow } from '../hooks/useProjectFlow'
import { AssumptionsCard, isAssumedItem } from './hubDesign/AssumptionsCard'
import { fieldWords, isOpenItem } from '../utils/flowItems'
import { useFieldWord } from '../hooks/useFieldWord'
import type { FlowItem } from '../api/flow'
import { sectionForComponent, sectionMeta } from '../layout/flowSections'
import { openFlowTarget, openOffGridConstraints, openOperatingReserve, openCfeTarget } from '../layout/flowNavigation'
import { CFE_TARGET_LABEL } from './hubDesign/cards/goalCardWords'
import { useTopologyFindings } from './useTopologyFindings'
import { TOPOLOGY_FINDING_TITLES, type TopologyFinding } from '../utils/topologyCheck'
import { GridReadinessScorecard, useGridReadiness } from '../components/gridReadiness/GridReadinessScorecard'
import { EnergizationTimeline } from '../components/gridReadiness/EnergizationTimeline'
import { NotInScopeGroup } from '../components/flowScope/NotInScopeGroup'
import { Co2LimitRefusal } from './results/Co2LimitRefusal'

// IssuesPanel — surfaces the backend's preflight validation findings as a
// browsable list. Reuses /api/simulation/preflight, which is the same gate
// /run uses; if this panel reports a clean check (not merely "empty" — see
// ADR-0001) the solver run will not fail on pre-checks (it can still hit
// numerical/feasibility errors during solve). A FAILED fetch is its own
// state ("could not run the validation check"), never rendered as emptiness
// — an unresolvable result must never collapse into the same picture as a
// genuine zero.
//
// Why a panel and not a banner: validation findings vary in severity and
// have detailed messages — a banner is too small. The panel lets users
// scan, jump to the offending component, and rerun the check.
export default function IssuesPanel() {
  const setSelectedComponent = useUIStore(s => s.setSelectedComponent)
  const setHighlightedComponent = useUIStore(s => s.setHighlightedComponent)
  const openRightPanel = useUIStore(s => s.openRightPanel)
  const currentProject = useUIStore(s => s.currentProject)
  // Last-solve failure card (from the SSE `done` payload via simulationStore).
  // Shown as a prominent banner above the live preflight findings — preflight
  // covers pre-solve checks; this covers what went wrong DURING the solve
  // (infeasible / unbounded / numerical / build error).
  const lastFailure = useSimulationStore(s => s.lastFailure)
  const setLastFailure = useSimulationStore(s => s.setLastFailure)
  const uiMode = useUIStore(s => s.uiMode)

  // Refetch on mount + every 15 s. The model may change between solves
  // (user edits buses, costs, etc.), so polling keeps the panel honest
  // without the user having to remember to refresh.
  const { data, isFetching, isError, error, refetch } = useQuery({
    queryKey: nk(currentProject, 'preflight'),
    queryFn: simulationApi.preflight,
    refetchOnMount: 'always',
    refetchInterval: 15_000,
    staleTime: 5_000,
  })

  // Carriers, for the one-click fix a `carrier_zero_co2` warning offers.
  // Fetched here (rather than relying on the Carrier tab having been
  // visited first) so the fix works the first time the user opens Issues.
  const { data: carriers = [] } = useQuery({
    queryKey: nk(currentProject, 'carriers'),
    queryFn: networkApi.getCarriers,
    staleTime: 60_000,
  })

  // Manual revalidate. Useful right after a bulk edit, before clicking Run.
  // Single refetch — previous implementation used `useMutation` that called
  // `preflight` then `refetch()` on success, sending two requests for one
  // user click. `refetch()` is sufficient: it re-runs the query function,
  // updates the cached data, and triggers re-render.
  const [isRevalidating, setIsRevalidating] = useState(false)
  const revalidate = async () => {
    setIsRevalidating(true)
    try {
      await refetch()
      toast.success('Validation rerun')
    } catch {
      toast.error('Validation failed')
    } finally {
      setIsRevalidating(false)
    }
  }

  // Split errors first, warnings second. Within each, preserve backend
  // order so the user sees the same sequence the solver would emit.
  const grouped = useMemo(() => {
    const issues = data?.issues ?? []
    return {
      errors:   issues.filter(i => i.severity === 'error'),
      warnings: issues.filter(i => i.severity === 'warning'),
    }
  }, [data?.issues])

  const preflightOk = data && data.errors === 0 && data.warnings === 0

  // The open 3D site's layout findings (visual-layers plan 3 S2), published
  // by the site view: advisory, with the same deep link as the preflight
  // rows. Absent until a site view has been opened this session.
  const layoutSite = usePlacementFindings(s => s.site)
  const placementOnly = usePlacementFindings(s => s.findings)
  const nativeFindings = usePlacementFindings(s => s.native)
  const layoutFindings = useMemo(() => [...placementOnly, ...nativeFindings], [placementOnly, nativeFindings])
  // The map's topology check (visual-layers plan 2 M5): the model against
  // the map's routes and the sites' boundaries, computed here from the
  // shared queries and sidecar stores — no map needs to be open.
  const topologyFindings = useTopologyFindings(currentProject)

  // The grid-readiness scorecard (DC 02): shown only when the project has a
  // saved network to read; a failed read leaves the panel as it was.
  const { data: gridReadiness } = useGridReadiness()
  // "Readiness › Grid readiness ›" asks for the group: scroll to it once mounted.
  const gridRequest = useUIStore(s => s.gridReadinessRequest)
  useEffect(() => {
    if (!gridRequest || !gridReadiness) return
    document.querySelector('[data-testid="grid-readiness-group"]')?.scrollIntoView({ block: 'start' })
    useUIStore.getState().clearGridReadinessRequest()
  }, [gridRequest, gridReadiness])

  // Open the offending asset's edit form beside this list (J9). Issues stays
  // open, App.tsx mounts the Properties panel next to it for the selected
  // component, and the finding clears here as soon as the write lands (the
  // writes invalidate the preflight and the flow).
  const jumpTo = (type: string, name: string) => {
    setSelectedComponent({ type, name })
    setHighlightedComponent({ type, name })
    openRightPanel()
  }

  // The findings by flow section, in flow order. A finding is filed where the
  // flow files the same check (code + entity); one the flow does not list is
  // filed by its component class, else under "Other checks" so none is lost.
  const { flow } = useProjectFlow()
  const bySection = useMemo(() => {
    const filed = new Map<string, FlowSectionId>()
    for (const sec of flow?.sections ?? []) {
      for (const it of sec.items) filed.set(`${it.code}|${it.target.entity ?? ''}`, sec.section)
    }
    const groups = new Map<FlowSectionId | 'other', ValidationIssue[]>()
    const reported = new Set<string>()
    for (const issue of [...grouped.errors, ...grouped.warnings]) {
      reported.add(`${issue.code}|${issue.name ?? ''}`)
      const key = filed.get(`${issue.code}|${issue.name ?? ''}`)
        ?? sectionForComponent(issue.component_class) ?? 'other'
      groups.set(key, [...(groups.get(key) ?? []), issue])
    }
    // template-e2e 09: the open items only the flow lists (no preflight check
    // reports them; e.g. a missing site location) are filed under their
    // section too, so the rows here are the ones the sidebar badge counts.
    // Assumed values have their own group below.
    const flowOnly = new Map<FlowSectionId, FlowItem[]>()
    for (const sec of flow?.sections ?? []) {
      if (sec.state === null) continue
      // Validation items mirror the preflight above, which stays the live source for them.
      const extra = sec.items.filter(it => isOpenItem(it) && !isAssumedItem(it)
        && it.source !== 'validation' && !reported.has(`${it.code}|${it.target.entity ?? ''}`))
      if (extra.length) flowOnly.set(sec.section, extra)
    }
    const order: Array<FlowSectionId | 'other'> = [...FLOW_SECTIONS, 'other']
    return order.filter(k => groups.has(k) || (k !== 'other' && flowOnly.has(k))).map(k => ({
      key: k, issues: groups.get(k) ?? [],
      flowItems: k === 'other' ? [] : (flowOnly.get(k) ?? []),
    }))
  }, [flow, grouped])
  const flowOnlyTotal = bySection.reduce((n, g) => n + g.flowItems.length, 0)
  const allOk = preflightOk && flowOnlyTotal === 0
  const total = (data?.issues?.length ?? 0) + flowOnlyTotal

  // template-e2e 09: the assumed values Guided lists on each section's
  // Assumptions card, by flow section, through the same card and words, so
  // Expert never shows less than Guided (EXPERT-GUIDED-1). In-scope sections
  // only, as the sidebar badge counts them.
  const assumedBySection = useMemo(() => (flow?.sections ?? [])
    .filter(sec => sec.state !== null)
    .map(sec => ({ key: sec.section, items: sec.items.filter(isOpenItem).filter(isAssumedItem) }))
    .filter(g => g.items.length > 0), [flow])
  const assumedTotal = assumedBySection.reduce((n, g) => n + g.items.length, 0)

  return (
    <div className="flex flex-col h-full">
      <PageBody>
        {/* Last-solve failure banner — the actionable "why it failed + what to
            try" card. Sits above preflight: preflight is pre-solve, this is
            post-solve. Dismissible; also auto-cleared on the next run. */}
        {lastFailure && (
          <div className="rounded-lg border-l-4 border-danger bg-danger/5 px-4 py-3">
            <div className="flex items-start gap-2.5">
              <XCircle className="text-danger shrink-0 mt-0.5" size={18} />
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-[13px] font-semibold text-text">{lastFailure.title}</span>
                  <span className="text-[9px] font-mono uppercase tracking-wide text-danger/80 bg-danger/10 rounded px-1.5 py-0.5">
                    {lastFailure.category}
                  </span>
                </div>
                <div className="mt-1.5 flex items-start gap-1.5 text-[11.5px] text-ink-700 leading-relaxed">
                  <Lightbulb size={13} className="text-warn shrink-0 mt-0.5" />
                  <span>{lastFailure.hint}</span>
                </div>
                {lastFailure.constraint_hints?.map(h => (
                  <div key={h.constraint + h.text} data-testid="failure-constraint-hint"
                    className="mt-1.5 text-[11.5px] text-ink-700 leading-relaxed">
                    <span className="font-semibold text-text">{h.constraint}</span>: {h.text}
                    {h.setting === 'offgrid' && (
                      <button type="button" onClick={openOffGridConstraints}
                        className="ml-1.5 inline-flex items-center gap-0.5 text-link underline underline-offset-2">
                        Open Off-grid constraints <ArrowRight size={11} />
                      </button>
                    )}
                    {h.setting === 'reserve' && (
                      <button type="button" onClick={openOperatingReserve}
                        className="ml-1.5 inline-flex items-center gap-0.5 text-link underline underline-offset-2">
                        Open Operating reserve <ArrowRight size={11} />
                      </button>
                    )}
                    {h.setting === 'goal' && (
                      <button type="button" data-testid="failure-constraint-hint-goal" onClick={openCfeTarget}
                        className="ml-1.5 inline-flex items-center gap-0.5 text-link underline underline-offset-2">
                        {CFE_TARGET_LABEL} <ArrowRight size={11} />
                      </button>
                    )}
                  </div>
                ))}
                {/* The CO₂ limit's refusal (DC review 02): a first solve that fails has no
                    results for the strip or the card to show it in (UX 30, blocker 1). */}
                <div className="mt-2 empty:hidden">
                  <Co2LimitRefusal mode={uiMode === 'guided' ? 'guided' : 'expert'} />
                </div>
                {lastFailure.detail && (
                  <div className="mt-2 text-[10px] font-mono text-muted break-all">
                    {/* The app's own check stopped this one, not the solver (E1-22). */}
                    {lastFailure.category === 'limits_per_period_broken'
                      ? lastFailure.detail.replace(/^limits_per_period_broken: /, '')
                      : `solver: ${lastFailure.detail}`}
                  </div>
                )}
              </div>
              <button
                onClick={() => setLastFailure(null)}
                title="Dismiss"
                className="shrink-0 p-1 rounded text-muted hover:text-text hover:bg-bg-2 transition-colors"
              >
                <X size={14} />
              </button>
            </div>
          </div>
        )}

        {/* Every PageSection here is shrink-0: a flex child with overflow-hidden
            otherwise shrinks to fit, squashing the lists instead of letting
            PageBody scroll (seen once Assumptions joined the panel). */}
        {/* StatCard strip — Errors leads as the accent metric. */}
        <RowGrid cols={2}>
          <StatCard
            accent
            eyebrow="Errors"
            value={data ? data.errors : '—'}
            sub="Blocking — solver will not start"
            deltaState={data && data.errors > 0 ? 'err' : undefined}
            delta={data && data.errors > 0 ? 'Fix to run' : data ? 'Clear' : undefined}
          />
          <StatCard
            eyebrow="Warnings"
            value={data ? data.warnings : '—'}
            sub="Advisable to fix"
            deltaState={data && data.warnings > 0 ? 'warn' : undefined}
            delta={data && data.warnings > 0 ? 'Review' : data ? 'Clear' : undefined}
          />
        </RowGrid>

        <PageSection
          className="shrink-0"
          title="Findings"
          count={total}
          hint="Live preflight (the gate Run LOPF uses) and the project's other open items"
          right={
            <div className="flex items-center gap-2">
              {/* Warnings do not block the run: the Run is here too, not only in the all-clear. */}
              {!allOk && data && data.errors === 0 && <RunFromReadiness testId="issues-run-with-warnings" />}
              <Btn onClick={revalidate} disabled={isRevalidating || isFetching}>
                <RefreshCw size={11} className={isRevalidating || isFetching ? 'animate-spin' : ''} />
                Revalidate
              </Btn>
            </div>
          }
          bodyClassName=""
        >
          {isError ? (
            // ADR-0001: a failed fetch is NOT "no issues found" — that would
            // silently present "we could not check" with the same confidence
            // as a genuine clean result. Revalidate (in the section header)
            // is this panel's retry affordance.
            <div className="flex flex-col items-center justify-center px-8 py-12 gap-2 text-center">
              <AlertCircle className="text-muted" size={28} />
              <span className="text-sm font-medium text-text">Could not run the validation check</span>
              <span className="text-xs text-muted max-w-sm">
                {error instanceof Error ? error.message : 'The preflight request failed.'}
                {' '}Press Revalidate to try again.
              </span>
            </div>
          ) : data?.deferred ? (
            // Solver worker still active — backend declined to run the
            // validator on the transient LP state. Two flavours:
            //   * regular: just wait (animated spinner)
            //   * stuck: user already aborted but HiGHS won't yield — only
            //            a backend restart fixes it (danger banner + steps)
            data.deferred_stuck ? (
              <div className="flex flex-col items-start gap-3 px-6 py-6 border-l-4 border-danger bg-danger/5">
                <div className="flex items-center gap-2">
                  <AlertCircle className="text-danger" size={20} />
                  <span className="text-sm font-semibold text-text">Solver stuck after Abort</span>
                </div>
                <span className="text-xs text-muted max-w-xl">
                  {data.deferred_reason ?? 'Solver was aborted but is still running in native solver code. The PyPSA lock will not release on its own.'}
                </span>
                <div className="text-[11px] text-text">
                  <span className="font-semibold">To recover, the backend server needs a restart:</span>
                  <ol className="list-decimal pl-5 mt-1 space-y-0.5 text-muted">
                    <li>Your work is safe — a snapshot was saved to disk just before the run started.</li>
                    <li>Restart the backend, then reload your project from the file picker to pick that snapshot back up.</li>
                    <li>
                      If someone set this up for you, ask them to restart it. If you started it yourself, stop the
                      server window and run:
                      <code className="block mt-1 px-1.5 py-1 bg-bg-2 rounded break-all">pixi run python -m uvicorn main:app --host 127.0.0.1 --port 8000 --app-dir pypsa-gui/backend</code>
                    </li>
                  </ol>
                </div>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center px-8 py-12 gap-2 text-center">
                <RefreshCw className="text-accent animate-spin" size={24} />
                <span className="text-sm font-medium text-text">Validation deferred</span>
                <span className="text-xs text-muted max-w-md">
                  {data.deferred_reason ?? 'Solver worker still active — validation will resume once the LP transforms are reverted.'}
                </span>
              </div>
            )
          ) : allOk ? (
            <div className="flex flex-col items-center justify-center px-8 py-12 gap-2 text-center">
              <CheckCircle2 className="text-success" size={28} />
              <span className="text-sm font-medium text-text">All checks passed</span>
              <span className="text-xs text-muted max-w-sm">
                The model is ready to run. The solver may still hit numerical issues during the actual solve.
              </span>
              <RunFromReadiness testId="issues-run" />
            </div>
          ) : !data ? (
            <div className="px-4 py-10 text-center text-[11.5px] text-muted">Loading validation…</div>
          ) : (
            <div className="flex flex-col">
              {bySection.map(g => (
                <div key={g.key} data-testid={`issues-section-${g.key}`}>
                  <SectionGroupHeader id={g.key} count={g.issues.length + g.flowItems.length} />
                  {g.issues.map((issue, i) => (
                    <IssueRow key={`${issue.severity}-${i}-${issue.code}-${issue.name}`} issue={issue}
                      onJumpTo={jumpTo} carriers={carriers} />
                  ))}
                  {g.flowItems.map((it, i) => (
                    <FlowItemRow key={`flow-${it.code}-${it.target.entity ?? ''}-${i}`} item={it} />
                  ))}
                </div>
              ))}
            </div>
          )}
          {/* Out-of-scope flow items: collapsed, last, in no count (W4a). */}
          <NotInScopeGroup />
        </PageSection>

        <IntegratedRunCard />

        {assumedTotal > 0 && (
          <PageSection
            className="shrink-0"
            title="Assumptions"
            count={assumedTotal}
            hint="Values the run uses until you confirm or change them"
            bodyClassName=""
          >
            <div className="flex flex-col pb-3" data-testid="issues-assumptions">
              {assumedBySection.map(g => (
                <div key={g.key} data-testid={`issues-assumptions-${g.key}`}>
                  <SectionGroupHeader id={g.key} count={g.items.length} />
                  <div className="px-4"><AssumptionsCard items={g.items} /></div>
                </div>
              ))}
            </div>
          </PageSection>
        )}

        {layoutSite && layoutFindings.length > 0 && (
          <PageSection
            className="shrink-0"
            title="Site layout"
            count={layoutFindings.length}
            hint={`${layoutSite.name} · from the 3D site view; advisory, nothing blocks a save`}
            bodyClassName=""
          >
            <div className="flex flex-col" data-testid="site-layout-group">
              {layoutFindings.map((f, i) => (
                <LayoutFindingRow key={`${f.key}-${f.kind}-${f.other ?? ''}-${i}`} finding={f} onJumpTo={jumpTo} />
              ))}
            </div>
          </PageSection>
        )}

        {topologyFindings.length > 0 && (
          <PageSection
            className="shrink-0"
            title="Topology check"
            count={topologyFindings.length}
            hint="The model against the map's routes and site boundaries; advisory, nothing blocks a run"
            bodyClassName=""
          >
            <div className="flex flex-col" data-testid="topology-check-group">
              {topologyFindings.map((f, i) => (
                <TopologyFindingRow key={`${f.component.type}:${f.component.name}-${f.kind}-${f.other ?? ''}-${i}`} finding={f} onJumpTo={jumpTo} />
              ))}
            </div>
          </PageSection>
        )}
        {gridReadiness && (
          <PageSection
            className="shrink-0"
            title="Grid readiness"
            hint="Screening against the connection limits and the grid code"
            bodyClassName=""
          >
            <div data-testid="grid-readiness-group">
              <GridReadinessScorecard data={gridReadiness} mode="expert"
                onJump={(type, name) => jumpTo(COMPONENT_TYPE_MAP[type] ?? type, name)} />
              <EnergizationTimeline />
            </div>
          </PageSection>
        )}
      </PageBody>
    </div>
  )
}

const LAYOUT_FINDING_TITLES: Record<FindingKind | NativeFindingKind, string> = {
  overlapsBuilding: 'Overlaps a building',
  offRoof: 'Off its roof',
  notRoofEligible: 'Not for a roof',
  noRule: 'No placement rule checked',
  outsideBoundary: 'Outside the site boundary',
  overlap: 'Overlaps another asset',
  keepOut: 'Inside a keep-out distance',
  clearance: 'Short of its clearance',
  notBetweenBuses: 'Not between its two buses',
  notFacingFar: 'Not facing its far bus',
}

// One layout finding: the message the check wrote for the user, and the
// same View deep link the preflight rows offer (setSelectedComponent via
// jumpTo). `warn` findings wear the warning tile, `info` a quiet one.
function LayoutFindingRow({ finding, onJumpTo }: { finding: PlacementFinding | NativeFinding; onJumpTo: (type: string, name: string) => void }) {
  const { type, name } = componentOfKey(finding.key)
  const warn = finding.severity === 'warn'
  const Icon = warn ? AlertTriangle : Info
  return (
    <div className="flex items-start gap-3 px-4 py-3 border-t border-border first:border-t-0 hover:bg-bg-2 transition-colors">
      <span className={`mt-0.5 shrink-0 w-6 h-6 grid place-items-center rounded-md border ${warn ? 'bg-warn/10 text-warn border-warn/20' : 'bg-bg-2 text-muted border-border'}`}>
        <Icon size={13} />
      </span>
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2 mb-0.5 min-w-0">
          <span className="text-[12px] font-semibold text-text" data-testid="issue-title">{LAYOUT_FINDING_TITLES[finding.kind]}</span>
          <span className="text-[10px] text-muted truncate">{type} <span className="font-mono text-ink-700">{name}</span></span>
        </div>
        <div className="text-[11.5px] text-ink-700 leading-relaxed whitespace-pre-wrap">{finding.message}</div>
      </div>
      {type && COMPONENT_TYPE_MAP[type] && (
        <button
          onClick={() => onJumpTo(COMPONENT_TYPE_MAP[type], name)}
          title={`Open ${type} "${name}" in the editor`}
          className="shrink-0 flex items-center gap-1 self-center rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10 hover:border-accent/50 transition-colors"
        >
          View <ArrowRight size={11} />
        </button>
      )}
    </div>
  )
}

// One topology finding (plan 2 M5): the same tile, title/kind and View deep
// link as a layout finding, over the map's rules instead of the 3D view's.
function TopologyFindingRow({ finding, onJumpTo }: { finding: TopologyFinding; onJumpTo: (type: string, name: string) => void }) {
  const { type, name } = finding.component
  const warn = finding.severity === 'warn'
  const Icon = warn ? AlertTriangle : Info
  return (
    <div className="flex items-start gap-3 px-4 py-3 border-t border-border first:border-t-0 hover:bg-bg-2 transition-colors">
      <span className={`mt-0.5 shrink-0 w-6 h-6 grid place-items-center rounded-md border ${warn ? 'bg-warn/10 text-warn border-warn/20' : 'bg-bg-2 text-muted border-border'}`}>
        <Icon size={13} />
      </span>
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2 mb-0.5 min-w-0">
          <span className="text-[12px] font-semibold text-text" data-testid="issue-title">{TOPOLOGY_FINDING_TITLES[finding.kind]}</span>
          <span className="text-[10px] text-muted truncate">{type} <span className="font-mono text-ink-700">{name}</span></span>
        </div>
        <div className="text-[11.5px] text-ink-700 leading-relaxed whitespace-pre-wrap">{finding.message}</div>
      </div>
      <button
        onClick={() => onJumpTo(COMPONENT_TYPE_MAP[type], name)}
        title={`Open ${type} "${name}" in the editor`}
        className="shrink-0 flex items-center gap-1 self-center rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10 hover:border-accent/50 transition-colors"
      >
        View <ArrowRight size={11} />
      </button>
    </div>
  )
}

// An open item only the flow lists, in the words Guided's section shows it,
// opening its field in Expert.
function FlowItemRow({ item }: { item: FlowItem }) {
  const words = useFieldWord()
  const field = fieldWords(item.target, words, item.message)
  const tone = item.severity === 'error' ? 'text-danger' : 'text-warn'
  const Icon = item.severity === 'error' ? XCircle : AlertTriangle
  return (
    <div data-testid="issues-flow-item" data-severity={item.severity}
      className="flex items-start gap-2 px-4 py-1.5 text-[11.5px] text-text">
      <Icon size={13} className={`mt-0.5 shrink-0 ${tone}`} />
      <span className="flex-1">
        {item.message}
        {field && <span className="text-muted"> ({field})</span>}
      </span>
      <button type="button" data-testid="issues-flow-item-open" onClick={() => openFlowTarget(item.target)}
        title={`Open ${field ?? 'this field'}`}
        className="shrink-0 text-[11px] text-link underline underline-offset-2">
        Open ›
      </button>
    </div>
  )
}

// One flow section's header over its findings: the number, the name and the
// state dot the sidebar and the Guided rail show for it.
function SectionGroupHeader({ id, count }: { id: FlowSectionId | 'other'; count: number }) {
  const { section } = useProjectFlow()
  const label = id === 'other' ? 'Other checks' : sectionMeta(id).label
  return (
    <div className="flex items-center gap-1.5 px-4 pt-3 pb-1.5 text-[9px] font-bold uppercase tracking-[0.14em] text-ink-600">
      {id !== 'other' && <span className="font-mono text-ink-400">{sectionMeta(id).number}</span>}
      {label} <span className="text-muted font-mono">({count})</span>
      {id !== 'other' && id !== 'readiness' && id !== 'results' && (
        <FlowStateDot state={section(id)?.state ?? null} />
      )}
    </div>
  )
}

// Maps the backend's `component_class` (PyPSA's internal Python class name)
// to the UI's component-type string. Both happen to coincide for most
// classes; this is the place to add aliases if they drift.
const COMPONENT_TYPE_MAP: Record<string, string> = {
  Bus: 'Bus',
  Generator: 'Generator',
  Load: 'Load',
  Line: 'Line',
  Link: 'Link',
  StorageUnit: 'StorageUnit',
  Store: 'Store',
  Transformer: 'Transformer',
}

function IssueRow({ issue, onJumpTo, carriers }: {
  issue: ValidationIssue
  onJumpTo: (type: string, name: string) => void
  carriers: Carrier[]
}) {
  const isError = issue.severity === 'error'
  const Icon = isError ? AlertCircle : AlertTriangle
  const hasTarget = !!issue.component_class && !!issue.name &&
                    !!COMPONENT_TYPE_MAP[issue.component_class]
  // carrier_zero_co2's `name` IS the carrier (component_class="Carrier").
  // The message carries a suggested co2_emissions value only when the
  // catalog has an entry for this carrier; parseSuggestedCo2Value returns
  // null otherwise, and the button is intentionally not offered then — there
  // is nothing to pre-fill, and C4 forbids writing anything without a value
  // the user can see before pressing.
  const suggestedCo2 = issue.code === 'carrier_zero_co2'
    ? parseSuggestedCo2Value(issue.message)
    : null

  return (
    <div className="flex items-start gap-3 px-4 py-3 border-t border-border first:border-t-0 hover:bg-bg-2 transition-colors">
      {/* Severity tile — tinted square, mirrors the design's .iss-sev */}
      <span
        className={`mt-0.5 shrink-0 w-6 h-6 grid place-items-center rounded-md border
          ${isError
            ? 'bg-danger/10 text-danger border-danger/20'
            : 'bg-warn/10 text-warn border-warn/20'}`}
      >
        <Icon size={13} />
      </span>
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2 mb-0.5 min-w-0">
          <span className="text-[12px] font-semibold text-text" data-testid="issue-title">
            {issue.title}
          </span>
          {issue.component_class && issue.name && (
            <span className="text-[10px] text-muted truncate">
              {issue.component_class} <span className="font-mono text-ink-700">{issue.name}</span>
            </span>
          )}
          {/* The engine code stays for support and search, but no longer leads. */}
          <span className="ml-auto shrink-0 text-[9.5px] font-mono text-ink-400" title="Issue code">
            {issue.code}
          </span>
        </div>
        <div className="text-[11.5px] text-ink-700 leading-relaxed whitespace-pre-wrap">
          {issue.message}
        </div>
      </div>
      {hasTarget && (
        <button
          onClick={() => onJumpTo(COMPONENT_TYPE_MAP[issue.component_class], issue.name)}
          title={`Open ${issue.component_class} "${issue.name}" in the editor`}
          className="shrink-0 flex items-center gap-1 self-center rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10 hover:border-accent/50 transition-colors"
        >
          View <ArrowRight size={11} />
        </button>
      )}
      {suggestedCo2 != null && (
        <FixCarrierZeroCo2Button carrierName={issue.name} suggested={suggestedCo2} carriers={carriers} />
      )}
      {issue.code === 'battery_wear_counted_twice' && <ClearBatteryRunningCostButton name={issue.name} />}
    </div>
  )
}

// One-click fix for a `carrier_zero_co2` warning (C4 — offer, never rewrite:
// nothing here runs until the user presses this button). Reads the current
// carrier row from the query cache and spreads it before overriding
// co2_emissions — the backend's `_update_component` does remove + add, so a
// partial PUT would reset color/nice_name/unit to their Pydantic defaults.
// Same trap `updateBusPosMut` documents in MapCanvas.tsx.
function FixCarrierZeroCo2Button({ carrierName, suggested, carriers }: {
  carrierName: string
  suggested: number
  carriers: Carrier[]
}) {
  const qc = useQueryClient()
  const fixMut = useMutation({
    mutationFn: async () => {
      const current = carriers.find(c => c.name === carrierName)
      if (!current) {
        throw new Error(`Carrier “${carrierName}” not loaded yet — try again.`)
      }
      await networkApi.updateCarrier(carrierName, { ...current, co2_emissions: suggested })
    },
    onSuccess: () => {
      const project = useUIStore.getState().currentProject
      qc.invalidateQueries({ queryKey: nk(project, 'carriers') })
      qc.invalidateQueries({ queryKey: nk(project, 'undoInfo') })
      // Every result endpoint that groups by carrier reads this table —
      // invalidate so Results/Emissions reflects the new intensity without
      // a manual refresh.
      qc.invalidateQueries({ queryKey: nk(project, 'results') })
      // The warning is condition-driven, not dismissed — invalidating
      // preflight lets the panel confirm the fix actually cleared it
      // (rather than the user having to wait for the 15 s poll).
      qc.invalidateQueries({ queryKey: nk(project, 'preflight') })
      toast.success(`${carrierName} set to ${suggested} tCO₂/MWh`)
    },
    onError: (e: Error) => toast.error(e.message || `Could not update “${carrierName}”.`),
  })

  return (
    <button
      onClick={() => fixMut.mutate()}
      disabled={fixMut.isPending}
      title={`Set the CO₂ emissions of “${carrierName}” to the catalog value`}
      className="shrink-0 flex items-center gap-1 self-center rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10 hover:border-accent/50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
    >
      <Wrench size={11} />
      Set {carrierName} to {suggested} tCO₂/MWh
    </button>
  )
}

// The wear of a battery's cells is charged by the sizing, so an older running cost for it counts twice
// (owner decision WEAR-OLD-1). Offered, never done unasked; the edit is one undo step.
function ClearBatteryRunningCostButton({ name }: { name: string }) {
  const qc = useQueryClient()
  const fix = useMutation({
    mutationFn: () => networkApi.bulkUpdate({ component_class: 'StorageUnit', names: [name], updates: { marginal_cost: 0 } }),
    onSuccess: () => {
      const project = useUIStore.getState().currentProject
      for (const key of ['storage_units', 'undoInfo', 'results', 'preflight']) qc.invalidateQueries({ queryKey: nk(project, key) })
      toast.success(`Running cost of “${name}” set to 0. Undo (Ctrl+Z) brings it back. Solve again to see the effect.`)
    },
    onError: (e: Error) => toast.error(e.message || `Could not change “${name}”.`),
  })
  return (
    <button
      type="button"
      onClick={() => fix.mutate()}
      disabled={fix.isPending}
      className="shrink-0 flex items-center gap-1 self-center rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10 hover:border-accent/50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
    >
      <Wrench size={11} />
      Set running cost to 0
    </button>
  )
}
