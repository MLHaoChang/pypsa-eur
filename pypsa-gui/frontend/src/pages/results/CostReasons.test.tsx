import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { CostReasons } from './CostReasons'

afterEach(cleanup)

describe('CostReasons', () => {
  it('says each reason once, whatever the number of rows', () => {
    render(<CostReasons testId="t" rows={[
      { cost_reason: 'solved one period at a time' }, { cost_reason: null }, {},
      { cost_reason: 'solved one period at a time' }, { cost_reason: 'no finite objective' },
    ]} />)
    expect(screen.getByTestId('t').textContent)
      .toBe('Cost not established: solved one period at a time. Cost not established: no finite objective.')
  })

  it('shows nothing where every row has its cost', () => {
    render(<CostReasons testId="t" rows={[{ cost_reason: null }, {}]} />)
    expect(screen.queryByTestId('t')).toBeNull()
  })
})
