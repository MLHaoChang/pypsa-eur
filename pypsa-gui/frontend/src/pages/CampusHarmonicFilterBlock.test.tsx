import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { HarmonicFilterResults, HarmonicFilterRow, HarmonicScan } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusHarmonicFilterBlock, { FILTER_NOT_COMPUTED } from './CampusHarmonicFilterBlock'
import CampusHarmonicScanSection, { OVERLAY_WORDS } from './CampusHarmonicScanSection'
import {
  FILTER_FAILED, FILTER_LEVEL_OPEN_ROW, FILTER_NO_BACKGROUND, FILTER_NO_SK_BOTH, FILTER_NO_SK_MAX, FILTER_NO_SK_MIN, FILTER_OPEN_ROW, FILTER_RESONANCE_OPEN_ROW, FILTER_UNKNOWN_ROW, rowNoteWords, FILTER_GENERIC_NOT_EVALUATED, FILTER_GENERIC_UNKNOWN, freshnessLine, kindWords, notEvaluatedWords, notJudgedReasons, unknownWords,
} from './harmonicFilterWords'

afterEach(() => cleanup())

const row = (over: Partial<HarmonicFilterRow> = {}): HarmonicFilterRow => ({
  candidate: 1, kind: 'single-tuned + single-tuned', bus: 'MV bus', vn_kv: 33, q_mvar: 6, branches: 2,
  tdd_before_pct: 8.2, tdd_pct: 3.1, tdd_limit_pct: 5, resonance_verdict: 'clear', duty_verdict: 'pass',
  verdict: 'chosen', assumed: true, spectrum: 'demo spectrum', ...over,
})
const filter = (over: Partial<HarmonicFilterResults> = {}): HarmonicFilterResults => ({
  state: 'chosen', rows: [row(), row({ candidate: 2, q_mvar: 9, verdict: 'pass' }), row({ candidate: 3, verdict: 'fail' })],
  branches: [
    { candidate: 1, branch: 1, kind: 'single-tuned', target_order: 5, h_n: 4.7, quality: 40, q_mvar: 3, c_uf: 12, l_mh: 9, duty_verdict: 'pass' },
    { candidate: 1, branch: 2, kind: 'single-tuned', target_order: 7, h_n: 6.7, quality: 40, q_mvar: 3, c_uf: 12, l_mh: 4, duty_verdict: 'pass' },
  ],
  scan: [{ candidate: 1, case: 'max', kind: 'parallel', h_r: 3.8, f_hz: 190, z_peak_ohm: 12, nearest_order: 5, margin_h: 1.2, limit_h: 0.5, verdict: 'clear' }],
  envelope: [{ h: 1, z_max_ohm: 1, x_min_ohm: 1, x_max_ohm: 1 }, { h: 50, z_max_ohm: 2, x_min_ohm: 1, x_max_ohm: 2 }],
  freshness: 'fresh', record_sha256: 'abcdef0123456789', ...over,
})
const scan = (): HarmonicScan => ({
  limit_h: 0.5, limit_source: 'code', clause: 'Test §1', notes: [], basis: ['x'], label: 'l',
  resonance: [{ kind: 'parallel', case: 'max', cap_state: 'none', h_r: 5.2, f_hz: 260, z_peak_ohm: 40, prominence: 3,
    nearest_order: 5, order_set: '6k±1', margin_h: 0.2, limit_h: 0.5, verdict: 'flag', assumed: false, note: null }],
  envelope: [{ h: 1, z_max_ohm: 2, x_min_ohm: 1, x_max_ohm: 2 }, { h: 50, z_max_ohm: 3, x_min_ohm: -1, x_max_ohm: 3 }],
})
const mode = (m: 'guided' | 'expert') => useUIStore.setState({ uiMode: m })

