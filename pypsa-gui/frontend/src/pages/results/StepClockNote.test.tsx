import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { StepClockNote } from './StepClockNote'

afterEach(cleanup)

describe('StepClockNote', () => {
  const clock = (notes: string[]) => ({ step_hours: [3], stores_weight_hours: [3], notes })

  it('writes every note of the server, in order', () => {
    render(<StepClockNote clock={clock(['One.', 'Two.'])} testId="n" />)
    expect(screen.getByTestId('n').textContent).toBe('One. Two.')
  })

  it.each([null, undefined, clock([])])('shows nothing without a note', c => {
    render(<StepClockNote clock={c} testId="n" />)
    expect(screen.queryByTestId('n')).toBeNull()
  })
})
