import type { SimulationStatus } from '../api/types'

/** Whether the results pages have a solve to show: a run of this project's own, or the finished Guided
 *  study's (no condition or solve time of its own, but fresh dispatch and its objective). */
export const hasSolvedDispatch = (
  s: Partial<Pick<SimulationStatus, 'condition' | 'solve_time' | 'dispatch' | 'objective'>> | null | undefined,
): boolean => !!s && ((!!s.condition && s.solve_time != null) || (s.dispatch === 'fresh' && s.objective != null))
