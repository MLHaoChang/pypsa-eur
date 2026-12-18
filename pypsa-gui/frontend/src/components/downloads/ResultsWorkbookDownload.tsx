// The results workbook download (DC 37 PR3b). The export itself (one function, one set of toasts) is shared
// by Hand-off > Exports and the Dispatch card of the study chain. The card takes Exports' defaults (the
// cards' own tabs, the project's file name, .xlsx); the choice of tabs, file name and format stays in Exports.
import { useState } from 'react'
import toast from 'react-hot-toast'
import { Download } from 'lucide-react'
import { Btn } from '../PageKit'
import { WorkbookStaleError, ioApi } from '../../api/io'
import { useUIStore } from '../../store/uiStore'
import { slugify } from '../../utils/projectActions'
import {
  WORKBOOK_DEFAULT, useWorkbookBlocked, useWorkbookStoredExport, useWorkbookViews, workbookBlock,
  type WorkbookChoice,
} from '../../layout/sidebar/ResultsWorkbookPicker'

export const WORKBOOK_RUN_FIRST = 'Run the model first: the results workbook holds the solved results.'

/** Exports' failure toast for a thrown error: the route's own sentence for a plain Error, else a bare "Export failed". */
export const exportFailureText = (e: unknown): string =>
  e instanceof Error && !('isAxiosError' in e) ? e.message : 'Export failed'

/** Builds the results workbook and hands it to the browser. False (with the run-first toast) before a solve.
 *  Throws `WorkbookStaleError` for a kept run out of date, and the route's sentence for another refusal. */
export async function downloadResultsWorkbook(choice: WorkbookChoice, stored: boolean, basename: string): Promise<boolean> {
  const blob = await ioApi.exportResultsWorkbook(choice.extra, choice.all, stored)
  if (!blob) { toast.error(WORKBOOK_RUN_FIRST); return false }
  const fname = `${basename}.xlsx`
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = fname; a.click()
  URL.revokeObjectURL(url)
  toast.success(`Downloaded ${fname}`)
  return true
}

/** `outOfDate`: the stage's mark, shown here so one row never says it twice (the route's own sentence replaces it). */
export function ResultsWorkbookDownload({ outOfDate = false }: { outOfDate?: boolean }) {
  const projectName = useUIStore(s => s.projectName)
  const views = useWorkbookViews()
  const blocked = useWorkbookBlocked().data ?? null
  const storedExport = useWorkbookStoredExport().data
  const [busy, setBusy] = useState(false)
  const [staleNotice, setStaleNotice] = useState<string | null>(null)
  // No "click Run LOPF": a card cannot press the header's Run, so the Guided wording names the study.
  const reason = workbookBlock(views.data, WORKBOOK_DEFAULT, true, blocked)
  const run = async (stored = false) => {
    setBusy(true)
    try {
      if (await downloadResultsWorkbook(WORKBOOK_DEFAULT, stored, slugify(projectName))) setStaleNotice(null)
    } catch (e) {
      if (e instanceof WorkbookStaleError) setStaleNotice(e.message)
      else toast.error(exportFailureText(e))
    } finally { setBusy(false) }
  }
  return (
    <div className="flex flex-col gap-1" data-testid="results-workbook-download">
      <div className="flex flex-wrap items-center gap-2">
        <Btn type="button" disabled={busy || reason !== null} onClick={() => void run()}>
          <Download size={11} /> Download results workbook (.xlsx)
        </Btn>
        {outOfDate && !reason && !staleNotice && (
          <span data-testid="results-workbook-out-of-date" className="text-[11px] text-warn">Out of date</span>
        )}
      </div>
      {reason && (
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span data-testid="results-workbook-reason" className="text-warn">{reason}</span>
          {reason === blocked && storedExport && (
            <button type="button" data-testid="results-workbook-stored" disabled={busy} onClick={() => void run(true)}
              className="text-link underline underline-offset-2">Export the last run</button>
          )}
        </div>
      )}
      {staleNotice && (
        <div data-testid="results-workbook-stale" className="flex flex-wrap items-center gap-2 text-[11px]">
          <span role="status" className="text-warn">{staleNotice}</span>
          <button type="button" disabled={busy} onClick={() => void run(true)}
            className="text-link underline underline-offset-2">Export the last run</button>
        </div>
      )}
    </div>
  )
}
