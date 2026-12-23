// The open project was replaced on the server (another member saved over it),
// so the backend refuses this tab's changes with `project_context_replaced`.
// The banner says so once and offers the way out; while it shows, autosave is
// suspended (Sidebar) and the refusals stay quiet (api/client.ts).
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { projectsApi } from '../api/projects'
import { useUIStore } from '../store/uiStore'
import { appLog } from '../store/simulationStore'
import { blockerMessage } from '../utils/blockerMessage'
import { invalidateNetworkQueries } from '../utils/projectActions'
import { replacedSentence } from '../utils/projectReplaced'
import { nk } from '../utils/queryKeys'

export default function ProjectReplacedBanner() {
  const project = useUIStore(s => s.currentProject)
  const replaced = useUIStore(s => s.projectReplaced)
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (!project || replaced !== project) return null

  const reload = async () => {
    setBusy(true); setError(null)
    try {
      await projectsApi.load(project, { skipErrorToast: true })
      useUIStore.getState().setProjectReplaced(null)
      invalidateNetworkQueries(qc, project)
      void qc.invalidateQueries({ queryKey: nk(project, 'results') })
      appLog('INFO', `Reloaded '${project}' after it was replaced`)
    } catch (e) {
      // A 409 names what to wait for; anything else gets plain words.
      const status = (e as { response?: { status?: number } })?.response?.status
      setError(status === 409 ? blockerMessage(e)
        : 'The project could not be reloaded. Try again, or open another project.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div data-testid="project-replaced" role="alert"
      className="flex flex-wrap items-start gap-3 border-b border-warn/40 bg-warn/10 px-4 py-2 text-[12px] text-text">
      <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warn" />
      <span className="flex-1 min-w-[16rem]">{replacedSentence(project)}</span>
      <div className="flex flex-col items-start gap-1">
        <button type="button" data-testid="project-replaced-reload" onClick={reload} disabled={busy}
          className="rounded bg-accent px-2 py-1 text-[11px] font-semibold text-on-accent disabled:opacity-50">
          {`Reload ${project}`}
        </button>
        {error && (
          <span data-testid="project-replaced-error" className="max-w-md text-[11px] text-danger">{error}</span>
        )}
      </div>
    </div>
  )
}
