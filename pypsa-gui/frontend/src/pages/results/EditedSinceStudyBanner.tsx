import { EDITED_TEXT } from '../hubDesign/cards/ResultsCard'

/** The Energy Hub results card's amber "edited since this study" line, for the
 *  frontier, MC and margin-loop panels (LC-41). Shown only on `true`: `null`
 *  means running or no captured revision, which is not a stale claim.
 *  `solveNote`: the backend's sentence about the solve the record measured. It takes
 *  the line's place (one notice per slot), muted when the record is not known to be stale.
 *  `note` comes first: a reason the figures may be wrong is never hidden behind it. */
export function EditedSinceStudyBanner({ edited, note, solveNote, marksChanged, testId }: {
  edited: boolean | null | undefined
  /** The server's own reason (`out_of_date_note`), shown instead of the edited line. */
  note?: string | null
  solveNote?: string
  /** The critical marks the study asked about were changed since (`sites_marked`). */
  marksChanged?: boolean
  testId: string
}) {
  if (solveNote && edited !== true) {
    return <p data-testid={testId} className="mx-3 my-1 text-[10.5px] text-muted">{solveNote}</p>
  }
  if (edited !== true) return null
  return (
    <div className="mx-3 my-1">
      <p data-testid={testId}
        className="rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] text-warn">
        {note ? `Out of date: ${note}` : solveNote ?? EDITED_TEXT}
        {marksChanged ? ' Since then, the critical buses have changed.' : null}
      </p>
    </div>
  )
}
