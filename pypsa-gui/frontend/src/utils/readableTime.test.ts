import { describe, expect, it } from 'vitest'
import { readableProfile, readableWindow } from './readableTime'

describe('readable snapshot windows', () => {
  it.each<[string | null | undefined, string | null | undefined, string]>([
    ['2037-07-04T01:00:30+09:00', '2037-07-04T23:30:00+09:00', '4 Jul 2037, 01:00–23:30'],
    ['2037-07-04T03:00:00Z', '2037-07-05T04:00:00Z', '4 Jul 2037, 03:00 – 5 Jul 2037, 04:00'],
    ['2037-12-31 23:10:00', '2038-01-01 00:20:00', '31 Dec 2037, 23:10 – 1 Jan 2038, 00:20'],
    [null, '2038-01-01T00:20:00Z', ' to 2038-01-01T00:20:00Z'],
    ['2037-12-31T23:10:00Z', undefined, '2037-12-31T23:10:00Z to '],
    ['Example unknown start', 'Example unknown end', 'Example unknown start to Example unknown end'],
    ['2037-01-04T01:00:30-08:00', 'Example end', '2037-01-04T01:00:30-08:00 to Example end'],
  ])('shows %j to %j as %s', (start, end, words) => {
    expect(readableWindow(start, end)).toBe(words)
  })

  it('retains the recorded wall times through a daylight-saving change', () => {
    expect(readableWindow('2037-11-01T01:30:00-07:00', '2037-11-01T02:30:00-08:00'))
      .toBe('1 Nov 2037, 01:30–02:30')
  })

  it.fails('keeps an impossible calendar stamp as recorded', () => {
    // The prefix matches digits without checking whether month 13 is a calendar month.
    expect(readableWindow('2037-13-30T00:00', '2038-01-01T00:00')).toBe('2037-13-30T00:00 to 2038-01-01T00:00')
  })
})

describe('readable profile names', () => {
  it.each([
    ['generator-dispatch/1', 'generator dispatch'],
    ['generator-dispatch/107', 'generator dispatch'],
    ['site-power', 'site power'],
    ['power/rural-west', 'power/rural west'],
    ['power-draw/1/series', 'power draw/1/series'],
  ])('formats %s as %s', (profile, label) => {
    expect(readableProfile(profile)).toBe(label)
  })
})
