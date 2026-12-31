// The results "Out of date" state after an input edit that follows a run. The backend serves the last run's
// own figures (200 with `X-Results-State: out_of_date`, provenance-graph 14): the Results page shows this band
// above them (`figures`). A run that kept no copy of its inputs has its figures withheld (204 with the header):
// this is then the empty state. One sentence, one next step: the Run control, offered the way "Not run yet"
// offers it. Shared by every results surface (Expert tables, Summary, Guided Results).
import { Btn } from './PageKit'
import { useOnlyRulesChanged } from '../hooks/useOnlyRulesChanged'
import { useProjectRun } from '../hooks/useProjectRun'
import { useUIStore } from '../store/uiStore'

/** Why and the next step, for a surface whose pill already says "Out of date". */
export const OUT_OF_DATE_REASON = 'The inputs changed after the last run. Run again to see the figures.'
export const OUT_OF_DATE_TEXT = `Out of date: ${OUT_OF_DATE_REASON.charAt(0).toLowerCase()}${OUT_OF_DATE_REASON.slice(1)}`
/** Why a figure shown out of date is still the last run's (provenance-graph 14), and the band above them. */
export const OUT_OF_DATE_FIGURES_REASON = 'These figures are from the last run, before your latest edits. Run again to update them.'
export const OUT_OF_DATE_FIGURES_TEXT = `Out of date: ${OUT_OF_DATE_FIGURES_REASON.charAt(0).toLowerCase()}${OUT_OF_DATE_FIGURES_REASON.slice(1)}`
/** The same two when no input changed: the app's own solve rules did (`only_rules_changed`). */
const RULES_CHANGED = 'Out of date: the app now solves this project more accurately.'
export const RULES_CHANGED_TEXT = `${RULES_CHANGED} Run again to see the figures.`
export const RULES_CHANGED_FIGURES_TEXT = `${RULES_CHANGED} These figures are from the last run. Run again to update them.`

/** The banner's action in each mode's own words (Guided never says "solve"): both run the dispatch solve the
 *  withheld figures come from, not the study (template-e2e 18). */
export const OUT_OF_DATE_ACTION = { expert: 'Run the solve', guided: 'Run the optimisation' } as const

export default function ResultsOutOfDate({ figures = false }: { figures?: boolean }) {
  const requestDispatchSolve = useUIStore(s => s.requestDispatchSolve)
  const guided = useUIStore(s => s.uiMode) !== 'expert'
  const busy = useProjectRun() != null
  const rulesOnly = useOnlyRulesChanged()
  const text = rulesOnly ? (figures ? RULES_CHANGED_FIGURES_TEXT : RULES_CHANGED_TEXT)
    : figures ? OUT_OF_DATE_FIGURES_TEXT : OUT_OF_DATE_TEXT
  return (
    <div data-state="stale" data-testid={figures ? 'results-out-of-date-band' : 'results-out-of-date'} role="status"
      className="flex flex-col gap-1.5 rounded-[8px] border border-border bg-bg-2 px-3 py-2.5">
      <p className="text-[12px] leading-snug text-muted">{text}</p>
      <Btn type="button" className="self-start" onClick={() => requestDispatchSolve()} disabled={busy}>
        {OUT_OF_DATE_ACTION[guided ? 'guided' : 'expert']}
      </Btn>
    </div>
  )
}

const asReason = (text: string) => {
  const reason = text.replace(/^Out of date: /, '')
  return `${reason.charAt(0).toUpperCase()}${reason.slice(1)}`
}

/** `OUT_OF_DATE_REASON` and `OUT_OF_DATE_FIGURES_REASON`, or what is true when no input changed. */
export function useOutOfDateReasons(): { reason: string; figures: string } {
  return useOnlyRulesChanged()
    ? { reason: asReason(RULES_CHANGED_TEXT), figures: asReason(RULES_CHANGED_FIGURES_TEXT) }
    : { reason: OUT_OF_DATE_REASON, figures: OUT_OF_DATE_FIGURES_REASON }
}
