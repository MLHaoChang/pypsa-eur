import type { QueryClient } from '@tanstack/react-query'
import { nk } from './queryKeys'
import { invalidateNetworkQueries } from './projectActions'

/** Every reader of a data centre's load after it changed. */
export function invalidateDcLoad(qc: QueryClient, project: string): void {
  for (const queryKey of [nk(project, 'adequacy', 'eh_template'), ['eh-template', project],
    nk(project, 'loads'), nk(project, 'dc-load'), ['series-current', project]]) void qc.invalidateQueries({ queryKey })
  // Results re-read their state, so a run that predates the edit reads "Out of date".
  invalidateNetworkQueries(qc, project)
}
