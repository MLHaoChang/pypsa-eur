import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import type { HarmonicResonance, HarmonicScan } from '../api/campusElectrical'
import CampusHarmonicScanSection, { SCAN_FAILED, capStateText, characteristicOrders } from './CampusHarmonicScanSection'

afterEach(() => cleanup())

const resonance = (over: Partial<HarmonicResonance> = {}): HarmonicResonance => ({
  kind: 'parallel', case: 'max', cap_state: 'MV_CAP=1/2', h_r: 7.3, f_hz: 365, z_peak_ohm: 41.2, prominence: 3,
  nearest_order: 7, order_set: '6k±1', margin_h: 0.3, limit_h: 0.5, verdict: 'flag', assumed: false, note: null,
  ...over,
})

const scan = (over: Partial<Extract<HarmonicScan, { limit_h: number }>> = {}): HarmonicScan => ({
  limit_h: 0.5, limit_source: 'code', clause: 'Test code §1', notes: [], basis: ['the grid is an equivalent source'],
  label: 'screening; filter design is a harmonic study',
  resonance: [resonance()],
  envelope: [{ h: 1, z_max_ohm: 2, x_min_ohm: 1, x_max_ohm: 2 }, { h: 50, z_max_ohm: 3, x_min_ohm: -1, x_max_ohm: 3 }],
  ...over,
})

