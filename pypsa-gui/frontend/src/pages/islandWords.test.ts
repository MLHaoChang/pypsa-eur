// UX 2 (3) option (a): Expert's Grid study › Island and Guided's Island
// requirements card edit the same backup numbers and scenarios; both take
// their words from one map, so the two editors cannot drift apart.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { ISLAND_SCENARIOS } from '../api/campusElectrical'
import { limitWords, NUMBERS } from './CampusIslandSection'
import { ISLAND_REQUIREMENT_DEFAULTS, ISLAND_REQUIREMENT_LABELS, notSetWords } from './islandWords'
import { islandScenarioLabel } from '../plainNames'

const read = (rel: string) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8')

describe('island word map parity', () => {
  it("Expert's backup numbers are the map's, in its order", () => {
    expect(NUMBERS).toEqual(Object.entries(ISLAND_REQUIREMENT_LABELS))
  })

  it('names every scenario in words', () => {
    for (const sc of ISLAND_SCENARIOS) {
      expect(islandScenarioLabel(sc)).toBeTruthy()
      expect(islandScenarioLabel(sc)).not.toContain('_')
    }
  })

  it('both editors read the scenario words from the map', () => {
    for (const f of ['./CampusIslandSection.tsx', './hubDesign/cards/IslandRequirementsCard.tsx']) {
      expect(read(f)).toContain('islandScenarioLabel(sc)')
    }
    expect(read('./hubDesign/cards/BackupInputs.tsx')).toContain('ISLAND_REQUIREMENT_LABELS')
  })
})

describe('the plan\'s reserve', () => {
  it('names each row by its battery, whatever else the row is called after', () => {
    for (const row of ['energy-b1', 'energy-start-b1', 'e1-up-end-b1', 'e2-up-start-b1', 'n1-up-start-b1',
      'n1-up-end-end-b1', 'e5-up-start-b1']) {
      expect(limitWords(`Island-reserve-${row}`)).toMatch(/^Island: energy kept in .*b1.* for an outage$/i)
    }
    for (const row of ['room-b1', 'room-start-b1', 'e1-down-end-b1', 'e1-down-start-b1']) {
      expect(limitWords(`Island-reserve-${row}`)).toMatch(/^Island: room kept in .*b1.* for an outage$/i)
    }
  })

  it('names the droop of the battery that holds a limit', () => {
    expect(limitWords('Island-droop-up-b1')).toMatch(/^Island: droop of .*b1.*, upward reserve$/i)
    expect(limitWords('Island-droop-down-b1-2030')).toMatch(/^Island: droop of .*b1.*, downward reserve$/i)
    expect(limitWords('Island-n1-settled-b1')).toMatch(/^Island N-1: loss of .*b1.*, downward reserve once the frequency has settled$/i)
  })

  it('says what is used for a number that is not set', () => {
    expect(Object.keys(ISLAND_REQUIREMENT_DEFAULTS)).toEqual(['island_loss_mw', 'fuel_tank_mwh', 'fuel_delivery_h', 'battery_reserve_s'])
    expect(notSetWords('island_loss_mw', ['seamless'])).toBe('not set: 1 % of the largest load is assumed')
    expect(notSetWords('battery_reserve_s', ['planned', 'seamless'])).toBe('not set: the longer of two times is used: '
      + 'until the event settles, or until the slowest genset has started and synchronised')
    expect(notSetWords('fuel_delivery_h', ['ups_bridged'])).toBe('not set: a delivery is shown for comparison only, never counted')
    // the losses count in the fuel needed, whatever the scenario
    expect(notSetWords('island_loss_mw', ['ups_bridged'])).toBe('not set: 1 % of the largest load is assumed')
    expect(notSetWords('battery_reserve_s', ['ups_bridged'])).toBe('not set (used only for the Seamless scenario)')
    expect(notSetWords('bridge_s', ['seamless'])).toBe('not set')
    for (const f of ['./CampusIslandSection.tsx', './hubDesign/cards/BackupInputs.tsx']) {
      expect(read(f)).toContain('notSetWords(')
    }
  })
})