describe('CampusHarmonicFilterBlock', () => {
  it('is one line when the run has no filter stage, naming what fixes it', () => {
    render(<CampusHarmonicFilterBlock filter={null} />)
    expect(screen.getByTestId('filter-line').textContent).toBe(FILTER_NOT_COMPUTED)
  })

  it('is one line when nothing fails, never hidden', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ state: 'no filter needed', rows: [row({ verdict: 'no filter needed', kind: null })], branches: [], scan: [], envelope: [] })} />)
    expect(screen.getByTestId('filter-line').textContent).toMatch(/^No filter needed:/)
    expect(screen.queryByTestId('filter-rows')).toBeNull()
  })

  it('says how many hours the reactive balance of the chosen set leaves out', () => {
    const { unmount } = render(<CampusHarmonicFilterBlock filter={filter({ rows: [row({ hours_left_out: 1, hours_sized: 4 })] })} />)
    expect(screen.getByTestId('filter-hours-left-out').textContent)
      .toBe('The reactive balance with this filter leaves out 1 of 4 studied hours: the load flow found no solution there.')
    unmount()
    render(<CampusHarmonicFilterBlock filter={filter()} />)
    expect(screen.queryByTestId('filter-hours-left-out')).toBeNull()
  })

  it('shows a chosen set with a ✓ marker, its key and the Assumed key; Guided hides the branch detail', () => {
    mode('guided')
    render(<CampusHarmonicFilterBlock filter={filter()} />)
    expect(screen.getByTestId('filter-line').textContent).toContain('Chosen: 2 branches')
    expect(screen.getAllByTestId('filter-row').map(r => r.dataset.verdict)).toEqual(['chosen', 'pass', 'fail'])
    expect(screen.getAllByTestId('filter-chosen-chip')).toHaveLength(1)
    expect(screen.getByTestId('filter-key').textContent).toMatch(/✓ Chosen set.*Assumed:/)
    expect(screen.queryByTestId('filter-branches')).toBeNull()
  })

  it('Expert adds the branches and the re-scan of the chosen set', () => {
    mode('expert')
    render(<CampusHarmonicFilterBlock filter={filter()} />)
    expect(screen.getAllByTestId('filter-branch')).toHaveLength(2)
    expect(screen.getAllByTestId('filter-rescan-row')).toHaveLength(1)
    expect(screen.getByTestId('filter-record').textContent).toContain('abcdef012345')
  })

  it('an indicative run still shows a candidate that fails as a fail', () => {
    render(<CampusHarmonicFilterBlock filter={filter({
      state: 'indicative', branches: [], scan: [], envelope: [],
      rows: [row({ verdict: 'unknown' }), row({ candidate: 2, verdict: 'reject' }), row({ candidate: 3, verdict: 'pass' })],
    })} />)
    const chips = screen.getAllByTestId('filter-row').map(r => /Fail|Unknown|Pass/.exec(r.textContent ?? '')?.[0])
    expect(chips).toEqual(['Unknown', 'Fail', 'Unknown'])
  })

  it('W1: an indicative run shows rows with notes only, never ✓ or "chosen"', () => {
    mode('expert')
    const { container } = render(<CampusHarmonicFilterBlock filter={filter({
      state: 'indicative', branches: [], scan: [], envelope: [],
      rows: [row({ verdict: 'unknown', tdd_pct: null })],
    })} />)
    expect(screen.getByTestId('filter-indicative').textContent).toMatch(/^Indicative only/)
    expect(screen.getByTestId('filter-row-note')).toBeTruthy()
    expect(container.textContent).not.toMatch(/✓|chosen/i)
    expect(screen.queryByTestId('filter-branches')).toBeNull()
  })

  it('links that may be one connection: says no filter is designed, and leaves the reason to the scan above', () => {
    render(<CampusHarmonicFilterBlock filter={filter({
      state: 'not evaluated', rows: [row({ verdict: 'not evaluated', kind: null })], branches: [], scan: [], envelope: [],
      open_links: [['a', 'b'], ['c', 'd']],
    })} />)
    expect(screen.getByTestId('filter-line').textContent).toBe('Not judged: two links may be one connection, so no filter is designed.')
  })

  it.each([['highest', FILTER_NO_SK_MAX], ['lowest', FILTER_NO_SK_MIN], ['lowest and highest', FILTER_NO_SK_BOTH]])('asks by name for a missing %s fault level where the filter is chosen, wherever an answer can change the result', (_, note) => {
    for (const [state, verdict] of [['indicative', 'unknown'], ['not evaluated', 'not evaluated']] as const) {
      render(<CampusHarmonicFilterBlock filter={filter({ state, branches: [], scan: [], envelope: [], rows: [row({ verdict, note })] })} />)
      expect(screen.getByTestId('filter-not-judged').textContent).toContain(note)
      expect(screen.getByRole('list', { name: 'Still open:' })).toBeTruthy()
      cleanup()
    }
  })

  it('says which limit an indicative run\'s rejected set fails, and asks nothing once every set fails', () => {
    const reject = row({ verdict: 'reject', voltage_verdict: 'fail', note: FILTER_NO_SK_MAX })
    render(<CampusHarmonicFilterBlock filter={filter({ state: 'indicative', branches: [], scan: [], envelope: [], rows: [row({ verdict: 'unknown', note: FILTER_NO_SK_MAX }), reject] })} />)
    expect(screen.getAllByTestId('filter-row')[1].textContent).toContain('Fails: the harmonic voltage is over its limit.')
    expect(screen.getByTestId('filter-not-judged')).toBeTruthy()
    cleanup()
    render(<CampusHarmonicFilterBlock filter={filter({ state: 'no passing set', branches: [], scan: [], envelope: [], rows: [reject] })} />)
    expect(screen.queryByTestId('filter-not-judged')).toBeNull()
  })

  it.each([['chosen', 'chosen'], ['no filter needed', 'no filter needed']] as const)('says beside %s that no background was measured, and only then', (state, verdict) => {
    render(<CampusHarmonicFilterBlock filter={filter({ state, rows: [row({ verdict, note: `x; ${FILTER_NO_BACKGROUND}` })] })} />)
    expect(screen.getByTestId('filter-no-background').textContent).toBe(FILTER_NO_BACKGROUND)
    cleanup()
    render(<CampusHarmonicFilterBlock filter={filter({ state, rows: [row({ verdict, note: 'x' })] })} />)
    expect(screen.queryByTestId('filter-no-background')).toBeNull()
  })

  it('writes one level as one and a range with thousands separators', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ rows: [row({ sk_min_mva: 1200, sk_max_mva: 1800 })] })} />)
    expect(screen.getByTestId('filter-line').textContent).toContain('judged at every fault level from 1,200 to 1,800\u00A0MVA')
    cleanup()
    render(<CampusHarmonicFilterBlock filter={filter({ rows: [row({ sk_min_mva: 1200, sk_max_mva: 1200 })] })} />)
    expect(screen.getByTestId('filter-line').textContent).toContain('judged at 1,200\u00A0MVA')
  })

  it('a rejected candidate reads as a fail, and the voltage and the range are shown', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ rows: [row({ voltage_verdict: 'pass', sk_min_mva: 500, sk_max_mva: 900 }), row({ candidate: 2, verdict: 'reject', voltage_verdict: 'fail' })] })} />)
    const [chosen, rejected] = screen.getAllByTestId('filter-row')
    expect(rejected.textContent).toMatch(/Fail/)
    expect(rejected.textContent).not.toMatch(/Unknown/)
    expect(chosen.textContent).toContain('Passes')
    expect(screen.getByTestId('filter-line').textContent).toContain('judged at every fault level from 500 to 900')
    expect(screen.queryByTestId('filter-not-judged')).toBeNull()
  })

  it('says out of date or not checked in words, never "stale" or a raw reason', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ freshness: 'stale', changed: ['inputs', 'sk_mva'] })} />)
    expect(screen.getByTestId('filter-freshness-line').textContent).toMatch(/^Out of date:/)
    expect(document.body.textContent).not.toMatch(/stale|sk_mva/i)
    cleanup()
    render(<CampusHarmonicFilterBlock filter={filter({ freshness: 'unknown', reason: 'could not be checked: KeyError(\'x\')' })} />)
    expect(screen.getByTestId('filter-freshness-line').textContent).toBe(`Could not be checked: ${FILTER_GENERIC_UNKNOWN}.`)
  })

  it('an error shows one sentence, never the stored exception text', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ state: 'error', error: 'ValueError: boom', rows: [] })} />)
    expect(screen.getByTestId('filter-line').textContent).toBe(FILTER_FAILED)
  })
})

