import { describe, expect, it } from 'vitest'
import type { FidelityBand, FidelityScore, StressCase, TimeBaseFidelity } from '../../api/timeBaseFidelity'
import { bandKey, fmtFigure, fmtPct, fmtShare, headline, scoreLine, stressSentence, worstLine } from './timeBaseWords'

const example: TimeBaseFidelity = {
  n_days: 10, steps_linked: 240, steps_full: 8760, total_hours: 8760,
  metrics: [{ id: 'peak_net_load', label: 'Example Peak', full: 100, linked: 98, error_pct: -2, reason: null }],
  score: {
    value: 74, band: 'fair', basis: 'Example calculation', worst_metric: 'peak_net_load',
    worst_error_pct: 12.25, tolerance_pct: 7, fair_pct: 15, reason: null,
  },
  stress_cases: [], member_traces: [], notes: [],
  duration_curves: {
    full: { hours: [], net_load_mw: [], total_hours: 8760 },
    linked: { hours: [], net_load_mw: [], total_hours: 8760 },
  },
}
const withScore = (score: Partial<FidelityScore>): TimeBaseFidelity => ({ ...example, score: { ...example.score, ...score } })

describe('fidelity figures are server values in words', () => {
  it('counts representative days, rather than full or linked snapshots', () => {
    expect(headline(example)).toBe('10 days stand in for the year')
  })

  it.each<[number, FidelityBand, string]>([[0, 'poor', 'Poor'], [100, 'good', 'Good'], [74, 'fair', 'Fair']])(
    'shows a score of %s and its %s band', (value, band, name) => {
      expect(scoreLine(withScore({ value, band }))).toBe(`Fidelity ${value} of 100 · ${name}`)
    },
  )

  it.each<Partial<FidelityScore>>([{ value: null }, { band: null }])('omits the score if %j is missing', (score) => {
    expect(scoreLine(withScore(score))).toBeNull()
  })

  it('prints the supplied band tolerances', () => {
    expect(bandKey(example)).toBe('Good: within 7 % · Fair: within 15 % · Poor: beyond 15 %')
  })

  it('uses the named metric and supplied error in the worst sentence', () => {
    expect(worstLine(example)).toBe('The biggest difference from the full year is in example peak: 12.3 %.')
    expect(worstLine(withScore({ worst_error_pct: 0 }))).toContain('0.0 %')
  })

  it.each<Partial<FidelityScore>>([
    { worst_metric: null }, { worst_error_pct: null }, { worst_metric: 'severity' },
  ])('omits the worst sentence when %j cannot name a result', (score) => {
    expect(worstLine(withScore(score))).toBeNull()
  })
})

describe('fidelity units and signs', () => {
  it.each<[number, string]>([[7.64, '+7.6 %'], [-0.53, '-0.5 %'], [0, '0.0 %']])('shows signed percent %s as %s', (value, words) => {
    expect(fmtPct(value)).toBe(words)
  })

  it.each<[number, string]>([[0, '0 %'], [1, '100 %'], [0.124, '12 %']])('converts the share %s as %s', (share, words) => {
    expect(fmtShare(share)).toBe(words)
  })

  it('keeps one decimal for MW and whole MWh', () => {
    expect(fmtFigure(1000, 'MW')).toBe('1,000.0 MW')
    expect(fmtFigure(1499.8, 'MWh')).toBe('1,500 MWh')
  })

  it('combines a named stress case with its own likelihood, energy and peak', () => {
    const stress: StressCase = {
      id: 'example', name: 'Example cold week', probability: 0.24, severity_mwh: 2199.75,
      peak_net_load_mw: 60.14, renewable_yield_mwh: 10_000,
    }
    expect(stressSentence(stress)).toBe(
      'Example cold week, 24 % of years: other sources supply 2,200 MWh and the net load peaks at 60.1 MW.',
    )
  })
})
