// dc-expert 02/08: what an out-of-date study sized and the adequacy figures leave out. The sentence is
// the backend's (`study_solve.left_out_text`), printed as it comes: never put together here.
import { useState } from 'react'

export interface LeftOut {
  state: string
  units: { name: string; component: string; study_size: number; unit: string }[]
  /** The sentence naming every unit. */
  text: string
  /** With more than five units: the sentence naming the first five and counting the rest. */
  short_text?: string
}

export default function LeftOutLine({ leftOut, testId }: { leftOut: LeftOut | null | undefined; testId: string }) {
  const [all, setAll] = useState(false)
  if (!leftOut) return null
  const folded = !all && !!leftOut.short_text
  return (
    <p className="text-[10.5px] text-muted" data-testid={testId}>
      {folded ? leftOut.short_text : leftOut.text}
      {folded && (
        <>
          {' '}
          <button type="button" onClick={() => setAll(true)}
            className="text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
            Show all
          </button>
        </>
      )}
    </p>
  )
}
