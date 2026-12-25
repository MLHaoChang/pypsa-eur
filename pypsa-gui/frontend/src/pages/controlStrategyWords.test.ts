// The control-strategy words (DC 12c): every band × mode reads in plain words with no
// engine term, and each non-ready state is one sentence naming the precondition or action.
import { describe, expect, it } from 'vitest'
import type { ControlStrategyRow } from '../api/campusElectrical'
import { NOTE_WORDS, noteLines,
  BAND_WORDS, MODE_WORDS, controlStrategyStateWords, controlStrategyWords, pocWords, rowForUnit, NO_STRENGTH_WORDS, READINESS_LIST, appliedWords, cutOffWords, inUseFailsWords, lossWords } from './controlStrategyWords'

const ENGINE = /ESCR|GFM|GFL|gfm_|gfl_|_/

const row = (over: Partial<ControlStrategyRow> = {}): ControlStrategyRow => ({
  unit: 'U1', bus: 'B1', escr_worst: 2.43, band: 'weak', near_edge: false, mode: 'gfl_qu', q_mode: 'q_of_v',
  q_droop_pct: 4, gfm_droop_pct_range: null, h_s_range: null, i_max_pu: null, rules: ['R2'], sources: ['generic'],
  note: 'screening; confirm in EMT/RMS', ...over,
})

describe('controlStrategyWords', () => {
  const bands = Object.keys(BAND_WORDS) as ControlStrategyRow['band'][]
  for (const band of bands) {
    for (const mode of Object.keys(MODE_WORDS)) {
      it(`${band} × ${mode} is plain words`, () => {
        const words = controlStrategyWords(row({ band, mode }), { B1: 3.41 })
        expect(words).not.toMatch(ENGINE)
        expect(words.startsWith(MODE_WORDS[mode])).toBe(true)
        expect(words.endsWith('.')).toBe(true)
        if (mode === 'load') expect(words).toBe(`${MODE_WORDS.load}, so it is not screened here.`)
        else if (mode.startsWith('gfm_')) expect(words).toBe(`${MODE_WORDS[mode]}. Grid strength at its bus goes from 2.4 to 3.4 when it is grid-forming.`)
        else expect(words).toContain(`. The grid is ${BAND_WORDS[band]} at its bus.`)
      })
    }
  }

  it('grid-following words follow the band', () => {
    expect(controlStrategyWords(row({ band: 'strong' }))).toBe('grid-following with voltage control. The grid is strong at its bus.')
    expect(controlStrategyWords(row({ band: 'moderate' })))
      .toBe('grid-following with voltage control. The grid is moderate at its bus. The vendor confirms the control tuning.')
    expect(controlStrategyWords(row({ band: 'very_weak' })))
      .toBe('grid-following with voltage control. The grid is very weak at its bus. A detailed grid study must confirm it before it connects.')
    expect(controlStrategyWords(row({ band: 'weak', near_edge: true })))
      .toBe('grid-following with voltage control. The grid is weak at its bus, close to moderate. The vendor confirms the control tuning.')
    // the engine reports the weaker band near an edge, so the neighbour is the next stronger one
    expect(controlStrategyWords(row({ band: 'very_weak', near_edge: true })))
      .toContain('The grid is very weak at its bus, close to weak.')
    expect(controlStrategyWords(row({ band: 'strong', near_edge: true })))
      .toBe('grid-following with voltage control. The grid is strong at its bus.')
  })

  it('a grid-forming unit with no strength after names its band', () => {
    expect(controlStrategyWords(row({ mode: 'gfm_droop', band: 'weak' }), {}))
      .toBe('grid-forming (droop). The grid is weak at its bus.')
  })

  it('an unknown mode takes the Controls block label', () => {
    expect(controlStrategyWords(row({ mode: 'gfl_pf', band: 'strong' })))
      .toBe('grid-following, fixed power factor. The grid is strong at its bus.')
  })
})

describe('pocWords', () => {
  const poc = { bus: 'PCC', escr_eff_before: 2.1, escr_eff_after: 3.6, gfm_units: ['U1'], note: '' }
  it('before → after with the grid-forming units', () => {
    expect(pocWords(poc, true)).toBe('At the connection point: grid strength 2.1 → 3.6 with 1 grid-forming unit.')
    expect(pocWords({ ...poc, gfm_units: ['U1', 'U2'] }, false)).toBe(
      'At the connection point: grid strength 2.1 → 3.6 with 2 grid-forming units. '
      + 'Storage alone cannot make every bus strong enough: a detailed grid study decides.')
  })
  it('null figures read in words', () => {
    expect(pocWords({ ...poc, escr_eff_before: null }, true)).toBe('At the connection point: no grid-following source to screen.')
    expect(pocWords({ ...poc, escr_eff_after: null }, true))
      .toBe('At the connection point: grid strength 2.1, and every source is grid-forming.')
    expect(pocWords({ ...poc, gfm_units: [] }, true))
      .toBe('At the connection point: grid strength 2.1, and no unit needs to be grid-forming.')
    expect(pocWords(null, true)).toBeNull()
  })
})

