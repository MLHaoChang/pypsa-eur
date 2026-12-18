// DC 37c: whether a scenario-bundle stage is running on the open project, for the two
// status pills and the header Run button. The solver status does not know bundle stages,
// so this reads the bundle's own run (the manager's query: one poll, one cache entry).
import { ACTIVE_RUN_STATUSES } from './scenarioBundle'
import { useScenarioBundle } from '../pages/scenarioBundle/ScenarioBundleManager'

/** The words the pills and the disabled Run button use while a bundle run is active. */
export const BUNDLE_RUN_WORD = 'three futures'
/** Beside the disabled Run, whole: the way out is in the line, the tooltip only repeats it. */
export const BUNDLE_RUN_BLOCKED = 'The three futures are running. Stop them in Three futures, or wait for them to finish.'

/** True from a run's `queued` to its last step; clears on done, failed, stopped or interrupted. */
export function useBundleRunActive(project: string | null): boolean {
  const { data } = useScenarioBundle(project)
  const s = data?.bundle?.run?.status
  return !!s && ACTIVE_RUN_STATUSES.includes(s)
}
