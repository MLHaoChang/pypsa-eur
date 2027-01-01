// The frequency cuts behind the figures below (engine check E8-35): cuts are fixed numbers found for the site as it
// was, so a design solved with older ones may be larger than needed. The sentences are the server's
// (`services/solver/cut_origin.py`), the same in the workbook, the report and the assistant's answers.
import { useProjectFlow } from '../hooks/useProjectFlow'
import { openIslandInExpertFrom } from '../layout/flowNavigation'

/** What a frequency cut is, once per place that names one (UX 68; `cut_origin.MEANING`). */
export const CUTS_MEANING = 'Frequency cuts: extra reserve or inertia that the solve must keep in single hours, '
  + 'so that the frequency holds when the site runs without the grid.'

export default function FrequencyCutsNote() {
  const { flow } = useProjectFlow()
  const [solved, ...more] = flow?.sections?.find(s => s.section === 'results')?.frequency_cuts_notes ?? []
  if (!solved) return null
  return (
    <div role="status" data-testid="frequency-cuts-note"
      className="flex flex-col gap-1 rounded border border-warn/50 bg-warn/10 px-3 py-2 text-[12px] leading-snug text-warn">
      <p>{solved}</p>
      {[...more, CUTS_MEANING].map(line => <p key={line} className="text-[11.5px] text-muted">{line}</p>)}
      <button type="button" className="self-start text-link underline underline-offset-2"
        onClick={() => openIslandInExpertFrom('Results')}>
        Open Frequency cuts ›
      </button>
    </div>
  )
}
