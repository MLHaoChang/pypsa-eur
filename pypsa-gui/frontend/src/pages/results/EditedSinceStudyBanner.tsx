import { EDITED_TEXT } from '../hubDesign/cards/ResultsCard'

/** The Energy Hub results card's amber "edited since this study" line, for the
 *  frontier, MC and margin-loop panels (LC-41). Shown only on `true`: `null`
 *  means running or no captured revision, which is not a stale claim.
 *  `note`: a sentence of the backend's that takes the line's place (one notice
 *  per slot), muted when the record is not known to be stale. */
export function EditedSinceStudyBanner({ edited, note, testId }: {
  edited: boolean | null | undefined
  note?: string
  testId: string
}) {
  if (note && edited !== true) {
    return <p data-testid={testId} className="mx-3 my-1 text-[10.5px] text-muted">{note}</p>
  }
  if (edited !== true) return null
  return (
    <div className="mx-3 my-1">
      <p data-testid={testId}
        className="rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] text-warn">
        {note ?? EDITED_TEXT}
      </p>
    </div>
  )
}
