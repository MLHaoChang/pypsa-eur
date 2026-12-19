import { describe, expect, it } from 'vitest'
import { firmPowerLine } from './intentFirmPower'

const per = (k: number, margin: number) => ({
  k, loss_assumed_mw: 25, loss_built_mw: 20, forced_by_unbuilt_mw: 5, solved_firm_mw: 80, margin_after_trip_mw: margin,
})
const ram = (kept: boolean, k = 2) => ({ ram_k: 2, existing_k: kept ? 3 : 1, firm_power_k: k, kept_existing: kept })

describe('firmPowerLine', () => {
  it('is nothing without facts', () => {
    expect(firmPowerLine(undefined)).toBeNull()
    expect(firmPowerLine({ ram: null, periods: null })).toBeNull()
    expect(firmPowerLine({ ram: ram(true, 3), periods: null })).toBeNull()
  })
  it('gives k and the margin of a single period', () => {
    expect(firmPowerLine({ ram: null, periods: { ALL: per(1, 10) } }))
      .toBe('Firm power: units lost (k) 1 · margin after trip 10.0 MW')
  })
  it('gives the worst period of several', () => {
    expect(firmPowerLine({ ram: null, periods: { 2030: per(1, 10), 2040: per(2, 3.25) } }))
      .toBe('Firm power: units lost (k) 2 · margin after trip 3.3 MW (worst period)')
  })
  it('says when the reliability study raised k, without its run id', () => {
    expect(firmPowerLine({ ram: ram(false), periods: { ALL: per(2, 10) } }))
      .toBe('Firm power: units lost (k) 2 · margin after trip 10.0 MW · k from the reliability study')
    expect(firmPowerLine({ ram: ram(false), periods: null }))
      .toBe('Firm power: units lost (k) 2 · k from the reliability study')
  })
  it('says nothing of the study when the project k was kept', () => {
    expect(firmPowerLine({ ram: ram(true, 3), periods: { ALL: per(3, 10) } }))
      .toBe('Firm power: units lost (k) 3 · margin after trip 10.0 MW')
  })
})
