import { describe, expect, it } from 'vitest'
import { depreciationName } from './depreciationWords'

describe('depreciationName', () => {
  it('names each known form', () => {
    expect(depreciationName('afa_10')).toBe('Straight-line over 10 years, pro rata by month from the commercial operation date')
    expect(depreciationName('macrs_5')).toContain('MACRS, 5 years')
    expect(depreciationName('sl_1')).toBe('Straight-line over 1 year, half-year convention')
    expect(depreciationName('db_0.25_8')).toContain('Declining balance at 25 %')
    expect(depreciationName('cca_43.1.1')).toBe('Canadian CCA, class 43.1.1')
  })
  it('gives no name to an unknown or empty code', () => {
    expect(depreciationName('')).toBeNull()
    expect(depreciationName('zzz')).toBeNull()
  })
})
