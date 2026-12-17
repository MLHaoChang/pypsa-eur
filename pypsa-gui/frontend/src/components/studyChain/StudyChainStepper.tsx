// The study chain's stage stepper at the head of §10 Results (DC COH 17, owner decision DC-COH-D4).
// The eight stages in the record's order, each with its state in ResultState words and, for a stage
// that is out of date, why. A done stage links to its result; the study basis stays where it is set
// and this only points to it. A project without a chain shows nothing.
import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useInScope } from '../flowScope/useFlowScope'
import { StatePill, type NonValueState } from '../ResultState'
import { useUIStore } from '../../store/uiStore'
import { openPowerQuality, openSectionInGuided, openStageInputs, openStudyBasis, showResultsTab, STAGE_INPUT_HOME } from '../../layout/flowNavigation'
import { useResultsStatus } from '../../hooks/useResultsStatus'
import { ISLAND_SOURCE_WORDS } from '../../pages/islandWords'
import { useHubStudy } from '../../pages/hubDesign/useHubData'
import { studyHasResults } from '../../pages/hubDesign/flow'
import { campusApi } from '../../api/campusElectrical'
import { controlFindings } from '../../pages/hubDesign/ControlChapter'
import { GFM_KEY } from '../../pages/CampusIslandGfmSection'
import { ISLAND_REPORT_KEY } from '../../pages/CampusIslandSection'
import { CONTROL_STRATEGY_KEY } from '../../pages/controlStrategyWords'
import { STAGE_CARD_WORDS } from './stageCardWords'
import { studyChainApi, studyAssumptionsKey, studyStagesApi, studyStagesKey, type AssumptionRow, type StageRow } from '../../api/studyChain'

type Mode = 'guided' | 'expert'

/** Not a Results tab: the marker for the Control chapter's card (`hub-chapter-control`). */
export const CONTROL_CHAPTER = 'control-chapter'

/** The Results tab that shows each stage's result, per mode. A stage not listed has no link: the
 *  inputs and the time base are read in their own sections, so they show their state only. In
 *  Guided the dynamics result is the Control chapter's (the island view); Expert's is Grid-forming. */
export const STAGE_VIEW: Record<Mode, Record<string, { tab: string, label: string }>> = {
  guided: {
    load: { tab: 'loadshape', label: 'Load shape' },
    ram: { tab: 'adequacy', label: 'Adequacy' },
    planning: { tab: 'capex', label: 'Capacity expansion' },
    dispatch: { tab: 'dispatch', label: 'Dispatch' },
    // Guided's dynamics result is the Control chapter on this page: scrolled to in place (CONTROL_CHAPTER).
    dynamics: { tab: CONTROL_CHAPTER, label: 'Control' },
    report: { tab: 'reports', label: 'Reports' },
  },
  expert: {
    load: { tab: 'loadshape', label: 'Load shape' },
    ram: { tab: 'adequacy', label: 'Adequacy' },
    planning: { tab: 'capex', label: 'Capacity expansion' },
    dispatch: { tab: 'dispatch', label: 'Dispatch' },
    dynamics: { tab: 'grid_forming', label: 'Grid-forming' },
    report: { tab: 'reports', label: 'Reports' },
  },
}

/** Where the study basis is set, as each mode titles it. */
export const BASIS_HOME: Record<Mode, string> = { guided: 'Goal', expert: 'Scenarios & optimisation' }

const PILL: Partial<Record<StageRow['status'], NonValueState>> = {
  not_run: 'not_run', running: 'running', out_of_date: 'stale', unreadable: 'unavailable',
}

/** The one sentence for a stage whose stored record cannot be read (never the backend's clause). */
export const UNREADABLE_SENTENCE = 'Its stored result could not be read.'

/** The line for a Done stage whose result this project's Results tab does not hold (owner decision
 *  17D-COPY-2: neutral, no claim about why, since nothing marks a project as a copy). `at` is the stage's run time. */
export function resultElsewhereWords(at: string | null | undefined): string {
  const day = at && /^\d{4}-\d{2}-\d{2}/.test(at) ? at.slice(0, 10) : null
  return `${day ? `Ran ${day}.` : 'Ran earlier.'} Its result is not in this project's Results.`
}

