import { describe, expect, it } from 'vitest'
import type { EhReadiness } from '../../api/simulation'
import { frontRunBlocked, frontRunLoss, frontRunStages } from './frontRun'

const rd = (rows: Array<[string, string, string?]>) => ({
  stages: rows.map(([stage, prediction, reason]) => ({ stage, prediction, solves: 1, basis: 'exact', reason: reason ?? null })),
}) as unknown as EhReadiness

describe('frontRunStages', () => {
  it('appends the front once to the requested default stages', () => {
    expect(frontRunStages(rd([['apply_pack', 'run'], ['ens_solve', 'run'], ['frontier', 'not_requested'],
      ['mc_certify', 'run'], ['fmea_top', 'skipped_budget']])))
      .toEqual(['apply_pack', 'ens_solve', 'mc_certify', 'fmea_top', 'front'])
  })
  it('never adds the front twice when it is already requested', () => {
    expect(frontRunStages(rd([['apply_pack', 'run'], ['ens_solve', 'run'], ['front', 'run']])))
      .toEqual(['apply_pack', 'ens_solve', 'front'])
  })
  it('waits for readiness', () => { expect(frontRunStages(null)).toBeNull() })
})

describe('frontRunLoss', () => {
  const stored = [
    { stage: 'ens_solve', status: 'run' }, { stage: 'mc_certify', status: 'run' },
    { stage: 'fmea_top', status: 'skipped' }, { stage: 'redundancy', status: 'run' },
  ] as const
  it('names each stage the stored study ran that the run with the front would not', () => {
    expect(frontRunLoss([...stored], rd([['ens_solve', 'run'], ['front', 'run'], ['mc_certify', 'skipped_budget'],
      ['fmea_top', 'skipped_budget'], ['redundancy', 'run']])))
      .toEqual(['checks reliability over many sampled years'])
  })
  it('is empty when every stored stage still runs, or either side is unknown', () => {
    expect(frontRunLoss([...stored], rd([['ens_solve', 'run'], ['mc_certify', 'run'], ['redundancy', 'run']]))).toEqual([])
    expect(frontRunLoss(undefined, rd([]))).toEqual([])
    expect(frontRunLoss([...stored], null)).toEqual([])
  })
})

describe('frontRunBlocked', () => {
  it('reads the front row', () => {
    expect(frontRunBlocked(rd([['front', 'run']]))).toBeNull()
    expect(frontRunBlocked(rd([['front', 'skipped_budget', 'budget leaves room for fewer than two points']])))
      .toBe('The front cannot run: budget leaves room for fewer than two points.')
    // A real readiness reason composes into one clean sentence: no "..", one colon.
    const s = frontRunBlocked(rd([['front', 'skipped_budget', 'budget leaves room for fewer than two points.']]))!
    expect(s).toBe('The front cannot run: budget leaves room for fewer than two points.')
    expect(s).not.toContain('..')
    expect(s.split(':').length).toBe(2)
    expect(frontRunBlocked(null)).toBeNull()
  })
})
