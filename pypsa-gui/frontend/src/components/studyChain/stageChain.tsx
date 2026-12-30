// What the study chain's two views share (DC 37 PR1): the stage records, the assumed counts, whether a
// stage's Results tab holds its result, and the words for a stage's state. Guided's stepper and Expert's
// workspace both read this, so neither forks the other's status, readiness or opener rules.
import { useEffect, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useInScope } from '../flowScope/useFlowScope'
import { StatePill, type NonValueState } from '../ResultState'
import { useUIStore } from '../../store/uiStore'
import { useResultsStatus } from '../../hooks/useResultsStatus'
import { useHubStudy } from '../../pages/hubDesign/useHubData'
import { studyHasResults } from '../../pages/hubDesign/flow'
import { campusApi } from '../../api/campusElectrical'
import { controlFindings } from '../../pages/hubDesign/ControlChapter'
import { GFM_KEY } from '../../pages/CampusIslandGfmSection'
import { ISLAND_REPORT_KEY } from '../../pages/CampusIslandSection'
import { CONTROL_STRATEGY_KEY } from '../../pages/controlStrategyWords'
import type { FlowItem, FlowSectionId, ProjectFlow } from '../../api/flow'
import { isOpenItem } from '../../utils/flowItems'
import { isAssumedItem } from '../../pages/hubDesign/AssumptionsCard'
import { busyRetry } from '../BusyRead'
import { studyChainApi, studyAssumptionsKey, studyStagesApi, studyStagesKey, type AssumptionRow, type StageRow } from '../../api/studyChain'

export type Mode = 'guided' | 'expert'

/** Not a Results tab: the marker for the Control chapter's card (`hub-chapter-control`). */
export const CONTROL_CHAPTER = 'control-chapter'

/** The Results tab that shows each stage's result, per mode. A stage not listed has no link: the
 *  inputs and the time base are read in their own sections, so they show their state only. In
 *  Guided the dynamics result is the Control chapter's (the island view); Expert's is Grid-forming. */
export const STAGE_VIEW: Record<Mode, Record<string, { tab: string, label: string }>> = {
  guided: {
    load: { tab: 'loadshape', label: 'Load shape' },
    ram: { tab: 'adequacy', label: 'Reliability study' },
    planning: { tab: 'capex', label: 'Capacity expansion' },
    dispatch: { tab: 'dispatch', label: 'Dispatch' },
    // Guided's dynamics result is the Control chapter on this page: scrolled to in place (CONTROL_CHAPTER).
    dynamics: { tab: CONTROL_CHAPTER, label: 'Control' },
    report: { tab: 'reports', label: 'Reports' },
  },
  expert: {
    load: { tab: 'loadshape', label: 'Load shape' },
    ram: { tab: 'adequacy', label: 'Reliability study' },
    planning: { tab: 'capex', label: 'Capacity expansion' },
    dispatch: { tab: 'dispatch', label: 'Dispatch' },
    dynamics: { tab: 'grid_forming', label: 'Grid-forming' },
    report: { tab: 'reports', label: 'Reports' },
  },
}

/** Where the study basis is set, as each mode titles it. */
export const BASIS_HOME: Record<Mode, string> = { guided: 'Goal', expert: 'Scenarios & optimisation' }

const PILL: Partial<Record<StageRow['status'], NonValueState>> = {
  not_run: 'not_run', running: 'running', out_of_date: 'stale', unreadable: 'read_failed',
}

/** How often a chain with a running stage is read again. */
const RUNNING_REFETCH_MS = 3000

/** The one sentence for a stage whose stored record cannot be read (never the backend's clause). */
export const UNREADABLE_SENTENCE = 'Its stored result could not be read.'

/** The line for a Done stage whose result this project's Results tab does not hold (owner decision
 *  17D-COPY-2: neutral, no claim about why, since nothing marks a project as a copy). `at` is the stage's run time. */
export function resultElsewhereWords(at: string | null | undefined): string {
  const day = at && /^\d{4}-\d{2}-\d{2}/.test(at) ? at.slice(0, 10) : null
  return `${day ? `Ran ${day}.` : 'Ran earlier.'} Its result is not in this project's Results.`
}

/** The setting a study read, as its page names it (the report says the same: `_SETTING_WORDS`). */
const SETTING_WORDS: Record<string, string> = {
  'study_settings:island': 'the island settings have changed',
  'study_settings:frequency_cuts': 'the frequency cuts have changed',
  'study_settings:frequency': "the site's grid frequency has changed",
  'study_settings:connection_limits': 'the connection limits have changed',
  'study_settings:site': "the project's site data has changed",
}

