// The header of a results group (W10 R1, card-workspaces.md §2.3, §4, §8): the
// card's name, its freshness in ResultState's own words, and the state a failed
// run leaves. A native view shows freshness, never "checked" (integration-
// sensitivities §5.4); "Out of date" is the same pill the strip uses.
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { financeApi } from '../../api/finance'
import { nk } from '../../utils/queryKeys'
import { StatePill, type NonValueState } from '../../components/ResultState'
import type { SimulationStatus } from '../../api/types'
import { useUIStore } from '../../store/uiStore'
import { openSectionInExpert, openSectionInGuided } from '../../layout/flowNavigation'
import type { CardGroup } from './groups'
import { runShort, runWhen } from './runWhen'

/** The group's freshness: from the solve's dispatch freshness (the rail's
 *  `results.freshness` reads the same one). The solve carries no timestamp, so
 *  a current result reads "From the latest run"; a past run on screen reads
 *  "From the run of <start>" instead. */
export function freshnessOf(status: SimulationStatus | undefined): NonValueState | 'fresh' {
  if (!status) return 'not_run'
  if (status.running) return 'running'
  if (status.dispatch === 'stale') return 'stale'
  if (status.dispatch === 'fresh' || (status.dispatch == null && status.objective != null)) return 'fresh'
  return 'not_run'
}

/** The reserved place for H2b's single "Explain these results" entry. R1 adds
 *  no assistant entry; the slot stays empty. */
export const GROUP_HEADER_SLOT = 'results-ghead-slot'

/** A past run on screen (LC-03): the header names that run, never the latest. */
export interface PastRun { runId: string; startedAt: string | null }

export default function GroupHeader({ group, status, outsideScope, pastRun, children }: {
  group: CardGroup
  status: SimulationStatus | undefined
  outsideScope: boolean
  pastRun?: PastRun | null
  children?: ReactNode
}) {
  const fresh = freshnessOf(status)
  const uiMode = useUIStore(st => st.uiMode)
  // Commercial & finance holds one result, the investment case: its pill says
  // whether that ran, not the solve's freshness (issue 22, GK B3 F5). The key
  // is the Investment case view's, so both read one cache.
  const project = useUIStore(st => st.currentProject)
  const icGroup = group.id === 'commercial'
  const icStudy = useQuery({ queryKey: nk(project, 'results', 'investment_case'),
                             queryFn: () => financeApi.getInvestmentCase(), enabled: icGroup && !!project })
  const icReport = useQuery({ queryKey: nk(project, 'results', 'investment_case', 'report'),
                              queryFn: () => financeApi.getReport(), enabled: icGroup && !!project })
  // A first run under way is not "not run": the panel says it is running.
  const icNotRun = icReport.isSuccess && icReport.data == null && icStudy.isSuccess
    && icStudy.data?.status !== 'running'
  // The latest solve's failure says nothing about a past run on screen.
  const failed = !pastRun && !!status && !status.running && !!status.failure
  const pastWhen = pastRun ? runWhen(pastRun.startedAt) : null
  return (
    <div data-testid="results-ghead" data-group={group.id}
      className="shrink-0 border-b border-border bg-bg px-3 py-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
      <h2 className="text-[13px] font-semibold text-text">{group.label}</h2>
      {pastRun ? (
        <span data-testid="results-ghead-freshness" data-freshness="past_run" data-run-id={pastRun.runId}
          title={`Run ${pastRun.runId}`} className="text-[11px] text-muted">
          {pastWhen ? `From the run of ${pastWhen}` : `From past ${runShort(pastRun.runId)}`}
        </span>
      ) : icGroup ? (!outsideScope && icNotRun && (
        <span data-testid="results-ghead-freshness" data-freshness="ic_not_run" className="flex items-center gap-2">
          <StatePill state="not_run" label="Investment case not run yet" />
        </span>
      )) : !outsideScope && group.tabs.length > 0 && !group.fromStudy && (
        <span data-testid="results-ghead-freshness" data-freshness={fresh}
          className="flex items-center gap-2 text-[11px] text-muted">
          {fresh === 'fresh' ? (status?.last_run_note ? 'From the earlier run' : 'From the latest run') : <StatePill state={fresh} />}
        </span>
      )}
      {failed && !outsideScope && (
        <span data-testid="results-ghead-failed" className="text-[11px] text-danger">
          Did not complete: {status!.failure!.title}{status!.failure!.hint ? `. ${status!.failure!.hint}` : ''}
          {' '}
          <button type="button" data-testid="results-ghead-failed-open"
            onClick={() => (uiMode === 'guided' ? openSectionInGuided : openSectionInExpert)('readiness')}
            className="text-link underline underline-offset-2">Open Issues ›</button>
        </span>
      )}
      <span className="flex-1" />
      <div data-testid={GROUP_HEADER_SLOT} className="flex items-center gap-2">{children}</div>
    </div>
  )
}
