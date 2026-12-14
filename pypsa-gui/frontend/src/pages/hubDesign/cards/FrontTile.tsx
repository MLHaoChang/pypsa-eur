// Guided section 10: the cost, reliability and CO2 front (DC review 01, UX 28),
// the same records and the same view the Expert panel shows, read-only.
// DC COH 11 (owner decision DC-COH-D5 (a)): the front runs from this tile with
// the Goal's defaults: the Guided study, as Run study starts it, with its
// opt-in front stage added (GK A (54) plan GO, option A). The result shows
// here; "Show the engineering detail ›" opens the Expert panel, where the
// levels and CO₂ limits are set by hand, through withReturnFrom, so "Back to
// Cost, reliability and CO₂ front" returns to this card.
import { useState } from 'react'
import { Play } from 'lucide-react'
import { openIslandInExpertFrom, withReturnFrom } from '../../../layout/flowNavigation'
import { useUIStore } from '../../../store/uiStore'
import { useRunGate } from '../../../hooks/useRunGate'
import ResultState from '../../../components/ResultState'
import { FRONT_SECTION, FRONT_TITLE } from '../../results/FrontPanel'
import { FrontView, useFrontData } from '../../results/front/FrontView'
import { FrontGoalHint } from '../../results/front/FrontGoalHint'
import { useGoalStudy } from '../useGoalStudy'
import { useHubReadiness } from '../useHubData'
import { frontRunBlocked, frontRunLoss, frontRunStages, listWords } from '../frontRun'
import { GOAL_VOLL_LABEL } from './goalCardWords'

/** The tile's title, which the Back pill names ("Back to Cost, reliability and CO₂ front"). */
export const FRONT_TILE_TITLE = FRONT_TITLE

export function openFrontInExpert(): void {
  withReturnFrom(() => {
    const ui = useUIStore.getState()
    ui.setUiMode('expert')
    ui.setSlidePanel('results')
    ui.requestResultsTab('adequacy', FRONT_SECTION)
  }, FRONT_TILE_TITLE)
}

export function FrontTile() {
  const { front, eh, pending } = useFrontData()
  const g = useGoalStudy()
  const gate = useRunGate('all')
  const viewerReadOnly = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const [confirming, setConfirming] = useState(false)
  // The run's stages, then readiness for exactly those: the runner's own budget rule (GK A condition 1).
  const stages = frontRunStages(g.readiness)
  const preview = useHubReadiness(g.template, g.running, stages !== null,
    { budgetSolves: g.steps.value ?? undefined, stages: stages ?? undefined })
  const loss = frontRunLoss(g.study?.report?.pipeline?.stages, preview.readiness)
  const withFront = (g.study?.stages ?? []).includes('front')
  const frontRunning = g.running && withFront
  // Why the button is greyed, as visible text (UX rule ao), first reason first.
  const blocked = viewerReadOnly ? 'Read-only: a viewer cannot run the study.'
    : g.templateUnknown ? 'The template could not be read. Retry it in Readiness and run.'
      : gate.blocked ? gate.reason
        : g.vollMissing ? `${GOAL_VOLL_LABEL}: not set. The study needs a price above zero: set it in the Goal.`
          : g.problem
            ?? (g.running && !withFront ? 'The study is running. Run the front when it finishes.'
              : frontRunBlocked(preview.readiness)
                ?? (stages === null || g.built.body === null || !preview.readiness ? 'Reading the study plan…' : null))
  const has = !!(front || eh)
  const label = has ? 'Run the front again' : 'Run the front'
  const start = () => {
    if (blocked || stages === null) return
    if (loss.length > 0 && !confirming) { setConfirming(true); return }
    setConfirming(false)
    g.run.mutate(stages)
  }
  if (pending) return null
  const failed = !g.running && withFront && g.study?.status === 'failed' && !eh
  const islandStop = /island_refused/.test(g.study?.error ?? '')
  return (
    <section className="flex flex-col gap-1.5 text-[12px]" data-testid="hub-front">
      <span className="font-semibold text-text">{FRONT_TILE_TITLE}</span>
      {frontRunning ? (
        <ResultState state="running" reason="The front study is running…"
          action={{ label: g.aborting ? 'Stopping…' : 'Stop', onClick: () => g.abort.mutate(), disabled: g.aborting }} />
      ) : failed && islandStop ? (
        // The study refused its island requirements before the front (the engine's island_refused):
        // the plain lead, and the fix in Expert, as the front's own island lines read in Guided.
        <ResultState state="unavailable" reason="The study stopped before the front: the island requirements cannot be used for this solve.">
          <button type="button" data-testid="hub-front-fix-island" onClick={() => openIslandInExpertFrom(FRONT_TILE_TITLE)}
            className="self-start text-[11px] font-medium text-text underline hover:text-accent">
            Check them in the Island block of Grid study (Expert) ›
          </button>
        </ResultState>
      ) : failed ? (
        <ResultState state="unavailable"
          reason={`The last front study failed: ${g.study?.error ?? 'no reason was given'}. Run it again.`} />
      ) : has ? (
        // Read-only (plan GO): a design is chosen in Expert, through the engineering detail.
        // Its out-of-date line has no button of its own: the tile's "Run the front again" sits below it.
        <FrontView front={front} eh={eh} testId="hub-front-view" readOnly
          guidedBackLabel={FRONT_TILE_TITLE} defaultSource="eh_study" />
      ) : (
        <p className="text-[11px] text-muted" data-testid="hub-front-not-run">
          Not run yet: the front re-optimises the design at several reliability levels, so you can pick one.
        </p>
      )}
      {/* DC COH 03: the goal the front's points are read against, set in the Goal. */}
      <FrontGoalHint testId="hub-front-goal" backLabel={FRONT_TILE_TITLE} />
      {!frontRunning && (
        <div className="flex flex-col gap-1">
          {confirming && (
            <p role="status" data-testid="hub-front-loss" className="text-[11px] text-warn">
              {`At this study size, the run with the front leaves out what the last study ran: it no longer ${listWords(loss)}. Run the front anyway, or raise Calculation steps in Readiness and run.`}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" data-testid="hub-front-run" onClick={start}
              disabled={!!blocked || g.run.isPending}
              className="inline-flex items-center gap-1.5 self-start rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50">
              <Play size={12} /> {confirming ? 'Run the front anyway' : label}
            </button>
            {confirming && (
              <button type="button" data-testid="hub-front-loss-cancel" onClick={() => setConfirming(false)}
                className="text-[11px] text-muted underline hover:text-text">Cancel</button>
            )}
          </div>
          {blocked && <p data-testid="hub-front-blocked" className="text-[11px] text-muted">{blocked}</p>}
        </div>
      )}
      {has && (
        <button type="button" data-testid="hub-front-detail" onClick={openFrontInExpert}
          className="self-start text-[11px] font-medium text-text underline hover:text-accent">
          Show the engineering detail ›
        </button>
      )}
    </section>
  )
}
