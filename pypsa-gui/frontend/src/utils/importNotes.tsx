import toast from 'react-hot-toast'
import type { ImportSummary } from '../api/types'
import { appLog } from '../store/simulationStore'

let shown: string[] = []

/** Says what the reader of an imported file had to assume, until it is dismissed or the next file is in. The log keeps it. */
export function showImportNotes(summary: ImportSummary) {
  shown.forEach(id => toast.dismiss(id))
  shown = summary.notes ?? []
  for (const note of summary.notes ?? []) {
    toast(t => (
      <span className="flex flex-col items-start gap-2">
        {note}
        <button type="button" onClick={() => toast.dismiss(t.id)}
          className="rounded border border-border px-2 py-1 text-muted hover:text-text">
          Dismiss
        </button>
      </span>
    ), { icon: '⚠️', duration: Infinity, id: note })
    appLog('WARN', note)
  }
}