/** One cause of "out of date" as a clause; `label` names a stage. */
export function becauseWords(code: string, label: (stage: string) => string): string {
  if (code === 'network') return 'the network changed since it ran'
  if (code === 'solve_rules') return 'the app now solves this project more accurately'
  if (code.startsWith('ledger:')) return 'an assumption it read has changed'
  if (code.startsWith('basis:')) return 'a study-basis criterion it judged has changed'
  if (code === 'load_run') return 'the load, its settings, the ramp limit or the battery has changed'
  if (code === 'load_run_gone') return 'the load profile is not in this copy of the project'
  if (code === 'sizes') return 'the unit sizes differ from the ones the study used'
  if (code.startsWith('study_settings')) return SETTING_WORDS[code] ?? 'a reliability setting has changed'
  if (code === 'study_rules') return 'an app update changed the reliability calculation'
  if (code === 'all_periods') return 'its availability was not worked out for each investment period'
  if (code === 'connection_schedule') return 'an app update corrected the availability, which left out the connection schedule. Run the RAM stage again'
  if (code === 'branch_limits') return 'an app update corrected how the reliability diagram counts a limited connection or feeder. Run the RAM stage again'
  const m = /^upstream:([^:]+):(.+)$/.exec(code)
  if (m?.[2] === 'not_applicable') return `it ran before the app could tell that “${label(m[1])}” does not apply here`
  if (m) return m[2] === 'changed' ? `${label(m[1])} ran again` : `${label(m[1])} is not up to date`
  return 'an input it read has changed'
}

/** An upstream code that names a stage still out of date (not one that was merely run again or does not apply). */
function waitingOn(code: string): string | null {
  const m = /^upstream:([^:]+):(.+)$/.exec(code)
  return m && m[2] !== 'changed' && m[2] !== 'not_applicable' ? m[1] : null
}

const NEW_ROW = 'ledger_new:'
/** The assumptions added since the stage ran, by name: the first three and how many more. */
function addedWords(names: string[]): string[] {
  if (names.length === 0) return []
  if (names.length === 1) return [`the assumption “${names[0]}” was added after it ran`]
  const more = names.length - 3
  const shown = names.slice(0, 3).map(n => `“${n}”`)
  const list = more > 0 ? `${shown.join(', ')} and ${more} more` : `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}`
  return [`these assumptions were added after it ran: ${list}`]
}

/** The cause line and, when upstream stages are out of date, the "Waiting on" line. */
export function outOfDateLines(row: StageRow, label: (s: string) => string): string[] {
  const added = row.stale_because.filter(c => c.startsWith(NEW_ROW)).map(c => c.slice(NEW_ROW.length))
  const known = row.stale_because.filter(c => waitingOn(c) === null && !c.startsWith(NEW_ROW))
  const causes = [...new Set(known.map(c => becauseWords(c, label))), ...addedWords(added)]
  const waiting = [...new Set(row.stale_because.map(waitingOn).filter((x): x is string => x !== null).map(label))]
  const lines: string[] = causes.map(c => `${c[0].toUpperCase()}${c.slice(1)}.`)
  if (waiting.length) lines.push(`Waiting on: ${waiting.join(', ')}.`)
  if (row.next_run?.text) lines.push(`${lines.pop() ?? ''} ${row.next_run.text}`.trim())
  return lines
}

/** The flow sections whose open items belong to a stage's card (the inputs the stage reads). A stage
 *  with none of its own (its chain row is the pill) lists nothing. */
export const STAGE_FLOW_SECTIONS: Record<string, FlowSectionId[]> = {
  inputs: ['project', 'carriers', 'connection', 'assets', 'commercial'],
  load: ['loads'],
  time_base: ['profiles', 'scenarios'],
}

const openOf = (sections: ProjectFlow['sections']): FlowItem[] =>
  sections.flatMap(s => s.items).filter(i => isOpenItem(i) && !isAssumedItem(i) && i.source !== 'study_chain')

/** The open to-do and to-check items of a stage, the ones Guided's section view lists: assumed defaults
 *  are the "Assumed" chip's and the chain's own rows the pill's, so neither repeats. */
export function stageOpenItems(stage: string, flow: ProjectFlow | null): FlowItem[] {
  const ids = STAGE_FLOW_SECTIONS[stage] ?? []
  return openOf((flow?.sections ?? []).filter(s => ids.includes(s.section)))
}