/** One cause of "out of date" as a clause; `label` names a stage. */
export function becauseWords(code: string, label: (stage: string) => string): string {
  if (code === 'network') return 'the network changed since it ran'
  if (code.startsWith('ledger:')) return 'an assumption it read has changed'
  if (code.startsWith('basis:')) return 'a study-basis criterion it judged has changed'
  const m = /^upstream:([^:]+):(.+)$/.exec(code)
  if (m) return m[2] === 'changed' ? `${label(m[1])} ran again` : `${label(m[1])} is not up to date`
  return 'an input it read has changed'
}

/** An upstream code that names a stage still out of date (not one that was merely run again). */
function waitingOn(code: string): string | null {
  const m = /^upstream:([^:]+):(.+)$/.exec(code)
  return m && m[2] !== 'changed' ? m[1] : null
}

/** The cause line and, when upstream stages are out of date, the "Waiting on" line. */
export function outOfDateLines(row: StageRow, label: (s: string) => string): string[] {
  const causes = [...new Set(row.stale_because.filter(c => waitingOn(c) === null).map(c => becauseWords(c, label)))]
  const waiting = [...new Set(row.stale_because.map(waitingOn).filter((x): x is string => x !== null).map(label))]
  const lines: string[] = causes.length === 0 ? ['Out of date.']
    : causes.map((c, i) => i === 0 ? `Out of date: ${c}.` : `${c[0].toUpperCase()}${c.slice(1)}.`)
  if (waiting.length) lines.push(`Waiting on: ${waiting.join(', ')}.`)
  return lines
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

/** The first stage still to do: the one the stepper points at as "Next". Skipped counts as settled. */
export function nextStage(rows: StageRow[]): string | null {
  return rows.find(r => r.status !== 'done' && r.status !== 'skipped')?.stage ?? null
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

function StagePill({ row }: { row: StageRow }) {
  const pill = PILL[row.status]
  if (row.status === 'done') {
    return <span className="rounded-full bg-success/12 px-2 py-0.5 text-[11px] font-semibold text-success whitespace-nowrap">Done</span>
  }
  if (row.status === 'skipped') return <span className="text-[11px] text-muted">Skipped</span>
  if (row.status === 'failed') {
    return <span className="rounded-full bg-danger/12 px-2 py-0.5 text-[11px] font-semibold text-danger whitespace-nowrap">Failed</span>
  }
  return pill ? <StatePill state={pill} /> : null
}

/** The sentence under a stage that is out of date, failed or unreadable. */
function stageNote(row: StageRow, label: (s: string) => string): string[] | null {
  if (row.status === 'out_of_date') return outOfDateLines(row, label)
  if (row.status === 'failed' && row.attempt?.reason) {
    return [failedWords(row.attempt.reason)]
  }
  if (row.status === 'unreadable') return [UNREADABLE_SENTENCE]
  return null
}

export default function StudyChainStepper() {
  const project = useUIStore(s => s.currentProject)
  const mode: Mode = useUIStore(s => s.uiMode === 'expert' ? 'expert' : 'guided')
  const controlInScope = useInScope('control')
  // A request not yet served must not fire later, when the chapter next mounts.
  useEffect(() => () => useUIStore.getState().requestControlChapter(false), [])
  const { data } = useQuery({
    queryKey: studyStagesKey(project),
    queryFn: () => studyStagesApi.get(project as string),
    enabled: !!project,
  })
  const assumptions = useQuery({
    queryKey: studyAssumptionsKey(project),
    queryFn: () => studyChainApi.getAssumptions(project as string),
    enabled: !!project, retry: false,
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
      ? (controlLoading ? null : !!controlFindings(controlReport.data) || proposalHeld)
    : stage === 'dynamics'
      ? (gfm.isPending || controlProposal.isPending ? null : !!gfm.data?.recommendation || proposalHeld)
    : (solve === undefined ? null : !!solve.condition)
  if (!data || !data.started || data.stages.length === 0) return null
  const next = nextStage(data.stages)
  const label = (s: string) => data.stages.find(r => r.stage === s)?.label ?? s
  // Expert: the basis block in Solver settings; Guided: the Goal card, in place (its summary).
  const openBasis = () => (mode === 'expert' ? openStudyBasis('Study chain') : openSectionInGuided('scenarios'))
  return (
    <section aria-label="Study chain" data-testid="study-chain-stepper"
      className="rounded border border-border bg-surface px-3 py-2 text-[12px]">
      <h3 className="mb-1 text-[12px] font-semibold">Study chain</h3>
      <ol className="flex flex-col gap-1">
        {data.stages.map((row, i) => {
          const view = STAGE_VIEW[mode][row.stage]
          const note = stageNote(row, label)
          return (
            <li key={row.stage} data-testid={`stage-${row.stage}`} data-status={row.status}
              className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              {/* The label and its pill wrap as one unit. */}
              <span className="inline-flex items-center gap-2 whitespace-nowrap">
                <span className="w-4 text-right text-muted">{i + 1}</span>
                <span className="font-medium">{row.label}</span>
                <StagePill row={row} />
                {row.stage === next && !STAGE_INPUT_HOME[row.stage] && (
                  <span data-testid={`stage-${row.stage}-next`} className="text-[11px] text-muted whitespace-nowrap">Next</span>
                )}
                {showsAssumed(row, assumed) && (
                  <span data-testid={`stage-${row.stage}-assumed`}
                    className="rounded-full bg-warn/12 px-2 py-0.5 text-[11px] text-warn whitespace-nowrap">
                    {ISLAND_SOURCE_WORDS.assumed} · {assumed[row.stage]}
                  </span>
                )}
              </span>
              {note && (
                <span className="basis-full pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-why`}>{note.map(l => <span key={l} className="block">{l}</span>)}</span>
              )}
              {row.status === 'done' && view && holds(row.stage) === false && (
                <span className="basis-full pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-no-result`}>
                  {resultElsewhereWords(row.record?.ran_at)}
                </span>
              )}
              {STAGE_INPUT_HOME[row.stage] && (
                <button type="button" data-testid={`stage-${row.stage}-inputs`}
                  onClick={() => openStageInputs(row.stage)}
                  className="text-link underline underline-offset-2">
                  {row.stage === next ? `Next: ${STAGE_INPUT_HOME[row.stage].label}` : STAGE_INPUT_HOME[row.stage].label} ›</button>
              )}
              {row.stage === 'load' && (
                <button type="button" data-testid="stage-load-pq" onClick={openPowerQuality}
                  className="text-link underline underline-offset-2">Power quality ›</button>
              )}
              {row.status === 'done' && view && holds(row.stage) === true && (view.tab !== CONTROL_CHAPTER || controlInScope) && (
                <button type="button" data-testid={`stage-${row.stage}-link`}
                  onClick={() => view.tab === CONTROL_CHAPTER
                    ? useUIStore.getState().requestControlChapter(true)
                    : showResultsTab(view.tab, { from: mode === 'expert' ? 'Study chain' : 'Results' })}
                  className="text-link underline underline-offset-2">{view.label} ›</button>
              )}
              {mode === 'guided' && STAGE_CARD_WORDS[row.stage] && (
                <span data-testid={`stage-${row.stage}-card`}
                  className="basis-full ml-6 rounded border border-border bg-bg px-2 py-1 text-[11px]">
                  <span className="block font-semibold" data-testid={`stage-${row.stage}-card-title`}>{STAGE_CARD_WORDS[row.stage].title}</span>
                  <span className="block text-muted">{STAGE_CARD_WORDS[row.stage].sentence}</span>
                </span>
              )}
            </li>
          )
        })}
      </ol>
      {data.stages.some(r => showsAssumed(r, assumed)) && (
        <p className="mt-1 text-[11px] text-muted" data-testid="study-chain-assumed-key">
          Assumed: a result of this stage rests on an assumed input.
        </p>
      )}
      <p className="mt-1 text-[11px] text-muted" data-testid="study-chain-basis">
        Study basis:{' '}
        <button type="button" onClick={openBasis} className="text-link underline underline-offset-2">
          Set in {BASIS_HOME[mode]} ›
        </button>
      </p>
    </section>
  )
}
