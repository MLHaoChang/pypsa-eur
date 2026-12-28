import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StoredResultsDialog, storedResultsQuestion } from './StoredResultsDialog'

const refused = (detail: unknown) => ({ response: { status: 409, data: { detail } } })
const MESSAGE = 'Project “P” has stored results that the open network does not have: lost load.'

describe('the question before stored results are removed', () => {
  it('reads only its own refusal', () => {
    expect(storedResultsQuestion(refused({ error_kind: 'stored_results_replaced', message: MESSAGE, results: ['lost load'] }), 'P'))
      .toEqual({ name: 'P', message: MESSAGE, results: ['lost load'] })
    expect(storedResultsQuestion(refused({ error_kind: 'study_in_flight', message: 'x' }), 'P')).toBeNull()
    expect(storedResultsQuestion(refused('already exists'), 'P')).toBeNull()
    expect(storedResultsQuestion(new Error('offline'), 'P')).toBeNull()
  })

  it('shows the server’s sentence; Cancel and yes each do their own thing', () => {
    const yes = vi.fn()
    const no = vi.fn()
    render(<StoredResultsDialog question={{ name: 'P', message: MESSAGE, results: ['lost load'] }} onConfirm={yes} onCancel={no} onSaveAs={vi.fn()} />)
    expect(screen.getByText(MESSAGE)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(no).toHaveBeenCalledOnce()
    expect(yes).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Save and remove results' }))
    expect(yes).toHaveBeenCalledWith('P')
  })
})
