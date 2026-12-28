import { create } from 'zustand'
import { ConfirmDialog } from './ConfirmDialog'

// The save refused with `stored_results_replaced`: the project of that name has
// result tables that the open network does not have. The user's yes repeats the
// save with `replaceResults`; until then the server has written nothing.
export interface StoredResultsQuestion { name: string; message: string }

/** The question in a refused save, or null when it was refused for another reason. */
export function storedResultsQuestion(e: unknown, name: string): StoredResultsQuestion | null {
  const detail = (e as { response?: { data?: { detail?: { error_kind?: unknown; message?: unknown } } } })?.response?.data?.detail
  if (detail?.error_kind !== 'stored_results_replaced') return null
  return { name, message: String(detail.message ?? '') }
}

export function StoredResultsDialog({ question, onConfirm, onCancel }: {
  question: StoredResultsQuestion | null
  onConfirm: (name: string) => void
  onCancel: () => void
}) {
  if (!question) return null
  return (
    <ConfirmDialog
      open
      danger
      title="Remove the stored results?"
      message={question.message}
      confirmLabel="Save and remove results"
      onConfirm={() => onConfirm(question.name)}
      onCancel={onCancel}
    />
  )
}

// The same refusal in a save that runs before the open network is left or replaced.
type Leaving = StoredResultsQuestion & { answer: (leave: boolean) => void }
const useLeaving = create<{ leaving: Leaving | null }>(() => ({ leaving: null }))

/** Ask whether to go on without saving. An earlier unanswered question counts as "stay". */
export function askLeaveUnsaved(question: StoredResultsQuestion): Promise<boolean> {
  useLeaving.getState().leaving?.answer(false)
  return new Promise(resolve => {
    useLeaving.setState({ leaving: { ...question, answer: leave => { useLeaving.setState({ leaving: null }); resolve(leave) } } })
  })
}

/** Rendered once, from App.tsx: a project switch can start on any surface. */
export function LeaveUnsavedHost() {
  const leaving = useLeaving(s => s.leaving)
  if (!leaving) return null
  return (
    <ConfirmDialog
      open
      danger
      title={`Leave “${leaving.name}” without saving?`}
      message={`The open network was not saved. ${leaving.message} If you leave now, unsaved changes to the open network are lost and the stored results stay.`}
      confirmLabel="Leave without saving"
      onConfirm={() => leaving.answer(true)}
      onCancel={() => leaving.answer(false)}
    />
  )
}
