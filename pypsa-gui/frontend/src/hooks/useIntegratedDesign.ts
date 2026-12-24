// What the pages of an integrated design read from the backend: the stored result, and the run that goes on.
import { useEffect, useRef } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { designRunKey, integratedDesignApi, integratedDesignKey, type DesignRun } from '../api/integratedDesign'
import { useUIStore } from '../store/uiStore'
import { useNetworkRevisionInvalidation } from './useNetworkRevisionInvalidation'

const FOLLOWS_EDITS = ['integrated_design']
/** How often a page asks while a run goes on. */
export const ASK_EVERY_MS = 2000

export function useIntegratedDesign() {
  const project = useUIStore(s => s.currentProject)
  // Every edit moves the project's counter, also one that does not refresh the results (undo, chat, properties).
  useNetworkRevisionInvalidation(true, FOLLOWS_EDITS)
  return useQuery({
    queryKey: integratedDesignKey(project), queryFn: () => integratedDesignApi.get(project as string),
    enabled: project != null, retry: false,
    // An edit made while the page was closed: read again each time it opens.
    staleTime: 0,
  })
}

const underWay = (run?: DesignRun) => run?.state === 'queued' || run?.state === 'running'

/** Where the run of the project is, asked again and again while it goes on. When it ends, the result is read again. */
export function useDesignRun(project: string | null) {
  const qc = useQueryClient()
  const read = useQuery({
    queryKey: designRunKey(project), queryFn: () => integratedDesignApi.run(project as string),
    enabled: project != null, staleTime: 0, retry: false,
    // A read that fails while a run goes on is tried again at the same pace.
    refetchInterval: q => (underWay(q.state.data) ? ASK_EVERY_MS : false),
  })
  const on = underWay(read.data)
  const wasOn = useRef(false)
  useEffect(() => {
    if (wasOn.current && !on) void qc.invalidateQueries({ queryKey: integratedDesignKey(project), exact: true })
    wasOn.current = on
  }, [on, project, qc])
  return { ...read, on }
}