/** Open items of a stateful section no stage lists, so nothing Guided shows is lost in Expert. */
export function otherOpenItems(flow: ProjectFlow | null): FlowItem[] {
  const mapped = new Set(Object.values(STAGE_FLOW_SECTIONS).flat())
  return openOf((flow?.sections ?? []).filter(s => s.state !== null && !mapped.has(s.section)))
}

/** The reasons the backend writes for a failed attempt, in words. */
export const FAILED_REASON_WORDS: Record<string, string> = {
  'stopped': 'the run was stopped',
  'internal error': 'the run hit an internal error',
  'solver error': 'the solver reported an error',
  'no data': 'there was no data to run on',
}

/** A failed attempt's reason as a sentence; a phrase the backend wrote stays, a bare code never shows. */
export function failedWords(reason: string): string {
  const r = reason.trim()
  const known = FAILED_REASON_WORDS[r.toLowerCase()]
  if (known) return `Failed: ${known}.`
  if (/\s/.test(r) && !/[_:]/.test(r)) return `Failed: ${r}${/[.!?]$/.test(r) ? '' : '.'}`
  return 'Failed: the run did not finish.'
}

/** Whether the app has no way yet to mark this stage as done on this project. The study itself may have run. */
export const untracked = (row: StageRow) => row.status === 'not_run' && !!row.marking && row.marking.where !== 'here'

export const RUN_AGAIN = 'Run the optimisation again'

/** The rows shown, and the ones behind "N more steps": the untracked ones, while a single step is tracked. */
export function foldStages(rows: StageRow[]): { shown: StageRow[], folded: StageRow[] } {
  const tracked = rows.filter(r => !untracked(r))
  return tracked.filter(r => r.status !== 'not_applicable').length === 1 ? { shown: tracked, folded: rows.filter(untracked) } : { shown: rows, folded: [] }
}

export const UNTRACKED_SENTENCE =
  'The app does not track these steps yet, so they stay open here even when you have run them on their own pages.'

/** Why the untracked steps stay open, once for all of them; nothing without one. */
export function UntrackedLine({ rows }: { rows: StageRow[] }) {
  return rows.some(untracked)
    ? <p className="mt-1 text-[11px] text-muted" data-testid="study-chain-untracked">{UNTRACKED_SENTENCE}</p> : null
}

/** The untracked steps behind one closed line, with why they stay open. */
export function MoreSteps({ count, children }: { count: number, children: ReactNode }) {
  if (count === 0) return null
  return (
    <details data-testid="study-chain-more">
      <summary className="cursor-pointer text-[11px] text-muted">
        {count} more steps, not tracked yet
      </summary>
      <div className="mt-1 flex flex-col gap-1">{children}</div>
    </details>
  )
}

/** `record.settled` on the server: the stage holds up no stage after it. */
const settled = (r: StageRow) => r.status === 'done' || r.status === 'skipped' || r.status === 'not_applicable'

/** The first stage still to do: the one the stepper points at as "Next". Skipped and "Does not apply" count as settled, and
 *  a stage the app cannot finish yet is not the user's next step. */
export function nextStage(rows: StageRow[]): string | null {
  return rows.find(r => !settled(r) && !untracked(r))?.stage ?? null
}

/** How many assumptions each stage still stands on. A `check:*` row is the PQ check's, which reads
 *  stale even for a current record, so it never counts here (it stays in the assumptions list). */
export function assumedCounts(rows: AssumptionRow[] | undefined): Record<string, number> {
  const out: Record<string, number> = {}
  for (const r of rows ?? []) {
    if (r.provenance !== 'assumed' || r.key.startsWith('check:')) continue
    out[r.stage] = (out[r.stage] ?? 0) + 1
  }
  return out
}

/** The chip shows only on a stage that has a record (Done or Out of date). */
export function showsAssumed(row: StageRow, counts: Record<string, number>): boolean {
  return (row.status === 'done' || row.status === 'out_of_date') && (counts[row.stage] ?? 0) > 0
}

