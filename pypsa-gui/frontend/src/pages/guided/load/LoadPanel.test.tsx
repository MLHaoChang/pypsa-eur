import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StepDrafts, StepDraftScope } from '../shell/stepDraft'
import { LoadPanel } from './LoadPanel'

const load = { name: 'Example IT', bus: 'Example bus', carrier: 'AC', p_set: 12, q_set: 0, sign: -1 }
const props = { load, readOnly: false, onClose: vi.fn(), onUpdate: vi.fn(), onRemove: vi.fn() }
function open(readOnly = false) {
  return render(<StepDrafts><StepDraftScope id={3}><LoadPanel {...props} readOnly={readOnly} /></StepDraftScope></StepDrafts>)
}

describe('LoadPanel', () => {
  it('shows the supplied native load data and labels unsupported decisions as unavailable', () => {
    open()
    expect(screen.getByRole('heading', { name: 'Example IT' })).toBeTruthy()
    expect(screen.getByText(/Bus: Example bus/)).toBeTruthy()
    expect(screen.getByText('12 MW')).toBeTruthy()
    expect(screen.getByText(/critical share per year is not stored for a native load/i)).toBeTruthy()
    expect(screen.getByText(/wait duration and load order are not stored/i)).toBeTruthy()
  })

  it('retains a draft name under the current step scope and submits only a native name change', () => {
    const onUpdate = vi.fn()
    const view = render(<StepDrafts><StepDraftScope id={3}><LoadPanel {...props} onUpdate={onUpdate} /></StepDraftScope></StepDrafts>)
    fireEvent.change(screen.getByLabelText('Load name'), { target: { value: 'Example IT renamed' } })
    view.rerender(<StepDrafts><StepDraftScope id={3}><LoadPanel {...props} onUpdate={onUpdate} /></StepDraftScope></StepDrafts>)
    expect((screen.getByLabelText('Load name') as HTMLInputElement).value).toBe('Example IT renamed')
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(onUpdate).toHaveBeenCalledWith('Example IT', { name: 'Example IT renamed' })
  })

  it('shows fields read-only and refuses writes when the project is view-only', () => {
    open(true)
    expect((screen.getByLabelText('Load name') as HTMLInputElement).readOnly).toBe(true)
    expect((screen.getByRole('button', { name: 'Save name' }) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByRole('button', { name: 'Remove this load' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/view only/i)).toBeTruthy()
  })
})
