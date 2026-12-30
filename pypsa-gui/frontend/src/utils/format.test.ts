import { describe, expect, it } from 'vitest'
import { fmtPrice, fmtCurrency, joinFigure, kpiFigure, signFirstEuro } from './format'

describe('fmtCurrency sign position (UX 2 (6))', () => {
  it('puts the minus before the €', () => {
    expect(fmtCurrency(-16.31e6)).toBe('-€16.31 M')
    expect(fmtCurrency(-5e6, 1)).toBe('-€5.0 M')
    expect(fmtCurrency(-1500)).toBe('-€1.50 k')
    expect(fmtCurrency(-2.5e9)).toBe('-€2.50 B')
    expect(fmtCurrency(-12)).toBe('-€12.00')
  })
  it('leaves positives, zero and gaps alone', () => {
    expect(fmtCurrency(16.31e6)).toBe('€16.31 M')
    expect(fmtCurrency(0)).toBe('€0.00')
    expect(fmtCurrency(-0.001)).toBe('€0.00')
    expect(fmtCurrency(null)).toBe('—')
  })
})

describe('signFirstEuro', () => {
  it('puts the minus before the €, none when the figure rounds to zero', () => {
    expect(signFirstEuro(-16.31e6, '16.31 M')).toBe('-€16.31 M')
    expect(signFirstEuro(16.31e6, '16.31 M')).toBe('€16.31 M')
    expect(signFirstEuro(-0.4, '0')).toBe('€0')
    expect(signFirstEuro(-0.004, '0.00 k')).toBe('€0.00 k')
  })
})

// GR11-ROUND-1: only the hydrogen cost (€/kg) keeps two decimals; other prices stay at one (R1).
describe('kpiFigure price rounding', () => {
  it('shows €/kg with two decimals and other €/ prices with one', () => {
    expect(kpiFigure('4.253', '€/kg')).toEqual({ value: '€\u00a04.25', unit: '/kg' })
    expect(kpiFigure('136.644', '€/MWh')).toEqual({ value: '€\u00a0136.6', unit: '/MWh' })
  })
})

// PRICE-TILE-1 (owner, 2026-12-13): every price tile reads "€ <value>/<unit>".
describe('price tiles', () => {
  const NB = '\u00a0'
  it('puts the euro sign before the figure and the per-unit after it', () => {
    expect(joinFigure(kpiFigure('413.24', '€/MWh'))).toBe(`€${NB}413.2/MWh`)
    expect(joinFigure(kpiFigure('4.2', '€/kg'))).toBe(`€${NB}4.20/kg`)
    expect(joinFigure(kpiFigure('85', '€/t'))).toBe(`€${NB}85.0/t`)
    expect(joinFigure(kpiFigure('1234.56', '€/MWh'))).toBe(`€${NB}1,234.6/MWh`)
  })
  it('writes the minus before the euro sign', () => {
    expect(joinFigure(kpiFigure('-12', '€/MWh'))).toBe(`-€${NB}12.0/MWh`)
    expect(joinFigure(kpiFigure('−12', '€/MWh'))).toBe(`-€${NB}12.0/MWh`)
    expect(joinFigure(kpiFigure('-1234.5', '€/MWh'))).toBe(`-€${NB}1,234.5/MWh`)
  })
  it('never signs a price that rounds to zero', () => {
    expect(joinFigure(kpiFigure('0', '€/MWh'))).toBe(`€${NB}0.0/MWh`)
    expect(joinFigure(kpiFigure('-0.04', '€/MWh'))).toBe(`€${NB}0.0/MWh`)
  })
  it('reads a compound price unit the same way', () => {
    expect(joinFigure(kpiFigure('42.17', '€/kW/yr'))).toBe(`€${NB}42.2/kW/yr`)
  })
  it('keeps amounts unspaced', () => {
    expect(signFirstEuro(-16.31, '16.31 M')).toBe('-€16.31 M')
    expect(signFirstEuro(-12, '12.0', { space: true })).toBe(`-€${NB}12.0`)
  })
  it('leaves other units and non-figures as they were', () => {
    expect(joinFigure(kpiFigure('47.23', 'MW'))).toBe('47.2 MW')
    expect(joinFigure(kpiFigure('€2.214', 'M'))).toBe('€2.21 M')
    expect(joinFigure(kpiFigure('—', '€/MWh'))).toBe('— €/MWh')
    expect(joinFigure({ value: '3 of 5', unit: undefined })).toBe('3 of 5')
  })
})

describe('fmtPrice (template-e2e 91)', () => {
  it('writes a price outside a tile in the tile notation, at the place\u2019s own decimals', () => {
    expect(fmtPrice(413.2, 2)).toBe('€\u00a0413.20/MWh')
    expect(fmtPrice(-12, 2)).toBe('-€\u00a012.00/MWh')
    expect(fmtPrice(-0.001, 2)).toBe('€\u00a00.00/MWh')
    expect(fmtPrice(1150, 0, 't')).toBe('€\u00a01,150/t')
    expect(fmtPrice(85.5, undefined, 'tCO₂')).toBe('€\u00a085.5/tCO₂')
  })
})
