import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { HarmonicFilterResults, HarmonicFilterRow, HarmonicScan } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusHarmonicFilterBlock, { FILTER_NOT_COMPUTED } from './CampusHarmonicFilterBlock'
import CampusHarmonicScanSection, { OVERLAY_WORDS } from './CampusHarmonicScanSection'
import {
  FILTER_FAILED, FILTER_GENERIC_NOT_EVALUATED, FILTER_GENERIC_UNKNOWN, freshnessLine, kindWords, notEvaluatedWords, unknownWords,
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

  it('links that may be one connection: names them, says no filter is designed and where to state it', () => {
    const note = 'Not judged: the project does not say whether the links “a” and “b” are one connection. They join the same two buses in opposite directions'
    render(<CampusHarmonicFilterBlock filter={filter({
      state: 'not evaluated', rows: [row({ verdict: 'not evaluated', kind: null, note })], branches: [], scan: [], envelope: [],
    })} />)
    expect(screen.getByTestId('filter-line').textContent).toBe('Not judged: the project does not say whether the links “a” and “b” '
      + 'are one connection, so no filter is designed. State it on the links, then run the study again.')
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
