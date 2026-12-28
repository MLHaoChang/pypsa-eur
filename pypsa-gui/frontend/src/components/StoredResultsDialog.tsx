import { useState } from 'react'
import { create } from 'zustand'
import { ConfirmDialog } from './ConfirmDialog'
import { SaveNameModal } from './SaveNameModal'

// The save refused with `stored_results_replaced`: the project of that name has
// result tables that the open network does not have. The user's yes repeats the
// save with `replaceResults`; until then the server has written nothing.
/** Where the refused save shows without the question (`saveHeldForResults` in uiStore). */
export const NOT_SAVED_FOR_RESULTS = 'Not saved: saving would remove stored results. Choose Save to decide.'

export interface StoredResultsQuestion { name: string; message: string; results: string[] }

/** The question in a refused save, or null when it was refused for another reason. */
export function storedResultsQuestion(e: unknown, name: string): StoredResultsQuestion | null {
  const detail = (e as { response?: { data?: { detail?: { error_kind?: unknown; message?: unknown; results?: unknown } } } })?.response?.data?.detail
  if (detail?.error_kind !== 'stored_results_replaced') return null
  return { name, message: String(detail.message ?? ''), results: Array.isArray(detail.results) ? detail.results.map(String) : [] }
}

/** One of the two questions below, with the way out that keeps everything: a free name to save under. */
function QuestionOrName({ name, onSaveAs, ...dialog }: {
  name: string
  title: string
  message: string
  confirmLabel: string
  onConfirm: () => void
  onCancel: () => void
  onSaveAs: (name: string) => void
}) {
  const [naming, setNaming] = useState(false)
  if (naming) return <SaveNameModal initial={`${name}_copy`} onlyFreeName onSave={onSaveAs} onClose={() => setNaming(false)} />
  return (
    <ConfirmDialog
      open
      danger
      alternative={{ label: 'Save under another name…', onClick: () => setNaming(true) }}
      {...dialog}
    />
  )
}

export function StoredResultsDialog({ question, onConfirm, onCancel, onSaveAs }: {
  question: StoredResultsQuestion | null
  onConfirm: (name: string) => void
  onCancel: () => void
  onSaveAs: (name: string) => void
}) {
  if (!question) return null
  return (
    <QuestionOrName
      name={question.name}
      title="Remove the stored results?"
      message={question.message}
      confirmLabel="Save and remove results"
      onConfirm={() => onConfirm(question.name)}
      onCancel={onCancel}
      onSaveAs={onSaveAs}
    />
  )
}

// The same refusal in a save that runs before the open network is left or replaced.
type LeaveAnswer = 'leave' | 'stay' | { saveAs: string }
type Leaving = StoredResultsQuestion & { answer: (a: LeaveAnswer) => void }
const useLeaving = create<{ leaving: Leaving | null }>(() => ({ leaving: null }))

/** Ask whether to go on without saving. An earlier unanswered question counts as "stay". */
export function askLeaveUnsaved(question: StoredResultsQuestion): Promise<LeaveAnswer> {
  useLeaving.getState().leaving?.answer('stay')
  return new Promise(resolve => {
    useLeaving.setState({ leaving: { ...question, answer: a => { useLeaving.setState({ leaving: null }); resolve(a) } } })
  })
}

/** Rendered once, from App.tsx: a project switch can start on any surface. */
export function LeaveUnsavedHost() {
  const leaving = useLeaving(s => s.leaving)
  if (!leaving) return null
  const { name, results, answer } = leaving
  // The server sends ["stored results"] for a file that it could not read.
  const named = results.length && results[0] !== 'stored results' ? `: ${results.join(', ')}` : ''
  return (
    <QuestionOrName
      name={name}
      title={`Leave “${name}” without saving?`}
      message={`The open network was not saved, because saving it as “${name}” would remove that project's stored results${named}. `
        + 'If you leave now, those results stay and the unsaved changes to the open network are lost. '
        + 'To keep both, save under another name first.'}
      confirmLabel="Leave without saving"
      onConfirm={() => answer('leave')}
      onCancel={() => answer('stay')}
      onSaveAs={saveAs => answer({ saveAs })}
    />
  )
}
