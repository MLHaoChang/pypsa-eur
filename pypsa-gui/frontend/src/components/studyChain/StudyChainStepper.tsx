// The study chain's stage stepper at the head of §10 Results (DC COH 17, owner decision DC-COH-D4).
// The eight stages in the record's order, each with its state in ResultState words and, for a stage
// that is out of date, why. A done stage links to its result; the study basis stays where it is set
// and this only points to it. A project without a chain shows nothing. Expert shows the same records
// as one card per stage (StudyChainWorkspace); the data and words both read live in stageChain.tsx.
import { openSectionInGuided, openStudyBasis, STAGE_INPUT_HOME } from '../../layout/flowNavigation'
import { ISLAND_SOURCE_WORDS } from '../../pages/islandWords'
import { useUIStore } from '../../store/uiStore'
import type { StageRow } from '../../api/studyChain'
import { STAGE_LINE_WORDS } from './stageCardWords'
import StageOpeners, { StageNoResult } from './StageOpeners'
import {
  BASIS_HOME, MoreSteps, StagePill, UntrackedLine, assumedCounts, foldStages, nextStage, outOfDateLines, showsAssumed, stageNote,
  useStageChain,
} from './stageChain'

export {
  BASIS_HOME, CONTROL_CHAPTER, STAGE_VIEW, FAILED_REASON_WORDS, UNREADABLE_SENTENCE,
  assumedCounts, becauseWords, failedWords, nextStage, outOfDateLines, resultElsewhereWords, showsAssumed,
} from './stageChain'

export default function StudyChainStepper() {
  const { mode, controlInScope, data, assumed, holds } = useStageChain()
  if (!data || !data.started || data.stages.length === 0) return null
  const next = nextStage(data.stages)
  const label = (s: string) => data.stages.find(r => r.stage === s)?.label ?? s
  // Expert: the basis block in Solver settings; Guided: the Goal card, in place (its summary).
  const openBasis = () => (mode === 'expert' ? openStudyBasis('Study chain') : openSectionInGuided('scenarios'))
  const { shown, folded } = foldStages(data.stages)
  const item = (row: StageRow) => {
    const note = stageNote(row, label, mode)
    return (
      <li key={row.stage} data-testid={`stage-${row.stage}`} data-status={row.status}
        className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        {/* The label and its pill wrap as one unit. */}
        <span className="inline-flex items-center gap-2 whitespace-nowrap">
          <span className="w-4 text-right text-muted">{data.stages.indexOf(row) + 1}</span>
          <span className="font-medium">{row.label}</span>
          <StagePill row={row} />
          {row.stage === next && !STAGE_INPUT_HOME[row.stage] && !row.next_run && (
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
          <span className="basis-full pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-why`}>{note.map(l => <span key={l} className="mt-1 block first:mt-0">{l}</span>)}</span>
        )}
        <StageNoResult row={row} mode={mode} holds={holds} />
        <StageOpeners row={row} next={next} mode={mode} controlInScope={controlInScope} holds={holds} />
        {mode === 'guided' && STAGE_LINE_WORDS[row.stage] && (
          <span className="basis-full pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-line`}>
            {STAGE_LINE_WORDS[row.stage]}
          </span>
        )}
      </li>
    )
  }
  return (
    <section aria-label="Study chain" data-testid="study-chain-stepper"
      className="rounded border border-border bg-surface px-3 py-2 text-[12px]">
      <h3 className="mb-1 text-[12px] font-semibold">Study chain</h3>
      <ol className="flex flex-col gap-1">{shown.map(item)}</ol>
      <MoreSteps count={folded.length}>
        <ol className="flex flex-col gap-1">{folded.map(item)}</ol>
        <UntrackedLine rows={folded} />
      </MoreSteps>
      {folded.length === 0 && <UntrackedLine rows={shown} />}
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
