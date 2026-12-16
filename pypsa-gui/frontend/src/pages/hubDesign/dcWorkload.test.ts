import { describe, expect, it } from 'vitest'
import {
  UTILISATION_OPTIONS, MIX_FIELDS, MIX_DEFAULTS, dcLoadBody, dcFieldOf,
  initialDcDraft, validateDc, emptyAmbient,
} from './dcLoadForm'

const body = (d = initialDcDraft(), t = 'eh_datacenter') =>
  (dcLoadBody(d, t, { lat: null, ambient: emptyAmbient() }).dc_load as Record<string, any>)

describe('workload select', () => {
  it('shows plain words, never the engine values', () => {
    expect(UTILISATION_OPTIONS.map(o => o[1])).toEqual(['AI training', 'Inference', 'Mixed', 'Flat'])
  })
  it('sends only the chosen kind, and the mix only for non-training kinds', () => {
    expect(body().utilisation).toBeUndefined() // the preset's ai_training: the default body is unchanged
    expect(body().workload_mix).toBeUndefined()
    const d = { ...initialDcDraft(), utilisation: 'inference' as const }
    expect(body(d).utilisation).toBe('inference')
    expect(body(d).workload_mix).toEqual({ trough_share: 0.4, peak_share: 0.85, peak_hour: 20 })
  })
  it('refuses out-of-range shares and a trough above the peak, opening with the label', () => {
    const d = { ...initialDcDraft(), utilisation: 'inference' as const, mix: { ...MIX_DEFAULTS, peak: '1.2' } }
    expect(validateDc(d, 'eh_datacenter').workload).toBe('Workload: shares are numbers from 0 to 1.')
    const e = { ...initialDcDraft(), utilisation: 'inference' as const, mix: { ...MIX_DEFAULTS, trough: '0.9', peak: '0.5' } }
    expect(validateDc(e, 'eh_datacenter').workload).toBe('Workload: the lowest load must not exceed the highest.')
    expect(validateDc({ ...initialDcDraft(), utilisation: 'inference' }, 'eh_datacenter').workload).toBeUndefined()
  })
  it('writes units without nested brackets', () => {
    for (const [, , unit] of Object.values(MIX_FIELDS).flat()) expect(unit).not.toMatch(/[()]/)
  })
  it('every non-training kind has its inputs', () => {
    for (const [v] of UTILISATION_OPTIONS) expect(MIX_FIELDS[v].length > 0).toBe(v !== 'ai_training')
  })
  it('maps backend refusals to the field', () => {
    expect(dcFieldOf('dc_load.workload_mix.peak_hour')).toBe('workload')
  })
})