export function StagePill({ row }: { row: StageRow }) {
  const pill = PILL[row.status]
  if (untracked(row)) return <span className="text-[11px] text-muted whitespace-nowrap">{row.state}</span>
  if (row.status === 'done') {
    const verdict = row.verdict ?? row.record?.verdict
    const short = verdict && verdict.state !== 'reached'
    return <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${short ? 'bg-warn/12 text-warn' : 'bg-success/12 text-success'}`}>{row.state ?? 'Done'}</span>
  }
  if (row.status === 'skipped') return <span className="text-[11px] text-muted">Skipped</span>
  if (row.status === 'not_applicable') return <span className="text-[11px] text-muted whitespace-nowrap">{row.state}</span>
  if (row.status === 'failed' && row.state) {
    return <span className="rounded-full bg-warn/12 px-2 py-0.5 text-[11px] font-semibold text-warn whitespace-nowrap">{row.state}</span>
  }
  if (row.status === 'failed') {
    return <span className="rounded-full bg-danger/12 px-2 py-0.5 text-[11px] font-semibold text-danger whitespace-nowrap">Failed</span>
  }
  return pill ? <StatePill state={pill} /> : null
}

/** The sentence under a stage: why it is out of date, failed or unreadable, what a done one covers, or
 *  what more there is to say about an untracked one. */
export function stageNote(row: StageRow, label: (s: string) => string, mode: Mode): string[] | null {
  if (row.status === 'out_of_date') return outOfDateLines(row, label).length ? outOfDateLines(row, label) : null
  if (row.status === 'failed' && row.covers) return row.covers.split('\n')
  if (row.status === 'failed' && row.attempt?.reason) {
    return [failedWords(row.attempt.reason)]
  }
  if (row.status === 'unreadable') return [UNREADABLE_SENTENCE]
  if ((row.status === 'done' || row.status === 'not_applicable' || row.status === 'not_run') && row.covers) return row.covers.split('\n')
  if (row.status === 'not_run' && row.marking?.line) return [row.marking.lines?.[mode] ?? row.marking.line]
  return null
}

/** The stage records and the facts both views read. `holds(stage)`: whether the stage's Results tab
 *  holds its result (null while that is still loading). */
export function useStageChain() {
  const project = useUIStore(s => s.currentProject)
  const mode: Mode = useUIStore(s => s.uiMode === 'expert' ? 'expert' : 'guided')
  const controlInScope = useInScope('control')
  // A request not yet served must not fire later, when the chapter next mounts.
  useEffect(() => () => useUIStore.getState().requestControlChapter(false), [])
  const { data } = useQuery({
    queryKey: studyStagesKey(project),
    queryFn: () => studyStagesApi.get(project as string),
    enabled: !!project,
    // A running stage ends on the server (done, failed or stopped); nothing else tells this page, so poll
    // while one runs and stop when none does. The same while the project was too busy to say whether a stage applies.
    refetchInterval: q => (q.state.data?.stages.some(r => r.status === 'running' || r.applies === 'unread') ? RUNNING_REFETCH_MS : false),
  })
  const assumptions = useQuery({
    queryKey: studyAssumptionsKey(project),
    queryFn: () => studyChainApi.getAssumptions(project as string),
    enabled: !!project, ...busyRetry(),
  })
  const assumed = assumedCounts(assumptions.data)
  // Whether this project's tab holds the result, read from what the tab reads: the reliability tab
  // the study, the others the project's solve. Unknown while loading: neither link nor line.
  const solve = useResultsStatus(project).data
  const { study, isPending: studyPending } = useHubStudy()
  // Guided's Dynamics opens the Control chapter, which shows the island report or a control proposal.
  const controlReport = useQuery({ queryKey: ISLAND_REPORT_KEY(project ?? ''), retry: false,
    queryFn: () => campusApi.islandReport(project as string), enabled: !!project && mode === 'guided' })
  const controlProposal = useQuery({ queryKey: CONTROL_STRATEGY_KEY(project ?? ''), retry: false,
    queryFn: () => campusApi.controlStrategy(project as string), enabled: !!project })
  // Expert's Dynamics opens the Grid-forming tab, which shows the recommendation and the control proposal.
  const gfm = useQuery({ queryKey: GFM_KEY(project ?? ''), retry: false,
    queryFn: () => campusApi.gfmSettings(project as string), enabled: !!project && mode === 'expert' })
  const proposalHeld = !!controlProposal.data && controlProposal.data.state !== 'not_run'
  const controlLoading = controlReport.isPending || controlProposal.isPending
  const holds = (stage: string): boolean | null => stage === 'ram'
    ? (studyPending ? null : studyHasResults(study))
    : stage === 'dynamics' && mode === 'guided'
      ? (controlLoading ? null : !!controlFindings(controlReport.data)?.costs.some(c => c.checked) || proposalHeld)
    : stage === 'dynamics'
      ? (gfm.isPending || controlProposal.isPending ? null : !!gfm.data?.recommendation || proposalHeld)
    : (solve === undefined ? null : !!solve.condition)
  return { project, mode, controlInScope, data, assumed, assumptionRows: assumptions.data, holds }
}
