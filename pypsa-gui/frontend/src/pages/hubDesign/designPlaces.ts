// Where a sentence of the integrated design can be put right: the places that the backend names (`words.PLACES`).
import type { FlowSectionId } from '../../api/flow'
import type { PlaceId } from '../../api/integratedDesign'
import { openDesignGoal, openSectionInExpert, openSectionInGuided, withReturnFrom } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'

/** `back` names the page on the Back pill where the section's own name would not. */
export function goToSection(id: FlowSectionId, back?: string): void {
  withReturnFrom(() => (useUIStore.getState().uiMode === 'guided' ? openSectionInGuided(id) : openSectionInExpert(id)), back)
}

const SECTION: Record<Exclude<PlaceId, 'goal'>, FlowSectionId> = {
  assets: 'assets', solver: 'scenarios', connection: 'connection', loads: 'loads', profiles: 'profiles', finance: 'commercial',
}

export function openPlace(id: PlaceId, back?: string): void {
  if (id === 'goal') openDesignGoal('', back)
  else goToSection(SECTION[id], back)
}
