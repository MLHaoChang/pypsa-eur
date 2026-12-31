// The openers on a stage: its input home, Power quality on Load, and the link to its result. One
// definition for Guided's stepper rows and Expert's cards, so a stage has one entry point in both.
import { openPowerQuality, openStageInputs, showResultsTab, STAGE_INPUT_HOME } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import type { StageRow, StageRun } from '../../api/studyChain'
import { useProjectRun } from '../../hooks/useProjectRun'
import { CONTROL_CHAPTER, RUN_AGAIN, STAGE_VIEW, resultElsewhereWords, type Mode } from './stageChain'

interface Props {
  row: StageRow
  next: string | null
  mode: Mode
  controlInScope: boolean
  holds: (stage: string) => boolean | null
  /** Expert's cards split the links: 'settings' the input homes, 'results' the result link, default both (Guided). */
  part?: 'settings' | 'results' | 'all'
  backLabel?: string
}

/** True when the stage has a link `part='settings'` renders. */
export const hasSettings = (row: StageRow) =>
  !!STAGE_INPUT_HOME[row.stage] || (row.stage === 'load' && row.status !== 'not_applicable')

/** A done load step was made by the load profile, which has its own card, beside Power quality, and no Results tab. */
const hasProfile = (row: StageRow) => row.stage === 'load' && row.status === 'done' && !!row.verdict

export default function StageOpeners({ row, next, mode, controlInScope, holds, part = 'all', backLabel }: Props) {
  const settings = part !== 'results'
  const results = part !== 'settings'
  const view = STAGE_VIEW[mode][row.stage]
  const runs = row.next_run?.runs ?? []
  const solve = row.status === 'out_of_date' ? RUN_AGAIN : 'Run the optimisation'
  const first = (run: StageRun) => row.stage === next && part === 'all' && runs[0] === run
  const busy = useProjectRun() != null
  return (
    <>
      {results && runs.includes('optimisation') && (
        <button type="button" data-testid={`stage-${row.stage}-run-again`} disabled={busy}
          onClick={() => useUIStore.getState().requestDispatchSolve()}
          className="text-link underline underline-offset-2 disabled:cursor-not-allowed disabled:opacity-50">
          {first('optimisation') ? `Next: ${solve}` : solve} ›</button>
      )}
      {results && runs.includes('reliability_study') && (
        <button type="button" data-testid={`stage-${row.stage}-study`}
          onClick={() => showResultsTab('adequacy', { from: mode === 'expert' ? 'Study chain' : 'Results' })}
          className="text-link underline underline-offset-2">
          {first('reliability_study') ? 'Next: Reliability study' : 'Reliability study'} ›</button>
      )}
      {results && (runs.includes('load_profile') || hasProfile(row)) && (
        <button type="button" data-testid={`stage-${row.stage}-profile`} onClick={() => openPowerQuality(backLabel)}
          className="text-link underline underline-offset-2">
          {first('load_profile') ? 'Next: Load profile' : 'Load profile'} ›</button>
      )}
      {settings && STAGE_INPUT_HOME[row.stage] && (
        <button type="button" data-testid={`stage-${row.stage}-inputs`}
          onClick={() => openStageInputs(row.stage, backLabel)}
          className="text-link underline underline-offset-2">
          {row.stage === next && part === 'all' && !runs.length ? `Next: ${STAGE_INPUT_HOME[row.stage].label}` : STAGE_INPUT_HOME[row.stage].label} ›</button>
      )}
      {settings && row.stage === 'load' && hasSettings(row) && (
        <button type="button" data-testid="stage-load-pq" onClick={() => openPowerQuality(backLabel)}
          className="text-link underline underline-offset-2">Power quality ›</button>
      )}
      {results && row.status === 'done' && !hasProfile(row) && view && holds(row.stage) === true && (view.tab !== CONTROL_CHAPTER || controlInScope) && (
        <button type="button" data-testid={`stage-${row.stage}-link`}
          onClick={() => view.tab === CONTROL_CHAPTER
            ? useUIStore.getState().requestControlChapter(true)
            : showResultsTab(view.tab, { from: mode === 'expert' ? 'Study chain' : 'Results' })}
          className="text-link underline underline-offset-2">{view.label} ›</button>
      )}
    </>
  )
}

/** The neutral line for a Done stage whose result this project's Results tab does not hold. */
export function StageNoResult({ row, mode, holds }: Pick<Props, 'row' | 'mode' | 'holds'>) {
  if (hasProfile(row) || !(row.status === 'done' && STAGE_VIEW[mode][row.stage] && holds(row.stage) === false)) return null
  return (
    <span className="basis-full pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-no-result`}>
      {resultElsewhereWords(row.record?.ran_at)}
    </span>
  )
}