describe('controlStrategyStateWords', () => {
  it('one sentence per non-ready state, never "stale" or a code', () => {
    const lines = (['not_run', 'stale', 'unknown', 'incomplete'] as const)
      .map(state => controlStrategyStateWords({ state, cause: null, missing: state === 'incomplete' ? ['MV1', 'MV2', 'LV3'] : [] })!)
    expect(lines).toEqual([
      'Not yet available: run the campus study first.',
      'Out of date: the inputs changed after the last run. Run again to see the figures.',
      'Not yet available: the last campus run kept no record of its inputs. Run the campus study again.',
      'Not yet available: the grid-strength study gave no fault level at buses MV1, MV2 and LV3, so their control cannot be proposed.',
    ])
    for (const l of lines) expect(l).not.toMatch(/stale|incomplete|not_run|unknown/)
    expect(controlStrategyStateWords({ state: 'incomplete', cause: null, missing: ['MV1'] })).toContain('at bus MV1,')
    expect(controlStrategyStateWords({ state: 'ready', cause: null, missing: [] })).toBeNull()
    expect(controlStrategyStateWords({ state: 'unknown', cause: null, missing: [] }, true))
      .toBe('Not yet available: the last campus run kept no record of its inputs. Run the grid checks again.')
  })
  it('a project without the grid is told that this does not apply, not to run a study', () => {
    for (const cause of ['no_connection', 'open_connection'] as const) {
      expect(controlStrategyStateWords({ state: 'not_run', cause, missing: [] })).toMatch(/^Does not apply: .+ no grid strength/)
    }
    expect(controlStrategyStateWords({ state: 'not_run', cause: 'unmarked_connection', missing: [] }))
      .toBe('Not yet available: no bus is marked as the point of connection to the grid. Mark it, then run the campus study.')
  })
  it('the page and the server say the same sentence per cause', async () => {
    const { readFileSync } = await import('node:fs')
    const { resolve } = await import('node:path')
    const py = readFileSync(resolve(__dirname, '../../../backend/services/control_strategy.py'), 'utf8')
    const map = py.slice(py.indexOf('NO_STRENGTH = {')).split('\n}')[0]
    const server = Object.fromEntries([...map.matchAll(/"(\w+)": ((?:"[^"]*"\s*)+)/g)]
      .map(m => [m[1], [...m[2].matchAll(/"([^"]*)"/g)].map(x => x[1]).join('')]))
    expect(server).toEqual(NO_STRENGTH_WORDS)
    expect(NO_STRENGTH_WORDS.failed.split(READINESS_LIST)).toHaveLength(2)
  })
  it('a run without a grid-strength result says why, by the cause and never by the text', () => {
    const at = (cause: 'open_connection' | 'no_converter' | 'failed' | 'no_results' | null) =>
      controlStrategyStateWords({ state: 'not_evaluated', cause, missing: [] })
    expect(at('open_connection')).toBe('Does not apply: the connection to the grid is normally open, so there is no grid strength to base this control on.')
    expect(at('failed')).toBe('Not available: the grid-strength study failed in the last campus run. The reason is in the grid readiness list.')
    expect(at('no_results')).toBe('Not yet available: the last campus run has no grid-strength results. Run the campus study again.')
    expect(at('no_converter')).toBe('Nothing to propose: the campus file has no converter.')
    expect(at(null)).toBe('Not available: the state of this proposal could not be read.')
    expect(at('new_cause' as never)).toBe('Not available: the state of this proposal could not be read.')
  })
})

describe('cutOffWords', () => {
  const at = (n: number) => Array.from({ length: n }, (_, i) => ({ bus: `B${i + 1}`, outages: [`L${i + 1}`] }))
  it('one sentence per bus (UX (68))', () => {
    expect(cutOffWords([{ bus: 'HUB', outages: ['GRID-HUB-1'] }]))
      .toBe(`The outage of GRID-HUB-1 cuts bus HUB off from the grid.`)
    expect(cutOffWords([{ bus: 'HUB', outages: ['GRID-HUB-1', 'TR-2'] }]))
      .toBe(`The outage of GRID-HUB-1 or TR-2 cuts bus HUB off from the grid.`)
    expect(cutOffWords([{ bus: 'HUB', outages: ['A', 'B', 'C'] }])).toContain('The outage of A, B or C cuts bus HUB')
    expect(cutOffWords(at(2)))
      .toBe(`The outage of L1 cuts bus B1 off from the grid. The outage of L2 cuts bus B2 off from the grid.`)
  })
  it('names five buses and counts the rest; nothing without a cut-off bus', () => {
    expect(cutOffWords(at(5))).not.toContain('more')
    expect(cutOffWords(at(6))).toMatch(/L5 cuts bus B5 off from the grid, and 1 more bus is cut off by an outage\.$/)
    expect(cutOffWords(at(8))).toMatch(/, and 3 more buses are cut off by an outage\.$/)
    expect(cutOffWords([])).toBeNull()
  })
  it('Guided names the action as its button does; without a verdict the loss is not judged', () => {
    const END = 'This loss is not judged, because of X. Apply them, then run the campus study again.'
    const verdict = { verdict: 'not_judged' as const, cause: 'settings' as const, reason: END }
    const loss = { ...verdict, outages: ['L1'], current: verdict }
    expect(lossWords(loss)).toBe(END)
    expect(lossWords(loss, true)).toMatch(/Apply them, then run the grid checks again\.$/)
    expect(lossWords(null)).toBe('This loss is not judged.')
  })
  it('a fail of the settings in use says when the loss is only a part of the checked site', () => {
    expect(inUseFailsWords('fails')).toBe('With the settings in use now, the island screening fails for this loss.')
    expect(inUseFailsWords('fails_part')).toBe('With the settings in use now, the island screening fails. ' +
      'It checks the whole site; this loss cuts off only a part of it.')
  })
  it('says when the settings that fail were applied and how it was before (UX (68))', () => {
    const at_ = new Date(2026, 11, 24, 12).getTime() / 1000
    const said = (verdict: 'passes' | 'fails' | 'not_judged') => appliedWords({ at: at_, before: { verdict, cause: 'gaps' }, rows: [] })
    expect(said('passes')).toBe('The island screening fails with the settings applied on 24 December. Before, it passed. The values before were:')
    expect(said('fails')).toContain('Before, it failed too.')
    expect(said('not_judged')).toContain('Before, it was not judged.')
    expect(appliedWords({ at: null, before: null, rows: [] }))
      .toBe('The island screening fails with the settings applied. The values before were:')
  })
  it('names the open question when the grid strength was not judged, not the missing fault level', () => {
    const why = 'the project does not say whether the links “a” and “b” are one connection.'
    expect(controlStrategyStateWords({ state: 'incomplete', cause: null, missing: ['MV1'], not_judged: why }))
      .toBe(`Not judged: ${why}`)
  })
})

describe('rowForUnit', () => {
  const base = { state: 'ready' as const, reason: '', cause: null, label: '', poc: null, escr_eff: {}, reachable: true, ledger: [],
    missing: [], k_gfm_assumed: [], cut_off: [], loss: null, applied: null }
  it('matches the project element name, else the campus id, only when ready', () => {
    expect(rowForUnit({ ...base, rows: [row({ unit: 'u1', pypsa_name: 'bess A' })] }, 'bess A')?.unit).toBe('u1')
    expect(rowForUnit({ ...base, rows: [row({ unit: 'bess' })] }, 'bess')?.unit).toBe('bess')
    expect(rowForUnit({ ...base, state: 'stale', rows: [row({ unit: 'bess' })] }, 'bess')).toBeNull()
    expect(rowForUnit({ ...base, state: 'not_evaluated', cause: 'failed', rows: [row({ unit: 'bess' })] }, 'bess')).toBeNull()
    expect(rowForUnit(undefined, 'bess')).toBeNull()
  })
})

describe('noteLines', () => {
  it('maps exactly these engine notes (gridspine control_strategy NOTE_PLL, NOTE_NO_RERUN, NOTE_LOAD, LABEL)', () => {
    expect(Object.keys(NOTE_WORDS).sort()).toEqual([
      'PLL and current-loop tuning must be stable at this ESCR; vendor to confirm',
      'load converter, not a grid-forming source; not screened',
      'remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min',
      'screening; confirm in EMT/RMS',
    ])
  })

  it('reads each full engine note in words and drops the load note and the screening label', () => {
    const pll = 'PLL and current-loop tuning must be stable at this ESCR; vendor to confirm'
    expect(noteLines(`${pll}; screening; confirm in EMT/RMS`)).toEqual([
      'The PLL and current-loop tuning must be stable at this grid strength. The vendor confirms it.',
    ])
    expect(noteLines('load converter, not a grid-forming source; not screened; screening; confirm in EMT/RMS'))
      .toEqual([])
    expect(noteLines('remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min')).toEqual([
      'A grid-forming unit at another bus is not counted, since the study did not re-run. ' +
        'One at the same bus counts at its guaranteed minimum fault current.',
    ])
  })

  it('shows an unmapped note as it comes, between mapped ones', () => {
    expect(noteLines('EMT study required before any GFL connection; screening; confirm in EMT/RMS'))
      .toEqual(['EMT study required before any GFL connection'])
    expect(noteLines('')).toEqual([])
  })
})
