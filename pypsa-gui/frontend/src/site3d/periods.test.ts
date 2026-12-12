import { describe, it, expect } from 'vitest'
import { hiddenKeys, periodLabel, periodYears } from './periods'

const rows: Record<string, { build_year: number }> = { 'Generator:a': { build_year: 0 }, 'Generator:b': { build_year: 2027 }, 'StorageUnit:c': { build_year: 2035 } }
const objs = [{ type: 'Generator', name: 'a' }, { type: 'Generator', name: 'b' }, { type: 'StorageUnit', name: 'c' }, { type: 'Load', name: 'l' }]
const rowOf = (t: string, n: string) => rows[`${t}:${n}`]

describe('site periods', () => {
  it('lists the distinct build years, existing first', () => {
    expect(periodYears(Object.values(rows))).toEqual([0, 2027, 2035])
    expect(periodYears([{ build_year: 0 }, {}])).toEqual([0])
    expect(periodLabel(0)).toBe('Existing')
    expect(periodLabel(2030)).toBe('2030')
  })
  it('hides what is built after the chosen period, and nothing for the last or no period', () => {
    expect([...hiddenKeys(objs, rowOf, 0)].sort()).toEqual(['Generator:b', 'StorageUnit:c'])
    expect([...hiddenKeys(objs, rowOf, 2030)]).toEqual(['StorageUnit:c'])
    expect(hiddenKeys(objs, rowOf, 2035).size).toBe(0)
    expect(hiddenKeys(objs, rowOf, null).size).toBe(0)
  })
})
