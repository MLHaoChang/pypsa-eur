import { describe, expect, it } from 'vitest'
import {
  canonicaliseCarrier, carrierDisplayName, loadCarrierKey, storageCarrierKey, storageCarrierLabel, type ComponentClass,
} from './carrierAliases'

describe('storage carrier aliases', () => {
  it.each([
    ['battery', 'battery'], [' BESS ', 'battery'], ['Li-Ion', 'battery'], ['lithium', 'battery'], ['lithium-ion', 'battery'],
    ['h2', 'hydrogen'], ['H2 Storage', 'hydrogen'], ['H2_storage', 'hydrogen'], [' hydrogen storage ', 'hydrogen'],
    ['thermal', 'heat'], ['heat storage', 'heat'],
    ['TES', 'heat'], [' Thermal Storage ', 'heat'], ['urban heat tank', 'heat'], ['water tanks', 'heat'],
    ['psh', 'pumped_hydro'], ['PHS', 'pumped_hydro'], ['Pumped Hydro', 'pumped_hydro'], ['pumped storage', 'pumped_hydro'],
    ['', 'unspecified'], [' ', 'unspecified'], [undefined, 'unspecified'], [null, 'unspecified'],
    [' Synthetic-Fuel ', 'synthetic-fuel'],
  ])('%j maps to %s', (raw, key) => {
    expect(storageCarrierKey(raw)).toBe(key)
  })

  it('keeps separate storage technologies separate', () => {
    const keys = [' BESS ', 'thermal', 'H2 Storage', 'Pumped Hydro', 'synthetic-fuel'].map(storageCarrierKey)
    expect(new Set(keys).size).toBe(keys.length)
  })

  it.each([
    ['battery', 'Battery'], ['hydrogen', 'Hydrogen'], ['heat', 'Heat'], ['pumped_hydro', 'Pumped Hydro'],
    ['unspecified', 'Unspecified'], ['methanol', 'Methanol'],
  ])('labels %s as %s', (key, label) => {
    expect(storageCarrierLabel(key)).toBe(label)
  })
})

describe('load carrier aliases', () => {
  it.each([
    [' AC ', 'electrical'], ['Electricity', 'electrical'], ['power', 'electrical'], ['electric', 'electrical'],
    ['electrical', 'electrical'], ['', 'electrical'], [' ', 'electrical'], [undefined, 'electrical'], [null, 'electrical'],
    ['H2', 'hydrogen'], [' Hydrogen ', 'hydrogen'], [' Heat ', 'heat'], ['HEATING', 'heat'], ['thermal', 'heat'],
    [' e-Methanol ', 'e-methanol'],
  ])('%j maps to %s', (raw, key) => {
    expect(loadCarrierKey(raw)).toBe(key)
  })

  it('keeps electricity, hydrogen, heat and a user-defined carrier separate', () => {
    const keys = ['Ac', 'H2', 'heating', 'e-methanol'].map(loadCarrierKey)
    expect(new Set(keys).size).toBe(keys.length)
  })
})

describe('cross-class grouping and labels', () => {
  it.each<[ComponentClass, string | null | undefined, string]>([
    ['StorageUnit', 'BESS', 'battery'], ['Store', 'Li-Ion', 'battery'], ['Load', ' AC ', 'electrical'],
    ['Generator', ' BESS ', 'bess'], ['Link', 'H2', 'h2'], ['Line', ' AC ', 'ac'],
    ['Transformer', ' Synthetic-Fuel ', 'synthetic-fuel'],
    ['Generator', ' ', 'unspecified'], ['Line', undefined, 'unspecified'], ['Link', null, 'unspecified'],
  ])('groups %s carriers named %j as %s', (kind, raw, key) => {
    expect(canonicaliseCarrier(kind, raw)).toBe(key)
  })

  it.each([
    ['dc', 'DC'], ['h2', 'H2'], ['ng', 'NG'], ['ror', 'ROR'],
    ['co2', 'CO2'], ['ac', 'AC'], ['pv', 'PV'], ['lng', 'LNG'], ['pumped_hydro', 'Pumped Hydro'],
    ['mixed-fuel_store', 'Mixed Fuel Store'], ['new carrier', 'New Carrier'], ['', 'Unspecified'],
    ['unspecified', 'Unspecified'],
  ])('shows %s as %s', (key, label) => {
    expect(carrierDisplayName(key)).toBe(label)
  })
})
