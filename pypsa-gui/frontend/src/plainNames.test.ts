import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { EH_LINK_ROLES } from './layout/properties/cardKit'
import { archetypeLabel, BESS_ROLES, roleNameProblems, bessRoleLabel, bessRoleWord, controlModeLabel, islandScenarioLabel, ehRoleLabel, librarySeriesLabel, paramLabel } from './plainNames'
import { CLOSED_SETS, closedSetLabel } from './utils/attributeCatalog'

const SNAKE = /\b[a-z]+(_[a-z0-9]+)+\b/

describe('plain names (RAW-NAMES-1)', () => {
  it('names every load parameter the editor lists', () => {
    for (const k of ['holidays', 'timezone', 'seasonal_amplitude', 'noise', 'seed', 'shifts', 'base_share',
      'saturday_operation', 'shutdown_weeks', 'pue_temperature_slope_per_k']) {
      expect(paramLabel(k)).not.toMatch(SNAKE)
    }
    expect(paramLabel('seasonal_amplitude')).toBe('Seasonal swing')
  })
  it('names control modes, scenarios, archetypes and library series', () => {
    for (const c of ['gfl_pq', 'gfl_qu', 'gfl_pf', 'gfl_fw', 'gfm_droop', 'gfm_vsm']) {
      expect(controlModeLabel(c)).not.toMatch(SNAKE)
    }
    expect(islandScenarioLabel('ups_bridged')).toBe('UPS-bridged')
    expect(archetypeLabel('ai_training_dc')).toBe('AI training data centre')
    expect(archetypeLabel('ev_charging')).toBe('EV charging')
    expect(librarySeriesLabel('ipp_da_cannibalised', 1)).toBe('Ipp da cannibalised (version 1)')
  })
  it('falls back to sentence case for an unknown id', () => {
    expect(paramLabel('some_new_knob')).toBe('Some new knob')
  })
  it('names every Energy Hub link role in words', () => {
    for (const r of ['grid_import', 'eh_import', 'import', 'eh_conversion', 'conversion', 'electrolyser', 'fuel_cell']) {
      expect(ehRoleLabel(r)).not.toMatch(SNAKE)
    }
    expect(ehRoleLabel('grid_import')).toBe('Grid import')
  })
})

describe('roles that share a display name (alias rule)', () => {
  it('no two Energy Hub link roles, and no two battery roles, share a name unless declared aliases', () => {
    expect(roleNameProblems(EH_LINK_ROLES, ehRoleLabel)).toEqual([])
    expect(roleNameProblems(BESS_ROLES, bessRoleLabel)).toEqual([])
  })
  it('finds a repeated name, and accepts a declared alias', () => {
    const label = (id: string) => ({ a: 'Import', b: 'import ', c: 'Other' } as Record<string, string>)[id]
    expect(roleNameProblems(['a', 'b', 'c'], label, {})).toEqual(['b shares the name "import" with a and is not declared an alias'])
    expect(roleNameProblems(['a', 'b', 'c'], label, { b: 'a' })).toEqual([])
    // the declaration holds whichever of the two ids is listed first
    expect(roleNameProblems(['b', 'a', 'c'], label, { b: 'a' })).toEqual([])
  })
})

describe('battery roles: one word map (DC 04, UX 40 item 5)', () => {
  it('is the backend catalogue options, id for id and word for word', () => {
    const settings = readFileSync(
      resolve(__dirname, '../../backend/services/asset_schema/settings.py'), 'utf8')
    const block = settings.slice(settings.indexOf('EH_BESS_ROLE_OPTIONS'), settings.indexOf('\n)\n',
      settings.indexOf('EH_BESS_ROLE_OPTIONS')))
    const backend = [...block.matchAll(/\("([a-z_]*)", "([^"]+)"\)/g)].map(m => [m[1], m[2]])
    expect(backend).toEqual(BESS_ROLES.map(r => [r, bessRoleLabel(r)]))
    expect(backend).toEqual([['', 'Not set'], ['load_side', 'Load side (smoothing, ride-through)'],
      ['generation_side', 'Generation side (shifting, reserve)'], ['both', 'Both sides']])
  })

  it('the Guided word is the label without what it does, and the table shows the same words', () => {
    expect(BESS_ROLES.map(bessRoleWord)).toEqual(['Not set', 'Load side', 'Generation side', 'Both sides'])
    expect(closedSetLabel('StorageUnit', 'eh_bess_role', 'load_side')).toBe('Load side (smoothing, ride-through)')
    expect(closedSetLabel('StorageUnit', 'eh_bess_role', '')).toBe('Not set')
    expect(closedSetLabel('StorageUnit', 'control', 'PQ')).toBe('PQ')
    expect(CLOSED_SETS['StorageUnit.eh_bess_role']).toEqual(['', 'load_side', 'generation_side', 'both'])
  })
})
