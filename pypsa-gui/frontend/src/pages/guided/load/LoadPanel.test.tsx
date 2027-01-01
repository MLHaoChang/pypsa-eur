import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StepDrafts, StepDraftScope } from '../shell/stepDraft'
import { LoadPanel } from './LoadPanel'

const load = { name: 'Example IT', bus: 'Example bus', carrier: 'AC', p_set: 12, q_set: 0, sign: -1 }
const props = { load, readOnly: false, onClose: vi.fn(), onUpdate: vi.fn(), onRemove: vi.fn(), verifyCurrent: () => true, dependencyInfo: undefined }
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
    expect(onUpdate).toHaveBeenCalledWith('Example IT', { name: 'Example IT renamed', bus: 'Example bus' })
  })

  it('asks with honest dependency wording and keeps the load by default', () => {
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Remove this load' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(screen.getByText(/dependency information is unavailable/i)).toBeTruthy()
    const keep = screen.getByRole('button', { name: 'Keep this load' })
    expect(document.activeElement).toBe(keep)
    fireEvent.click(keep)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(props.onRemove).not.toHaveBeenCalled()
  })

  it('verifies the caller snapshot immediately before rename submission', () => {
    const verifyCurrent = vi.fn(() => false)
    const onUpdate = vi.fn()
    render(<StepDrafts><StepDraftScope id={3}><LoadPanel {...props} verifyCurrent={verifyCurrent} onUpdate={onUpdate} /></StepDraftScope></StepDrafts>)
    fireEvent.change(screen.getByLabelText('Load name'), { target: { value: 'Changed' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(verifyCurrent).toHaveBeenCalledOnce()
    expect(onUpdate).not.toHaveBeenCalled()
  })

  it('shows fields read-only and refuses writes when the project is view-only', () => {
    open(true)
    expect((screen.getByLabelText('Load name') as HTMLInputElement).readOnly).toBe(true)
    expect(screen.getByRole('button', { name: 'Save name' }).getAttribute('aria-disabled')).toBe('true')
    expect(screen.getByRole('button', { name: 'Remove this load' }).getAttribute('aria-disabled')).toBe('true')
    expect(screen.getAllByText(/view only/i).length).toBeGreaterThan(0)
  })
})
