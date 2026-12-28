// The frequency cuts behind the figures below (engine check E8-35): cuts are fixed numbers found for the site as it
// was, so a design solved with older ones may be larger than needed. The sentences are the server's
// (`services/solver/cut_origin.py`), the same in the workbook, the report and the assistant's answers.
import { useProjectFlow } from '../hooks/useProjectFlow'

export default function FrequencyCutsNote() {
  const { flow } = useProjectFlow()
  const notes = flow?.sections?.find(s => s.section === 'results')?.frequency_cuts_notes ?? []
  if (notes.length === 0) return null
  return (
    <div role="status" data-testid="frequency-cuts-note"
      className="flex flex-col gap-1 rounded-[8px] border border-border bg-bg-2 px-3 py-2.5 text-[12px] leading-snug text-muted">
      {notes.map(note => <p key={note}>{note}</p>)}
    </div>
  )
}
