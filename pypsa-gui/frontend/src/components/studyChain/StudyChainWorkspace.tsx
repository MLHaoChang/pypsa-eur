// Expert's study-chain workspace (DC 37 PR1): one card per stage, grouped as the UX flow reads, in place of
// the stepper's rows. A card holds what Guided's row holds (state, assumed count, why it is out of date,
// the one opener, the stage sentence) from the same data (stageChain.tsx), so Expert never shows less than
// Guided. Readiness (PR2) lists the stage's open to-do and to-check items. The slots for run and knobs and artefacts come in later PRs; the battery slot is DC 19's.
// A project without a chain shows nothing.
import { openStudyBasis } from '../../layout/flowNavigation'
import { ISLAND_SOURCE_WORDS } from '../../pages/islandWords'
import { STAGE_LINE_WORDS } from './stageCardWords'
import StageOpeners, { StageNoResult, hasSettings } from './StageOpeners'
import { useState } from 'react'
import { useNow } from '../../hooks/useNow'
import { clock } from '../../utils/runStatus'
import type { FlowItem } from '../../api/flow'
import { MoreSteps, StagePill, UntrackedLine, foldStages, nextStage, showsAssumed, stageNote, otherOpenItems, stageOpenItems, useStageChain } from './stageChain'
import StageDownloads from './StageDownloads'
import { ItemRow } from '../../pages/hubDesign/SectionView'
import { useProjectFlow } from '../../hooks/useProjectFlow'
import { countOpen, countWords } from '../../utils/flowItems'
import type { StageRow } from '../../api/studyChain'

/** The groups, in order; a stage the record adds that none lists falls into the last. */
export const STAGE_GROUPS: { id: string, title: string, stages: string[] }[] = [
  { id: 'inputs', title: 'Inputs', stages: ['inputs', 'load'] },
  { id: 'studies', title: 'Studies', stages: ['time_base', 'ram', 'planning', 'dispatch', 'dynamics'] },
  { id: 'report', title: 'Report', stages: ['report'] },
]

export function groupStages(rows: StageRow[]): { id: string, title: string, rows: StageRow[] }[] {
  const listed = new Set(STAGE_GROUPS.flatMap(g => g.stages))
  return STAGE_GROUPS.map((g, i) => ({
    id: g.id, title: g.title,
    rows: rows.filter(r => g.stages.includes(r.stage) || (i === STAGE_GROUPS.length - 1 && !listed.has(r.stage))),
  })).filter(g => g.rows.length > 0)
}

/** A running stage's one visible line, "Stage 3 of 8 · 1:24": the header's clock, no live region (a reader
 *  would hear every tick). The header Run stays the one run entry, so there is no button here. */
function StageRunLine({ row, position, total }: { row: StageRow, position: number, total: number }) {
  const startedAt = row.attempt?.at ? Date.parse(row.attempt.at) / 1000 : NaN
  const now = useNow(row.status === 'running')
  return (
    <p data-testid={`stage-${row.stage}-run`} className="pl-6 text-[11px] text-muted whitespace-nowrap">
      Stage {position} of {total}
      {Number.isFinite(startedAt) && <span className="font-mono"> · {clock(now - startedAt)}</span>}
    </p>
  )
}

const READINESS_CAP = 3

/** A stage's open items as Guided words them (countWords), capped so a long list cannot make a wall. */
function StageReadiness({ testId, items, title }: { testId: string, items: FlowItem[], title?: string }) {
  const [all, setAll] = useState(false)
  if (items.length === 0) return null
  const shown = all ? items : items.slice(0, READINESS_CAP)
  return (
    <div data-testid={testId} className="flex flex-col gap-1 pl-6">
      <p className="text-[11px] text-muted">{title ? `${title}: ` : ''}{countWords(countOpen(items))}</p>
      <ul className="flex flex-col gap-1">
        {shown.map((it, i) => <ItemRow key={`${it.code}-${it.target.entity ?? ''}-${i}`} item={it} expert />)}
      </ul>
      {items.length > READINESS_CAP && (
        <button type="button" data-testid={`${testId}-toggle`} onClick={() => setAll(v => !v)}
          className="self-start text-[11px] text-link underline underline-offset-2">
          {all ? 'Show fewer' : `(${items.length - READINESS_CAP} more) Show all`}
        </button>
      )}
    </div>
  )
}

