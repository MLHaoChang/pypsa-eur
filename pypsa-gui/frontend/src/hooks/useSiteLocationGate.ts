import { useProjectFlow } from './useProjectFlow'

/** The run gate's code for a project with no site location (backend `services/site_location.CODE`). */
export const SITE_LOCATION_CODE = 'site_location_missing'

/** Whether the open project has no site location, read from the flow's own gate item
 *  (`services/site_location`, the predicate the queue refuses on). `message` is the server's
 *  `site_location.MESSAGE`. A flow not read yet is never "missing": the server keeps refusing. */
export function useSiteLocationGate(): { missing: boolean; message: string | null } {
  const { flow } = useProjectFlow()
  if (!flow || flow.deferred) return { missing: false, message: null }
  for (const s of flow.sections ?? []) {
    const item = (s.items ?? []).find(i => i.code === SITE_LOCATION_CODE && i.blocking)
    if (item) return { missing: true, message: item.message }
  }
  return { missing: false, message: null }
}
