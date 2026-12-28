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