describe('CampusHarmonicScanSection', () => {
  it('lists the characteristic orders 6k±1 up to h max', () => {
    expect(characteristicOrders(26)).toEqual([5, 7, 11, 13, 17, 19, 23, 25])
  })

  it('shows a resonance inside the clearance as a warn (a screen, not a breach), with its margin against the limit', () => {
    render(<CampusHarmonicScanSection scan={scan()} />)
    const row = screen.getByTestId('scan-resonance')
    expect(within(row).getByTestId('gr-verdict').dataset.verdict).toBe('warn')
    expect(within(row).getByTestId('gr-verdict').textContent).toContain('Warn')
    expect(within(row).getByTestId('scan-clearance').textContent).toBe('0.3 h · limit ±0.5 h')
    expect(row.textContent).toContain('Maximum short circuit')
    expect(row.textContent).toContain('h 7 (6k±1)')
    expect(screen.getByTestId('scan-caption').textContent).toContain('6k±1 (5, 7, 11, 13 …)')
    expect(screen.getByTestId('scan-caption').textContent).toContain('Amber: inside the clearance')
    expect(screen.getByTestId('scan-limit').textContent).toContain('Clearance ±0.5 h: Test code §1')
    expect(screen.getByTestId('scan-chart')).toBeTruthy()
  })

  it('a row that is not evaluated never reads pass, shows its reason, and is counted', () => {
    render(<CampusHarmonicScanSection scan={scan({ resonance: [
      resonance(),
      resonance({ verdict: 'clear', margin_h: 0.9 }),
      resonance({ verdict: 'not evaluated', margin_h: 0.9, note: 'Not judged: links that may be one connection count as two' }),
      resonance({ verdict: 'a new verdict' as never, margin_h: 0.9 }),
    ] })} />)
    const rows = screen.getAllByTestId('scan-resonance')
    expect(rows.map(r => within(r).getByTestId('gr-verdict').dataset.verdict)).toEqual(['warn', 'pass', 'unknown', 'unknown'])
    expect(within(rows[2]).getByTestId('scan-note').textContent).toBe('Not judged: links that may be one connection count as two')
    expect(rows.map(r => within(r).getByTestId('gr-verdict').textContent!.trim())).toEqual(['Warn', 'Pass', 'Not judged', 'Not judged'])
    expect(screen.getByText('4 resonances · 1 inside the clearance · 2 not judged')).toBeTruthy()
  })

  it('names the switch position of each row, and shows positions that were not scanned as a row without figures', () => {
    const why = '1 of 2 switch positions are not scanned'
    render(<CampusHarmonicScanSection scan={scan({ notes: [why, 'another note'], resonance: [
      resonance({ position: 'normal', verdict: 'clear' }),
      resonance({ position: 'with “BC” closed' }),
      { position: 'not scanned', verdict: 'not evaluated', note: why } as unknown as HarmonicResonance,
    ] })} />)
    const rows = screen.getAllByTestId('scan-resonance')
    expect(rows.map(r => within(r).getByTestId('scan-position').textContent)).toEqual(
      ['Normal switch position', 'Switch position with “BC” closed'])
    const open = screen.getByTestId('scan-unscanned')
    expect(open.textContent).toContain(why)
    expect(open.textContent).not.toMatch(/NaN|null|undefined|Ω|Hz/)
    expect(screen.getByTestId('scan-notes').textContent).toBe('another note.')  // said once, in its row
    expect(within(open).getByTestId('gr-verdict').textContent!.trim()).toBe('Not judged')
    expect(screen.getByText('2 resonances · 1 inside the clearance · 1 not judged')).toBeTruthy()
  })

  it('takes its counts from the run when rows are left out, and says how many', () => {
    render(<CampusHarmonicScanSection scan={scan({
      notes: ['With “BC” closed: not scanned, because the scan cannot be made in this switch position.', 'another note'],
      resonance: [resonance(), resonance({ verdict: 'clear' })],
      resonance_counts: { found: 1365, inside: 40, open: 3, more: 1165 },
    })} />)
    expect(screen.getByText('1365 resonances · 40 inside the clearance · 3 not judged')).toBeTruthy()
    expect(screen.getByTestId('scan-more').textContent).toBe(
      '1,165 more rows are not shown. Rows inside the clearance are kept first, then rows not judged.')
    expect(screen.getByTestId('scan-notes').textContent).toBe(  // one full stop between notes, never two
      'With “BC” closed: not scanned, because the scan cannot be made in this switch position. another note.')
  })

  it('says nothing about rows left out when all are shown', () => {
    render(<CampusHarmonicScanSection scan={scan({ resonance_counts: { found: 1, inside: 1, open: 0, more: 0 } })} />)
    expect(screen.queryByTestId('scan-more')).toBeNull()
  })

  it('shows no position on a campus without switches', () => {
    render(<CampusHarmonicScanSection scan={scan()} />)
    expect(screen.queryByTestId('scan-position')).toBeNull()
  })

  it('writes the capacitor state in words, never as "MV_CAP=1/2"', () => {
    render(<CampusHarmonicScanSection scan={scan()} />)
    expect(screen.getByTestId('scan-resonance').textContent).toContain('Capacitor bank MV_CAP: 1 of 2 steps')
    expect(capStateText('C1=0/1;C2=3/3')).toBe('Capacitor banks C1: 0 of 1 step, C2: 3 of 3 steps')
    expect(capStateText('none')).toBeNull()
  })

  it('shows a missing figure as a dash alone, never a dash with its unit', () => {
    render(<CampusHarmonicScanSection scan={scan({ resonance: [resonance({ f_hz: null as never, z_peak_ohm: NaN })] })} />)
    const text = screen.getByTestId('scan-resonance').textContent ?? ''
    expect(text).toContain('h 7.3 · — · |Z| —')
    expect(text).not.toMatch(/—\s*(Hz|Ω)/)
  })

  it('says when no resonance is found', () => {
    render(<CampusHarmonicScanSection scan={scan({ resonance: [] })} />)
    expect(screen.getByTestId('scan-none').textContent).toBe('No parallel or series resonance up to h 50 in any case.')
    expect(screen.queryByTestId('scan-resonance')).toBeNull()
  })

  it('says the clearance is the screen\'s default when the grid code sets none', () => {
    render(<CampusHarmonicScanSection scan={scan({ limit_source: null, clause: null,
      resonance: [resonance({ verdict: 'clear', margin_h: 0.8, assumed: true })] })} />)
    expect(screen.getByTestId('scan-limit').textContent).toContain(
      'The grid code sets no resonance clearance, so the screen takes ±0.5 h.')
    expect(within(screen.getByTestId('scan-resonance')).getByText('assumed')).toBeTruthy()
  })

  it('shows why the scan could not run, never an empty chart', () => {
    render(<CampusHarmonicScanSection scan={{ error: 'harmonic scan: the campus has no grid connection' }} />)
    const text = screen.getByTestId('scan-error').textContent ?? ''
    expect(text).toBe(SCAN_FAILED)
    expect(text).not.toContain('harmonic scan:')
    expect(text).not.toContain('no grid connection')
    expect(screen.queryByTestId('scan-chart')).toBeNull()
  })

  it('has an empty state for a run from before the scan', () => {
    render(<CampusHarmonicScanSection scan={null} />)
    expect(screen.getByTestId('scan-not-computed').textContent).toBe(
      'Not computed for this run. Rerun the study to add the scan.')
    expect(screen.queryByTestId('scan-chart')).toBeNull()
  })

  it('shows each row kind and note, and words the legend and empty state for both kinds', () => {
    const { unmount } = render(<CampusHarmonicScanSection scan={scan({
      resonance: [resonance(), resonance({ kind: 'series', note: 'series capacitor C_SER', verdict: 'clear' })],
    })} />)
    const rows = screen.getAllByTestId('scan-resonance')
    expect(within(rows[0]).getByTestId('scan-kind').textContent).toBe('parallel · |Z| peak')
    expect(within(rows[0]).queryByTestId('scan-note')).toBeNull()
    expect(within(rows[1]).getByTestId('scan-kind').textContent).toBe('series · |Z| min')
    expect(within(rows[1]).getByTestId('scan-note').textContent).toBe('series capacitor C_SER')
    expect(screen.getByTestId('scan-caption').textContent).toContain('series resonances (|Z| minima)')
    unmount()
    render(<CampusHarmonicScanSection scan={scan({ resonance: [] })} />)
    expect(screen.getByTestId('scan-none').textContent).toContain('No parallel or series resonance up to h 50')
  })
})
