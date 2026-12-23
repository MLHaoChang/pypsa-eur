import toast from 'react-hot-toast'
import type { ImportSummary } from '../api/types'
import { appLog } from '../store/simulationStore'

/** Says what the reader of an imported file had to assume. The log keeps it after the message is gone. */
export function showImportNotes(summary: ImportSummary) {
  for (const note of summary.notes ?? []) {
    toast(note, { icon: '⚠️', duration: 20000 })
    appLog('WARN', note)
  }
}
