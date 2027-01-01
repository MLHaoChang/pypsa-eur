import { describe, expect, it } from 'vitest'
import {
  criticalLoadAtYear,
  criticalShareFromMw,
  criticalShareFromPercent,
  firstCriticalLoadViolation,
  moveLoad,
  splitLoad,
} from './criticalLoad'

describe('critical load quantities', () => {
  it('keeps MW and percent as two views of the same quantity', () => {
    const byMw = criticalShareFromMw(12, 3)
    expect(byMw).toEqual({ mw: 3, percent: 25 })
    expect(criticalShareFromPercent(12, 25)).toEqual(byMw)
    expect(criticalShareFromPercent(12, 25).mw).toBe(3)
  })

  it('distinguishes unset, zero, and a known critical load', () => {
    expect(criticalLoadAtYear(12, undefined)).toEqual({ state: 'unknown' })
    expect(criticalLoadAtYear(12, 0)).toEqual({ state: 'known', mw: 0, percent: 0 })
    expect(criticalLoadAtYear(12, 0.25)).toEqual({ state: 'known', mw: 3, percent: 25 })
    expect(criticalLoadAtYear(12, 'invalid' as unknown as number)).toEqual({ state: 'unknown' })
  })

  it('names the first year whose critical MW exceeds that year load', () => {
    expect(firstCriticalLoadViolation([
      { year: 2027, loadMw: 10, criticalMw: 8 },
      { year: 2030, loadMw: 12, criticalMw: 12.01 },
      { year: 2035, loadMw: 20, criticalMw: 25 },
    ])).toBe(2030)
    expect(firstCriticalLoadViolation([{ year: 2027, loadMw: 10, criticalMw: 10 }])).toBeNull()
  })

  it('splits every valid load into nonnegative parts that sum to the original', () => {
    const cases = [
      { loadMw: 12, criticalMw: 3 },
      { loadMw: 0, criticalMw: 0 },
      { loadMw: 0.001, criticalMw: 0.0004 },
      { loadMw: 987.654, criticalMw: 123.456 },
    ]
    for (const sample of cases) {
      const split = splitLoad(sample.loadMw, sample.criticalMw)
      expect(split).toEqual({ mustStayOnMw: sample.criticalMw, canWaitMw: 0, canSwitchOffMw: sample.loadMw - sample.criticalMw })
      expect(split.mustStayOnMw + split.canWaitMw + split.canSwitchOffMw).toBeCloseTo(sample.loadMw, 10)
      expect(Object.values(split).every(value => value >= 0)).toBe(true)
    }
  })

  it('moves load order by one position and preserves unaffected items', () => {
    expect(moveLoad(['A', 'B', 'C'], 1, -1)).toEqual(['B', 'A', 'C'])
    expect(moveLoad(['A', 'B', 'C'], 1, 1)).toEqual(['A', 'C', 'B'])
    expect(moveLoad(['A', 'B', 'C'], 0, -1)).toEqual(['A', 'B', 'C'])
    expect(moveLoad(['A', 'B', 'C'], 2, 1)).toEqual(['A', 'B', 'C'])
  })
})
