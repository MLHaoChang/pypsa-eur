import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { HarmonicFilterResults, HarmonicFilterRow, HarmonicScan } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusHarmonicFilterBlock, { FILTER_NOT_COMPUTED } from './CampusHarmonicFilterBlock'
import CampusHarmonicScanSection, { OVERLAY_WORDS } from './CampusHarmonicScanSection'
import {
  FILTER_FAILED, FILTER_NO_SK_MAX, FILTER_OPEN_ROW, FILTER_RESONANCE_OPEN_ROW, FILTER_UNKNOWN_ROW, rowNoteWords, FILTER_GENERIC_NOT_EVALUATED, FILTER_GENERIC_UNKNOWN, freshnessLine, kindWords, notEvaluatedWords, notJudgedReasons, unknownWords,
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

  it('asks by name for a missing highest fault level where the filter is chosen, in every state', () => {
    const note = FILTER_NO_SK_MAX
    for (const [state, verdict] of [['indicative', 'unknown'], ['no passing set', 'reject'], ['not evaluated', 'not evaluated']] as const) {
      render(<CampusHarmonicFilterBlock filter={filter({ state, branches: [], scan: [], envelope: [], rows: [row({ verdict, note })] })} />)
      expect(screen.getByTestId('filter-not-judged').textContent).toContain(FILTER_NO_SK_MAX)
      expect(screen.getByRole('list', { name: 'Still open:' })).toBeTruthy()
      cleanup()
    }
  })

  it('a rejected candidate reads as a fail, and the voltage and the range are shown', () => {
    render(<CampusHarmonicFilterBlock filter={filter({ rows: [row({ voltage_verdict: 'pass', sk_min_mva: 500, sk_max_mva: 900 }), row({ candidate: 2, verdict: 'reject', voltage_verdict: 'fail' })] })} />)
    const [chosen, rejected] = screen.getAllByTestId('filter-row')
    expect(rejected.textContent).toMatch(/Fail/)
    expect(rejected.textContent).not.toMatch(/Unknown/)
    expect(chosen.textContent).toContain('Passes')
    expect(screen.getByTestId('filter-line').textContent).toContain('judged from 500 to 900')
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
    expect(kindWords('single-tuned + single-tuned + c-type')).toBe('Single-tuned ×2 + C-type')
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
