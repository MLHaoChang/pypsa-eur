import { describe as suite, expect, it } from 'vitest'
import { describe, verdictWord } from './hoursCalculated'

function series(start: string, count: number, stride = 1, weight = stride) {
  const epoch = Date.parse(start + 'T00:00:00Z')
  return {
    stamps: Array.from({ length: count }, (_, i) => new Date(epoch + i * stride * 3600000).toISOString()),
    hours: Array(count).fill(weight),
  }
}

suite('time actually calculated', () => {
  it('names a complete year and reserves bare verdicts for it', () => {
    const result = describe(series('2030-01-01', 8760))
    expect(result).toMatchObject({ kind: 'fullYear', preview: false, short: 'Full year', share: 1,
      words: 'Full year 2030 (8,760 hours)', representedHours: 8760, calculatedHours: 8760 })
    expect(verdictWord(true, result)).toBe('Reached')
    expect(verdictWord(false, result)).toBe('Missed')
  })

  it('describes a week spanning New Year as a dated preview', () => {
    const week = series('2030-12-28', 168)
    const result = describe(week)
    expect(result).toMatchObject({ kind: 'window', preview: true, calculatedHours: 168,
      words: 'Preview: 1 week, 28 Dec 2030 to 3 Jan 2031 (168 of 8,760 hours)',
      windows: [{ from: '2030-12-28T00:00:00.000Z', to: '2031-01-03T23:00:00.000Z' }] })
    expect(verdictWord(true, result)).toBe('Reached in the preview')
  })

  it.each([
    ['2030-04-01', 8760, '1 April 2030 to 31 March 2031', '8,760'],
    ['2027-04-01', 8784, '1 April 2027 to 31 March 2028', '8,784'],
  ])('counts twelve whole months from %s as full coverage', (start, hours, dates, count) => {
    const result = describe(series(start, hours))
    expect(result).toMatchObject({ kind: 'fullYear', preview: false, share: 1, yearHours: hours,
      words: 'Twelve months, ' + dates + ' (' + count + ' hours)' })
    expect(verdictWord(false, result)).toBe('Missed')
    expect(describe(series(start, hours - 1)).preview).toBe(true)
    expect(describe(series(start, hours + 1)).preview).toBe(true)
  })

  it('keeps a late start through 31 December in the preview', () => {
    const result = describe(series('2030-01-02', 8736))
    expect(result).toMatchObject({ kind: 'window', preview: true, calculatedHours: 8736,
      windows: [{ from: '2030-01-02T00:00:00.000Z', to: '2030-12-31T23:00:00.000Z' }] })
  })

  it('describes a single interval crossing New Year using both dates', () => {
    const stamps = ['2030-12-31T23:00:00']
    expect(describe({ stamps, hours: [2], stepHours: [2] }).words)
      .toBe('Preview: 2 hours, 31 Dec 2030 to 1 Jan 2031 (2 of 8,760 hours)')
  })

  it.each([[20, 0.3333, 2], [10, 0.1667, 1]])(
    'joins rounded %i-minute steps into one window', (minutes, rounded, hours) => {
      const tb = series('2030-06-01', 6, minutes / 60)
      const result = describe({ ...tb, stepHours: Array(6).fill(rounded) })
      expect(result.kind).toBe('window')
      expect(result.calculatedHours).toBeCloseTo(hours, 3)
    },
  )

  it.each([[20, 0.3333], [10, 0.1667]])(
    'allows a rounded final %i-minute step at year end', (minutes, rounded) => {
      const stamps = ['2030-01-01T00:00:00', '2030-12-31T23:' + (60 - minutes) + ':00']
      const stepHours = [8760 - minutes / 60, rounded]
      expect(describe({ stamps, hours: stepHours, stepHours })).toMatchObject({
        kind: 'fullYear', preview: false, calculatedHours: 8760, share: 1,
      })
    },
  )

  it('keeps non-week windows separate and rejects overlap beyond one second', () => {
    const stamps = ['2030-01-01T00:00:00', '2030-01-01T01:00:00', '2030-02-01T00:00:00']
    const hours = [1, 1, 1]
    expect(describe({ stamps, hours }).words).toBe('Preview: 2 sample windows (3 of 8,760 hours)')
    expect(describe({ stamps, hours, stepHours: [1 - 2 / 3600, 1, 1] }).windows).toHaveLength(3)
    expect(() => describe({ stamps, hours, stepHours: [1 + 2 / 3600, 1, 1] })).toThrow(/overlap/i)
  })

  it('checks coverage of leap years, naming a day missing at the end or inside', () => {
    const leap = series('2028-01-01', 8784)
    expect(describe(leap).words).toBe('Full year 2028 (8,784 hours)')
    const short = describe(series('2028-01-01', 8760))
    expect(short.kind).toBe('window')
    expect(short.words).toContain('31 Dec 2028')
    leap.stamps.splice(59 * 24, 24)
    leap.hours.splice(59 * 24, 24)
    const sample = describe(leap)
    expect(sample.kind).toBe('sample')
    expect(sample.words).toContain('29 Feb 2028')
    expect(sample.windows).toHaveLength(2)
  })

  it('separates represented hours from coverage and keeps preview verdicts explicit', () => {
    const week = series('2030-07-01', 168, 1, 52.142857)
    const result = describe(week)
    expect(result.words).toBe('Preview: 1 week from 1 Jul 2030 (168 of 8,760 hours), weighted to the year')
    expect(result).toMatchObject({ kind: 'window', calculatedHours: 168, preview: true, short: 'Preview: 168 h' })
    expect(result.representedHours).toBeCloseTo(8760, 2)
    expect(result.share * 100).toBeCloseTo(1.9, 1)
    expect(verdictWord(true, result)).toBe('Reached in the preview')
    expect(verdictWord(false, result)).toBe('Missed in the preview')
    expect(describe({ ...week, years: [2030, 2035, 2040] }).words).toBe(result.words + ', in each of 3 stages')
  })

  it('separates four sample weeks and preserves the original inputs', () => {
    const parts = ['01', '04', '07', '10'].map(month => series('2030-' + month + '-01', 168, 1, 8760 / 672))
    const tb = { stamps: parts.flatMap(p => p.stamps), hours: parts.flatMap(p => p.hours) }
    const original = structuredClone(tb)
    const result = describe(tb)
    expect(result.words).toBe('Preview: 4 sample weeks (672 of 8,760 hours), weighted to the year')
    expect(result.windows).toHaveLength(4)
    expect(tb).toEqual(original)
  })

  it('respects the final interval of a coarse series', () => {
    const daily = series('2030-01-01', 365, 24)
    expect(describe({ ...daily, stepHours: daily.hours }).kind).toBe('fullYear')
    const weekly = series('2030-01-01', 52, 168)
    expect(describe({ ...weekly, stepHours: weekly.hours })).toMatchObject({ kind: 'window', calculatedHours: 8736 })
    expect(describe(series('2030-01-01', 52, 168, 8760 / 52)).preview).toBe(true)
  })

  it('honours snapshot wall time and never turns a single weighted hour into a year', () => {
    const result = describe({ stamps: ['2030-01-01T00:00:00+08:00'], hours: [8760] })
    expect(result.kind).toBe('sample')
    expect(result.words).toContain('1 Jan 2030')
    expect(describe({ stamps: ['2030-01-01T00:00'], hours: [8760], stepHours: [1] }).kind).toBe('window')
    expect(result.calculatedHours).toBe(1)
    expect(result.preview).toBe(true)
  })

  it('never fills the gaps between sparse hourly observations', () => {
    for (const [count, gap] of [[2, 183 * 24], [365, 24], [12, 730]]) {
      const result = describe(series('2030-01-01', count, gap, 1))
      expect(result.kind).toBe('sample')
      expect(result.calculatedHours).toBe(count)
      expect(verdictWord(true, result)).toBe('Reached in the preview')
    }
  })

  it('uses actual variable durations for weeks and calendar months', () => {
    const weekly = series('2030-01-01', 52, 168)
    const stepHours = [...weekly.hours]
    stepHours[51] = 192
    expect(describe({ ...weekly, hours: stepHours, stepHours }).kind).toBe('fullYear')
    const months = Array.from({ length: 12 }, (_, i) => Date.UTC(2030, i, 1))
    const lengths = months.map((start, i) => (Date.UTC(2030, i + 1, 1) - start) / 3600000)
    expect(describe({ stamps: months.map(t => new Date(t).toISOString()), hours: lengths,
      stepHours: lengths }).kind).toBe('fullYear')
  })

  it('refuses invalid durations, and overlapping intervals', () => {
    const tb = series('2030-12-31', 2, 12)
    for (const stepHours of [[12], [0, 12], [13, 11], [12, Infinity]]) {
      expect(() => describe({ ...tb, stepHours })).toThrow(RangeError)
    }
  })

  it('keeps equally spaced daily and weekly weights ambiguous without actual durations', () => {
    for (const [count, stride] of [[365, 24], [52, 168]]) {
      const sampled = describe(series('2030-01-01', count, stride))
      expect(sampled).toMatchObject({ kind: 'sample', calculatedHours: count, preview: true })
      expect(verdictWord(true, sampled)).toBe('Reached in the preview')
    }
  })

  it('requires actual durations for widely separated weighted observations', () => {
    const sparse = series('2030-01-01', 3, 2920, 2920)
    expect(describe(sparse).preview).toBe(true)
    expect(describe({ ...sparse, stepHours: [1, 1, 1] }).calculatedHours).toBe(3)
  })

  it('uses singular represented hours and rejects invalid offsets', () => {
    expect(describe(series('2030-02-01', 2, 1, 0.5)).words).toMatch(/representing 1 hour$/)
    expect(() => describe({ stamps: ['2030-01-01T00:00:00+99:99'], hours: [1] })).toThrow(RangeError)
  })

  it('returns an explicit empty preview', () => {
    expect(describe({ stamps: [], hours: [] })).toMatchObject({ kind: 'empty', preview: true,
      calculatedHours: 0, representedHours: 0, share: 0, windows: [] })
  })

  it('rejects mismatched, invalid, duplicate or reversed data and nonpositive weights', () => {
    const tb = series('2030-06-01', 2)
    expect(() => describe({ ...tb, hours: [1] })).toThrow(/length/i)
    for (const weight of [0, -1, Infinity, NaN]) {
      expect(() => describe({ ...tb, hours: [1, weight] })).toThrow(/hours/i)
    }
    for (const stamps of [[tb.stamps[0], tb.stamps[0]], tb.stamps.slice().reverse()]) {
      expect(() => describe({ ...tb, stamps })).toThrow(/order/i)
    }
    expect(() => describe({ stamps: ['2030-02-30T00:00'], hours: [1] })).toThrow(RangeError)
  })
})
