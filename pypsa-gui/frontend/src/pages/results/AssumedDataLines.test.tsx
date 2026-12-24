import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { AssumedDataLines } from './AssumedDataLines'
import { readAssumedData } from './assumedData'

afterEach(() => cleanup())

describe('AssumedDataLines', () => {
  it('shows nothing when every machine has failure data', () => {
    const { container } = render(<AssumedDataLines testId="x" />)
    expect(container.textContent).toBe('')
  })

  it('puts the supply without failure data first, in the warning colour, then the notes', () => {
    render(<AssumedDataLines testId="x" noData="Solar has none." said={{ notes: ['A.', 'B.'] }} />)
    expect(screen.getByTestId('x').textContent).toBe('Solar has none.A.B.')
    expect(screen.getByTestId('x-none').className).toContain('text-warn')
  })
})

describe('what the hours leave out', () => {
  it('stands on every result, without assumed failure data too', () => {
    render(<AssumedDataLines testId="x" notCounted={['No gas line.', 'No production.']} />)
    expect(screen.getByTestId('x').textContent).toBe('No gas line.No production.')
  })
  it('is read from a stored study as text only', () => {
    expect(readAssumedData({ not_counted: ['G', 3, ''] }).notCounted).toEqual(['G'])
    expect(readAssumedData({ not_counted: 'G' }).notCounted).toEqual([])
  })
})

describe('readAssumedData', () => {
  it('reads only text from a stored study', () => {
    expect(readAssumedData({ assumed_ranges: { text: 'T', figure: 'F', notes: ['n', 3] }, no_failure_data: { text: 'N' } }))
      .toEqual({ said: { text: 'T', figure: 'F', notes: ['n'] }, noData: 'N', holds: null, reachedIf: null, notCounted: [] })
    expect(readAssumedData({ no_failure_data: { text: 'N', holds: true } })).toEqual({ said: null, noData: null, holds: 'N', reachedIf: null, notCounted: [] })
    const gas = (reached_if: unknown, holds = true) => readAssumedData({ no_failure_data: { text: 'N', holds, reached_if } }).reachedIf
    expect([gas('Reached, if'), gas(3), gas('Reached, if', false)]).toEqual(['Reached, if', null, null])
    for (const bad of [null, {}, { assumed_ranges: 'x', no_failure_data: 3 }, { assumed_ranges: { figure: {} } }]) {
      expect(readAssumedData(bad as Record<string, unknown> | null)).toEqual({ said: null, noData: null, holds: null, reachedIf: null, notCounted: [] })
    }
  })
})
