import { describe, expect, it } from 'vitest'
import { rowNote, rowSolveWords, solveWords, stopWords } from './solveWords'

describe('solveWords', () => {
  it.each(['optimal', 'ok', 'lopf+ac_pf_ok', 'ac_pf_ok'])('reads %s as solved', c => {
    expect(solveWords(c)).toBe('solved')
  })

  it('reads the optimisation\'s own condition, before ";"', () => {
    expect(solveWords('optimal; ac_pf_failed: did not converge')).toBe('solved')
    expect(solveWords('infeasible; ac_pf_failed: skipped')).toBe('has no feasible answer')
  })

  it('keeps the words of a solve that did not succeed', () => {
    expect(solveWords('infeasible')).toBe('has no feasible answer')
    expect(solveWords('suboptimal')).toBe('did not converge')
    expect(solveWords('time_limit')).toBe('hit the time limit')
    expect(solveWords('terminated_by_limit')).toBe('stopped at a solver limit')
  })

  it('reads a stop that also names its windows or its gap', () => {
    expect(solveWords('time_limit: 2 of 5 windows stopped before the optimum')).toBe('hit the time limit')
    expect(solveWords('terminated_by_limit (gap 0.31)')).toBe('stopped at a solver limit')
  })

  it('says "did not solve" for an unknown or missing condition', () => {
    expect(solveWords('warning')).toBe('did not solve')
    expect(solveWords('')).toBe('did not solve')
    expect(solveWords(null)).toBe('did not solve')
  })
})

describe('stopWords', () => {
  it('names the limit, and the gap where there is one', () => {
    expect(stopWords('time_limit')).toBe('hit the time limit')
    expect(stopWords('terminated_by_limit (gap 0.314)')).toBe('stopped at a solver limit, and the cheapest plan may cost up to 31 % less than the one it had found')
    expect(stopWords('time_limit (gap 1.4)')).toBe('hit the time limit')
    expect(stopWords('time_limit (gap 0)')).toBe('hit the time limit')
    expect(stopWords('operational_window_failed: window 2: iteration_limit')).toBe('hit the iteration limit')
  })

  it('is null for any other ending', () => {
    for (const c of ['optimal', 'infeasible', '', null, undefined]) expect(stopWords(c)).toBeNull()
  })
})

describe('rowSolveWords', () => {
  it('puts a stop in plain words and leaves every other row as it was', () => {
    const words = (solve_status: string, condition: string | null) =>
      rowSolveWords({ solve_status, condition })
    expect(words('warning', 'time_limit')).toBe('no result: hit the time limit')
    expect(words('ok', 'optimal')).toBe('ok (optimal)')
    expect(words('infeasible', 'infeasible')).toBe('infeasible')
    expect(words('ok', null)).toBe('ok')
  })

  it('never reads an unclear answer as no plan, and says when it was solved again', () => {
    const unclear = { solve_status: 'warning', condition: 'infeasible_or_unbounded' }
    const again = { ...unclear, presolve_off: true }
    const own = 'no result: infeasible or unbounded'
    expect(rowSolveWords(unclear)).toBe(own)
    expect(rowSolveWords(unclear, unclear)).toBe(own)
    expect(rowSolveWords(unclear, again)).toBe(`${own}, solved again below`)
    expect(rowSolveWords(again, again)).toBe(own)
  })
})

describe('rowNote', () => {
  it('names a second solve and a reused plan', () => {
    const second = 'Solved again, because the first answer did not say whether a plan exists'
    expect(rowNote({ plateau: false })).toBe('')
    expect(rowNote({ plateau: true })).toBe('plateau (metrics reused)')
    expect(rowNote({ plateau: false, presolve_off: true })).toBe(second)
    expect(rowNote({ plateau: true, presolve_off: true })).toBe(`${second}; plateau (metrics reused)`)
  })
})