describe('harmonic filter words', () => {
  it('maps known reasons and falls back to a generic sentence, never the raw text', () => {
    expect(notEvaluatedWords('not evaluated: no short-circuit level at the PoC')).toMatch(/short-circuit/)
    expect(notEvaluatedWords('some_engine_key=3')).toBe(FILTER_GENERIC_NOT_EVALUATED)
    expect(unknownWords('could not be checked: the project network is gone')).toBe('the project network is gone')
    expect(unknownWords('weird_key')).toBe(FILTER_GENERIC_UNKNOWN)
    expect(freshnessLine('fresh')).toBeNull()
    expect(notEvaluatedWords('not evaluated: IEEE 519 passes and no resonance flags as far as known. x')).toMatch(/not every limit/)
    expect(notJudgedReasons([row({ note: 'some_engine_key=3', not_judged: null })])).toEqual([])
    expect(notJudgedReasons([row({ note: null, not_judged: 'The harmonic voltage limit is too close to call over the range of fault levels.' }), row({ not_judged: 'The current limit is too close to call over the range of fault levels.' })])).toHaveLength(1)
    expect(notEvaluatedWords("not evaluated: harmonic voltage 3.9 %; the background, amplified by the site's own capacitor banks and cables, is over")).toMatch(/lift the background/)
    const open = (over: Partial<HarmonicFilterRow>) => rowNoteWords(row({ verdict: 'unknown', ...over }))
    expect(open({ note: 'a resonance is too close, but a source without inputs can still move it' })).toBe(FILTER_RESONANCE_OPEN_ROW)
    expect(open({ spectrum: 'none', note: FILTER_NO_SK_MAX })).toBe(FILTER_UNKNOWN_ROW)
    expect(open({ spectrum: 'vendor', note: FILTER_NO_SK_MAX })).toBe(FILTER_OPEN_ROW)
    expect(open({ spectrum: 'none', note: 'over a limit at the fault level in the Campus file, which is only assumed, so the set is not judged' })).toBe(FILTER_LEVEL_OPEN_ROW)
    expect(rowNoteWords(row({ verdict: 'reject', tdd_verdict: 'fail', resonance_verdict: 'flag', duty_verdict: 'fail' })))
      .toBe('Fails: the current distortion is over the IEEE 519 limit; a resonance is too close to an order the site emits; a capacitor is over its duty limit.')
    expect(kindWords('single-tuned + single-tuned + c-type')).toBe('Single-tuned ×2 + C-type')
  })
})

