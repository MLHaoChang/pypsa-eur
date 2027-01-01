import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { NeverStop } from './NeverStop'

const rows = [
  { year: 2030, loadMw: 12, unit: 'MW', criticalShare: 0.5 },
  { year: 2035, loadMw: 20, unit: 'MW', criticalShare: 0 },
  { year: 2040, loadMw: 30, unit: 'MW', criticalShare: undefined },
]

describe('NeverStop', () => {
  it('shows known MW per year, distinguishes explicit zero from unavailable, and labels order read-only', () => {
    render(<NeverStop years={rows} order={['Example IT', 'Example cooling']} />)
    expect(screen.getByText('2030')).toBeTruthy()
    expect(screen.getByText('6 of 12 MW')).toBeTruthy()
    expect(screen.getByText(/0 of 20 MW/)).toBeTruthy()
    expect(screen.getByText(/not set/i)).toBeTruthy()
    expect(screen.getByText(/Example IT goes first/i)).toBeTruthy()
    expect(screen.getByText(/order.*not stored/i)).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('keeps different load units in separate year summaries', () => {
    render(<NeverStop years={[
      { year: 2030, loadMw: 5, unit: 'MW', criticalShare: 0.4 },
      { year: 2030, loadMw: 3, unit: 't/h', criticalShare: 0.5 },
    ]} order={[]} />)
    expect(screen.getByText('2 of 5 MW')).toBeTruthy()
    expect(screen.getByText('1.5 of 3 t/h')).toBeTruthy()
  })
})
