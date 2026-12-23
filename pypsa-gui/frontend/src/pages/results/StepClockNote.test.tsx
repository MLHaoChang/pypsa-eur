import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { countsPartSteps, StepClockNote, type StepClock } from './StepClockNote'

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

  it.each(['text', 5, true, { a: 1 }, [null, 4]])('reads a record that holds %j instead', odd => {
    const c = { step_hours: odd, stores_weight_hours: odd, notes: odd } as unknown as StepClock
    render(<StepClockNote clock={c} testId="n" />)
    expect(screen.queryByTestId('n')).toBeNull()
    expect(countsPartSteps(c)).toBe(Array.isArray(odd))
  })
})
