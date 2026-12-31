// After an input edit that follows a run, every results reader answers with `X-Results-State: out_of_date`:
// a 200 serving the last run's own figures, computed from the inputs it was solved with (provenance-graph 14),
// or a 204 when that run kept no copy of its inputs (a project saved before copies were kept), so its
// figures are withheld. A plain 204 (never run, or cleared) has no such header.
// The api client records which project last answered so, and whether figures came with it; the surfaces read
// it through `hooks/useResultsOutOfDate`, which also needs the project's flow to say the optimisation is out
// of date, so a never-run project, another project or a run that has since been repeated never shows it.
import { create } from 'zustand'
import { useUIStore } from './uiStore'

export const RESULTS_STATE_HEADER = 'x-results-state'
export const OUT_OF_DATE = 'out_of_date'

interface ResultsOutOfDateState {
  /** The project whose results reader last answered `out_of_date`; null when the last 204 said otherwise. */
  project: string | null
  /** Whether that answer served the last run's figures (a 200), not withheld them (a 204). */
  served: boolean
  set: (project: string | null, served?: boolean) => void
}

export const useResultsOutOfDateFlag = create<ResultsOutOfDateState>(set => ({
  project: null,
  served: false,
  set: (project, served = false) => set(s => (s.project === project && s.served === served ? s : { project, served })),
}))

/** Record what a results reader's answer says: a 200 or 204 with the header marks the open project out of date
 *  (served or withheld), any other 204 clears a withheld one. A 200 without the header, or a URL outside /results, says
 *  nothing: readers that keep their own figures (the investment case) answer so on a stale run too. */
export function noteResultsResponse(url: string | undefined, status: number, headers: unknown): void {
  if (status < 200 || status >= 300 || !url || !/(^|\/)results\//.test(url)) return
  const h = headers as { get?: (k: string) => unknown } | undefined
  const v = typeof h?.get === 'function' ? h.get(RESULTS_STATE_HEADER) : (headers as Record<string, unknown> | undefined)?.[RESULTS_STATE_HEADER]
  const flag = useResultsOutOfDateFlag.getState()
  if (v === OUT_OF_DATE) {
    // Once a reader served the run's figures they stay on screen, so a sibling reader that withholds (one
    // without a copy to read) does not take the band away from them.
    const project = useUIStore.getState().currentProject
    flag.set(project, status !== 204 || (flag.project === project && flag.served))
  } else if (status === 204 && !flag.served) flag.set(null)
  // A plain 204 from a reader with nothing of its own (an investment case or study never run) does not take
  // the band from served figures: the flow's verdict ends it once the run is current again.
}

/** Whether the figures a results surface shows are a stale run's (kept current by `useResultsOutOfDate`),
 *  so a CSV export says "Out of date" in it (`pages/results/shared.downloadCSV`, UX 42 on provenance-graph 14). */
export const csvExportMark = { outOfDate: false, rulesOnly: false }
/** The line an export starts with (a picture: ends with), null while the figures are current. */
export const outOfDateExportLine = (): string | null => !csvExportMark.outOfDate ? null
  : csvExportMark.rulesOnly ? RULES_CHANGED_EXPORT_LINE : OUT_OF_DATE_EXPORT_LINE
export const outOfDateFileName = (filename: string): string => filename.replace(/(\.[a-z]+)?$/i, '_out_of_date$1')
/** Starts with "# " so a reader's comment handling (pandas `comment="#"`, R `comment.char`) skips it (UX 42). */
export const OUT_OF_DATE_EXPORT_LINE = '# Out of date: these figures are from the last run, before your latest edits.'
export const RULES_CHANGED_EXPORT_LINE = '# Out of date: these figures are from the last run; the app now solves this project more accurately.'
