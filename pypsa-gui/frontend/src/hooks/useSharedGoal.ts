// Which values of the reliability goal the goal of the integrated design holds too. They are stored once, so they are edited
// in one place: there. While that goal cannot be read (no project open, a solve running) they stay editable where they were.
import { useQuery } from '@tanstack/react-query'
import { designGoalKey, integratedDesignApi } from '../api/integratedDesign'
import { SHARED_CO2, SHARED_SHORTFALL } from '../pages/hubDesign/designGoalWords'
import { useUIStore } from '../store/uiStore'

/** The target that now holds the value a link asks for (`requestSolverBlock`), or null where it is still edited in place. */
export const sharedRow = (block: string | null, shared: { shortfall: boolean; co2: boolean }): string | null =>
  (block === 'goal' && shared.shortfall ? SHARED_SHORTFALL : block === 'co2' && shared.co2 ? SHARED_CO2 : null)

export function useSharedGoal() {
  const project = useUIStore(s => s.currentProject)
  const { data, isLoading } = useQuery({
    queryKey: designGoalKey(project), queryFn: () => integratedDesignApi.goal(project as string), enabled: project != null, retry: false,
  })
  const has = (id: string) => !!data?.groups?.some(g => g.rows.some(r => r.id === id))
  return { reading: isLoading, shortfall: has(SHARED_SHORTFALL), co2: has(SHARED_CO2) }
}
