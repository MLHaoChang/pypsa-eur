import { create } from 'zustand'
import { useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { evaluateMutation } from '../utils/mutationGuard'
import { campusBuses } from '../site3d/boundary'
import { flushPendingSitesToServer, useSitesStore } from '../site3d/sitesStore'
import { sceneKey } from '../site3d/sceneActions'
import type { Site } from '../site3d/types'
import type { Bus } from '../api/types'

/** The site being filled, and the one whose fill did not reach the server. Kept
 *  outside the notice: it leaves the page as soon as the site holds a bus. */
export const useSiteFill = create<{ adding: string | null; failed: string | null }>(() => ({ adding: null, failed: null }))

/** Site 3D's word on a site that holds no equipment, with the way to add it. */
export default function SiteEmptyNotice({ site, query }: { site: Site; query: UseQueryResult<Bus[]> }) {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const doc = useSitesStore(s => s.docFor(project))
  const adding = useSiteFill(s => s.adding === site.id)
  const failed = useSiteFill(s => s.failed === site.id)
  const qc = useQueryClient()
  const found = query.data ? campusBuses(query.data, site.boundary, doc.sites, site.id) : null
  const guard = evaluateMutation(readOnly, readOnlyReason)
  const add = async () => {
    if (!project || !found) return
    useSiteFill.setState({ adding: site.id, failed: null })
    try {
      useSitesStore.getState().upsertSite(project, { ...site, buses: found })
      const { status } = await flushPendingSitesToServer(project)
      if (status === 'local' || status === 'refused') {
        useSitesStore.getState().upsertSite(project, site)
        useSiteFill.setState({ failed: site.id })
      }
      await qc.invalidateQueries({ queryKey: sceneKey(project, site.id) })
    } finally {
      useSiteFill.setState({ adding: null })
    }
  }
  return (
    <div data-testid="site-empty-notice" role="status"
      className="flex w-[min(22rem,100%)] flex-col items-start gap-1 rounded-md border border-border bg-bg/95 px-2 py-1.5 text-[11px] shadow">
      <h3 className="font-semibold text-text">This site is empty</h3>
      {!found ? (
        query.isError ? (
          <>
            <span className="text-muted">The project’s buses could not be read.</span>
            <button type="button" onClick={() => void query.refetch()} className="text-link underline underline-offset-2">
              Try again
            </button>
          </>
        ) : <span className="text-muted">Reading the project’s buses…</span>
      ) : found.length > 0 || adding ? (
        <>
          {!adding && (
            <span className="text-muted">
              {found.length === 1 ? '1 bus of the project lies' : `${found.length} buses of the project lie`} inside the boundary.
            </span>
          )}
          <button type="button" onClick={() => void add()} disabled={adding || !guard.allowed}
            className="rounded bg-accent px-2 py-1 text-[11px] text-white disabled:opacity-50">
            {adding ? 'Adding…' : 'Add the equipment'}
          </button>
          {!guard.allowed && <span className="text-muted">{guard.blockedMessage}</span>}
          {failed && <span role="alert" className="text-danger">The equipment was not added. Try again.</span>}
        </>
      ) : (
        <>
          <span className="text-muted">No bus of the project lies inside the boundary and outside the other sites. Place a bus inside it, then come back here and add the equipment.</span>
          <button type="button" onClick={() => useUIStore.getState().setCanvasView('satellite')} className="text-link underline underline-offset-2">
            Open Satellite view
          </button>
        </>
      )}
    </div>
  )
}
