import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { evaluateMutation } from '../utils/mutationGuard'
import { campusBuses } from '../site3d/boundary'
import { flushPendingSitesToServer, useSitesStore } from '../site3d/sitesStore'
import { sceneKey } from '../site3d/sceneActions'
import type { Site } from '../site3d/types'
import type { Bus } from '../api/types'

/** Site 3D's word on a site that holds no equipment, with the way to add it. */
export default function SiteEmptyNotice({ site, buses }: { site: Site; buses: Bus[] }) {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const doc = useSitesStore(s => s.docFor(project))
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const found = campusBuses(buses, site.boundary, doc.sites, site.id)
  const guard = evaluateMutation(readOnly, readOnlyReason)
  const add = async () => {
    if (!project) return
    setBusy(true)
    try {
      useSitesStore.getState().upsertSite(project, { ...site, buses: found })
      await flushPendingSitesToServer(project)
      await qc.invalidateQueries({ queryKey: sceneKey(project, site.id) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <div data-testid="site-empty-notice" role="status"
      className="flex w-[min(22rem,100%)] flex-col items-start gap-1 rounded-md border border-border bg-bg/95 px-2 py-1.5 text-[11px] shadow">
      <h3 className="font-semibold text-text">This site is empty</h3>
      {found.length > 0 ? (
        <>
          <span className="text-muted">
            {found.length === 1 ? '1 bus of the project lies' : `${found.length} buses of the project lie`} inside the boundary.
          </span>
          <button type="button" onClick={add} disabled={busy || !guard.allowed} title={guard.allowed ? undefined : guard.blockedMessage ?? undefined}
            className="rounded bg-accent px-2 py-1 text-[11px] text-white disabled:opacity-50">
            Add the equipment
          </button>
        </>
      ) : (
        <>
          <span className="text-muted">No bus of the project lies inside the boundary and outside the other sites. Place a bus inside it first.</span>
          <button type="button" onClick={() => useUIStore.getState().setCanvasView('satellite')} className="text-link underline underline-offset-2">
            Open Satellite view
          </button>
        </>
      )}
    </div>
  )
}
