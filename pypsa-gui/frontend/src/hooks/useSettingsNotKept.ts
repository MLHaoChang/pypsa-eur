import { useQuery } from '@tanstack/react-query'
import { simulationApi } from '../api/simulation'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'

/** What a results tab says in place of "the solve had no VOLL / no target / no margin" when nothing
 *  tells which of them the solve had. */
export const SETTINGS_NOT_KEPT_TEXT =
  "The settings of this network's last solve are not known. Run the solve again to see this result."

/** The open network carries results from an imported file, or from an import that was undone, without
 *  the settings their solve used. Shares the status query with the Results page. */
export function useSettingsNotKept(): boolean {
  const project = useUIStore(s => s.currentProject)
  const { data } = useQuery({
    queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus,
  })
  return data?.solve_settings_kept === false
}
