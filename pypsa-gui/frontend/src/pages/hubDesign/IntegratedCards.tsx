// Where the integrated design stands in the flow: its goal in section 8 and its run in section 9, each a card of its own
// under the card of the reliability study.
import { openDesignGoal, showResultsTab } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { openPlace } from './designPlaces'
import { DESIGN_GOAL_TITLE } from './designGoalWords'
import { IntegratedGoal } from './IntegratedGoal'
import { IntegratedRun } from './IntegratedRun'

export const DESIGN_GOAL_INTRO = 'The integrated design looks for the cheapest upgrades that reach every goal you set here.'
export const DESIGN_GOAL_CARD = 'integrated-goal-card'

export function IntegratedGoalCard() {
  if (!useUIStore(s => s.currentProject)) return null
  return (
    <section id={DESIGN_GOAL_CARD} aria-labelledby="integrated-goal-title" className="flex flex-col gap-4 rounded-lg border border-border bg-panel p-5">
      <header className="flex flex-col gap-1">
        <h2 id="integrated-goal-title" className="text-[15px] font-semibold text-text">{DESIGN_GOAL_TITLE}</h2>
        <p className="text-[12px] leading-relaxed text-muted">{DESIGN_GOAL_INTRO}</p>
      </header>
      <IntegratedGoal />
    </section>
  )
}

export function IntegratedRunCard() {
  return <IntegratedRun changeGoal={() => openDesignGoal()} seeResult={() => showResultsTab('integrated_design')} openPlace={id => openPlace(id)} />
}