export default function StudyChainWorkspace() {
  const { project, mode, controlInScope, data, assumed, assumptionRows, holds } = useStageChain()
  const { flow } = useProjectFlow()
  if (!data || !data.started || data.stages.length === 0) return null
  const next = nextStage(data.stages)
  const label = (s: string) => data.stages.find(r => r.stage === s)?.label ?? s
  const order = data.stages.map(r => r.stage)
  const { shown, folded } = foldStages(data.stages)
  const group = (g: ReturnType<typeof groupStages>[number]) => (
    <div key={g.id} data-testid={`stage-group-${g.id}`} className="flex flex-col gap-1.5">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-muted">{g.title}</h4>
      <ol className="flex flex-col gap-2">
        {g.rows.map(row => {
          const note = stageNote(row, label, mode)
          return (
            <li key={row.stage} data-testid={`stage-${row.stage}`} data-status={row.status}
              className="flex flex-col gap-1 rounded border border-border bg-surface px-3 py-2">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <span className="inline-flex items-center gap-2 whitespace-nowrap">
                  <span className="w-4 text-right text-muted">{order.indexOf(row.stage) + 1}</span>
                  <span className="font-medium">{row.label}</span>
                  <StagePill row={row} />
                  {row.stage === next && row.status !== 'running' && (
                    <span data-testid={`stage-${row.stage}-next`} className="text-[11px] text-muted">Next</span>
                  )}
                  {showsAssumed(row, assumed) && (
                    <span data-testid={`stage-${row.stage}-assumed`}
                      className="rounded-full bg-warn/12 px-2 py-0.5 text-[11px] text-warn whitespace-nowrap">
                      {ISLAND_SOURCE_WORDS.assumed} · {assumed[row.stage]}
                    </span>
                  )}
                </span>
              </div>
              <StageNoResult row={row} mode={mode} holds={holds} />
              {STAGE_LINE_WORDS[row.stage] && (
                <p className="pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-line`}>{STAGE_LINE_WORDS[row.stage]}</p>
              )}
              {note && (
                <p className="pl-6 text-[11px] text-muted" data-testid={`stage-${row.stage}-why`}>{note.map(l => <span key={l} className="mt-1 block first:mt-0">{l}</span>)}</p>
              )}
              {row.status === 'running' && <StageRunLine row={row} position={order.indexOf(row.stage) + 1} total={order.length} />}
              {hasSettings(row.stage) && (
                <div data-testid={`stage-${row.stage}-settings`} className="flex flex-col gap-1 pl-6">
                  <p className="text-[11px] text-muted">Settings</p>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                    <StageOpeners row={row} next={next} mode={mode} controlInScope={controlInScope} holds={holds} part="settings" backLabel="Study chain" />
                  </div>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 pl-6 empty:hidden">
                <StageOpeners row={row} next={next} mode={mode} controlInScope={controlInScope} holds={holds} part="results" />
              </div>
              <StageReadiness testId={`stage-${row.stage}-readiness`} items={stageOpenItems(row.stage, flow)} />
              <StageDownloads row={row} project={project} assumptionRows={assumptionRows} />
              {row.stage === 'ram' && <div data-testid="stage-battery-slot" className="empty:hidden" />}
            </li>
          )
        })}
      </ol>
    </div>
  )
  return (
    <section aria-label="Study chain" data-testid="study-chain-workspace" className="flex flex-col gap-3 text-[12px]">
      <header className="flex flex-wrap items-baseline gap-x-3">
        <h3 className="text-[12px] font-semibold">Study chain</h3>
        <span className="text-[11px] text-muted" data-testid="study-chain-basis">
          Study basis:{' '}
          <button type="button" onClick={() => openStudyBasis('Study chain')} className="text-link underline underline-offset-2">
            Set in Scenarios &amp; optimisation ›
          </button>
        </span>
      </header>
      {groupStages(shown).map(group)}
      <MoreSteps count={folded.length}>
        <div className="flex flex-col gap-3">{groupStages(folded).map(group)}</div>
        <UntrackedLine rows={folded} />
      </MoreSteps>
      {folded.length === 0 && <UntrackedLine rows={shown} />}
      <StageReadiness testId="study-chain-other-readiness" title="Other inputs" items={otherOpenItems(flow)} />
      {data.stages.some(r => showsAssumed(r, assumed)) && (
        <p className="text-[11px] text-muted" data-testid="study-chain-assumed-key">
          Assumed: a result of this stage rests on an assumed input.
        </p>
      )}
    </section>
  )
}