describe('what is still open', () => {
  const reasons = (note: string) => notJudgedReasons([row({ verdict: 'unknown', note, not_judged: null })])
  it.each([
    ['The grid code states no harmonic voltage limit for orders that the site emits (23, 25). x', /^The grid code states no harmonic voltage limit for orders 23 and 25\. Enter these limits in the grid code, or/],
    ['The grid code states no harmonic voltage limit for orders that the site emits (23). x', /for order 23\. Enter this limit in the grid code, or choose a grid code that has it\.$/],
    ['The measured background leaves out orders that the site emits (5, 7, 11), so the harmonic voltage', /leaves out orders 5, 7 and 11, .* Measure these orders and add them to the background harmonics\.$/],
    ['covers the known harmonic sources only, so its size and price are not final: no input for UPS 1, Rectifier B; next', /no inputs yet: UPS 1, Rectifier B\. Enter the harmonic spectrum/],
    ['no harmonic source has inputs, so its size and price are not final: no input for UPS 1', /no inputs yet: UPS 1\./],
    ['IEEE 519 unknown before the filter (the grid code names no current-distortion standard), so its TDD is not judged', /^IEEE 519 is not judged for this site: the grid code names no/],
    ['IEEE 519 unknown before the filter (IEEE 519-2014 Table 2 (a), x; no input for A: b), so its TDD is not judged', /sources of the site have no inputs\.$/],
  ])('keeps what the engine names and says what to do: %s', (note, words) => {
    expect(reasons(note)).toEqual([expect.stringMatching(words)])
  })
})

describe('scan overlay', () => {
  it('draws the with-filter line only for a chosen set, and the legend words equal the caption words', () => {
    render(<CampusHarmonicScanSection scan={scan()} filter={filter()} />)
    const legend = screen.getByTestId('scan-legend').textContent!
    const caption = screen.getByTestId('scan-caption').textContent!
    for (const w of [OVERLAY_WORDS.without, OVERLAY_WORDS.with, OVERLAY_WORDS.clearance(0.5)]) {
      expect(legend).toContain(w)
      expect(caption).toContain(w)
    }
  })

  it('an indicative run adds no with-filter line', () => {
    render(<CampusHarmonicScanSection scan={scan()} filter={filter({ state: 'indicative', envelope: [], rows: [row({ verdict: 'unknown' })] })} />)
    expect(screen.getByTestId('scan-legend').textContent).not.toContain(OVERLAY_WORDS.with)
  })
})
