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
    expect(criticalShareFromPercent(12, 25)?.mw).toBe(3)
    const fullShare = criticalShareFromPercent(0.007, 100)!
    expect(fullShare.mw).toBe(0.007)
    expect(criticalShareFromMw(0.007, fullShare.mw)).toEqual(fullShare)
    expect(criticalShareFromMw(12, 12.01)).toBeNull()
    expect(criticalShareFromMw(1, 1 + Number.EPSILON)).toBeNull()
    expect(criticalShareFromPercent(12, 100.01)).toBeNull()
    expect(criticalShareFromPercent(0, 0)).toEqual({ mw: 0, percent: 0 })
    expect(criticalShareFromPercent(Number.MAX_VALUE, 100)).toEqual({ mw: Number.MAX_VALUE, percent: 100 })
    expect(criticalShareFromPercent(100, Number.MIN_VALUE)).toEqual({ mw: Number.MIN_VALUE, percent: Number.MIN_VALUE })
    expect(criticalShareFromMw(Number.MIN_VALUE, Number.MIN_VALUE)).toEqual({ mw: Number.MIN_VALUE, percent: 100 })
  })

  it('distinguishes unset, zero, known, and unsupported persisted shares', () => {
    expect(criticalLoadAtYear(12, undefined)).toEqual({ state: 'unknown' })
    expect(criticalLoadAtYear(12, 0)).toEqual({ state: 'known', mw: 0, percent: 0 })
    expect(criticalLoadAtYear(12, 0.25)).toEqual({ state: 'known', mw: 3, percent: 25 })
    for (const unsupported of [NaN, Infinity, -0.1, 1.01]) {
      expect(criticalLoadAtYear(12, unsupported)).toEqual({ state: 'unknown' })
    }
    expect(criticalLoadAtYear(-1, 0.5)).toEqual({ state: 'unknown' })
  })

  it('names the first chronological year whose critical MW exceeds its load', () => {
    expect(firstCriticalLoadViolation([
      { year: 2035, loadMw: 20, criticalMw: 25 },
      { year: 2030, loadMw: 12, criticalMw: 12.01 },
      { year: 2027, loadMw: 10, criticalMw: 8 },
    ])).toBe(2030)
    expect(firstCriticalLoadViolation([{ year: 2027, loadMw: 10, criticalMw: 10 }])).toBeNull()
    expect(firstCriticalLoadViolation([{ year: 2027, loadMw: 10, criticalMw: 10 + Number.EPSILON }])).toBeNull()
    expect(firstCriticalLoadViolation([{ year: 2027, loadMw: 0, criticalMw: 0.1 }])).toBe(2027)
    expect(firstCriticalLoadViolation([{ year: 2028, loadMw: 0, criticalMw: Number.MIN_VALUE }])).toBe(2028)
    expect(firstCriticalLoadViolation([{ year: 2029, loadMw: 1e-20, criticalMw: 1.001e-20 }])).toBe(2029)
    expect(firstCriticalLoadViolation([{ year: 2030, loadMw: 1, criticalMw: 1 + Number.EPSILON }])).toBe(2030)
  })

  it('splits seeded finite loads into nonnegative parts summing to the original', () => {
    const random = seededRandom(6101)
    const cases = [
      { loadMw: 12, criticalMw: 3 }, { loadMw: 0, criticalMw: 0 },
      { loadMw: 0.001, criticalMw: 0.0004 }, { loadMw: 987.654, criticalMw: 123.456 },
      ...Array.from({ length: 64 }, () => {
        const loadMw = random() * 10_000
        return { loadMw, criticalMw: random() * loadMw }
      }),
    ]
    for (const sample of cases) {
      const split = splitLoad(sample.loadMw, sample.criticalMw, { kind: 'switch-off' })
      expect(split).toEqual({ state: 'known', mustStayOnMw: sample.criticalMw, canWaitMw: 0, canSwitchOffMw: sample.loadMw - sample.criticalMw })
      if (split.state !== 'known') throw new Error('Expected a known switch-off split')
      expect(Math.abs(split.mustStayOnMw + split.canWaitMw + split.canSwitchOffMw - sample.loadMw))
        .toBeLessThanOrEqual(Number.EPSILON * Math.max(1, sample.loadMw) * 2)
      expect(Object.values(split).filter((value): value is number => typeof value === 'number').every(value => Number.isFinite(value) && value >= 0)).toBe(true)
    }
    expect(() => splitLoad(1, 1.1, { kind: 'switch-off' })).toThrow(RangeError)
    expect(() => splitLoad(Infinity, 0, { kind: 'switch-off' })).toThrow(RangeError)
    expect(splitLoad(10, 2)).toEqual({ state: 'unknown', mustStayOnMw: 2 })
    expect(splitLoad(10, 2, { kind: 'switch-off' })).toEqual({ state: 'known', mustStayOnMw: 2, canWaitMw: 0, canSwitchOffMw: 8 })
    expect(splitLoad(10, 2, { kind: 'wait', waitMinutes: 15 })).toEqual({ state: 'known', mustStayOnMw: 2, canWaitMw: 8, canSwitchOffMw: 0, waitMinutes: 15 })
    expect(splitLoad(10, 2, { kind: 'wait', waitMinutes: 0 })).toEqual({ state: 'unknown', mustStayOnMw: 2 })
  })

  it('moves load order earlier and later by one position, stopping at either end', () => {
    const original = ['A', 'B', 'C']
    expect(moveLoad(original, 1, -1)).toEqual(['B', 'A', 'C'])
    expect(moveLoad(original, 1, 1)).toEqual(['A', 'C', 'B'])
    expect(moveLoad(original, 0, -1)).toEqual(original)
    expect(moveLoad(original, 2, 1)).toEqual(original)
    expect(moveLoad(original, 9, -1)).toEqual(original)
    expect(moveLoad(original, 1.5, 1)).toEqual(original)
    expect(original).toEqual(['A', 'B', 'C'])
  })
})

function seededRandom(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state = (1664525 * state + 1013904223) >>> 0
    return state / 0x1_0000_0000
  }
}
