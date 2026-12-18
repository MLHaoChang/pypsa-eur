// DC 37c: whether a scenario-bundle stage is running on the open project, for the two
// status pills and the header Run button. The solver status does not know bundle stages,
// so this reads the bundle's own run (the manager's query: one poll, one cache entry).
import { ACTIVE_RUN_STATUSES } from './scenarioBundle'
import { useScenarioBundle } from '../pages/scenarioBundle/ScenarioBundleManager'

/** The words the pills and the disabled Run button use while a bundle run is active. */
export const BUNDLE_RUN_WORD = 'three futures'
/** Beside the disabled Run (short, so it is not cut off); the button's title says the way out. */
export const BUNDLE_RUN_BLOCKED = 'Waiting for the three futures to finish'
export const BUNDLE_RUN_BLOCKED_TITLE =
  'The three futures are running. Run study is available when they finish, or stop them in Three futures.'

/** True from a run's `queued` to its last step; clears on done, failed, stopped or interrupted. */
export function useBundleRunActive(project: string | null): boolean {
  const { data } = useScenarioBundle(project)
  const s = data?.bundle?.run?.status
  return !!s && ACTIVE_RUN_STATUSES.includes(s)
}
