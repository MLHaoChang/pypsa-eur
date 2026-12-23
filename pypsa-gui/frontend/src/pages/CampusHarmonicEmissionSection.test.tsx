import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import CampusHarmonicEmissionSection, { backgroundText, basisText, EMISSION_FAILED, ROWS_SHOWN } from './CampusHarmonicEmissionSection'
import type { HarmonicEmission, HarmonicEmissionRow } from '../api/campusElectrical'

const rows = [
  { level: 'poc' as const, poc: 'B1', label: 'With background', thd_pct: 1.2, thd_limit_pct: 3, verdict: 'pass' as const },
  { level: 'unit' as const, unit: 'EL1', thd_pct: 4, thd_limit_pct: 3, verdict: 'fail' as const },
  { level: 'unit' as const, unit: 'EL2', verdict: 'unknown' as const, note: 'no spectrum for EL2' },
]

describe('CampusHarmonicEmissionSection', () => {
  it('says so for a run without the screen and for an error', () => {
    const { rerender } = render(<CampusHarmonicEmissionSection emission={null} />)
    expect(screen.getByTestId('emission-not-computed')).toBeTruthy()
    rerender(<CampusHarmonicEmissionSection emission={{ error: 'boom' }} />)
    expect(screen.getByTestId('emission-error').textContent).toBe(EMISSION_FAILED)
    expect(screen.queryByText(/boom/)).toBeNull()
  })
  it('counts the verdicts, keys the chips and gives a reason per not-judged row', () => {
    const e: HarmonicEmission = { background: { status: 'none' }, label: 'Screening', rows }
    render(<CampusHarmonicEmissionSection emission={e} />)
    expect(screen.getByText('1 pass · 1 fail · 1 not judged')).toBeTruthy()
    expect(screen.getByTestId('emission-reason').textContent).toBe('no spectrum for EL2')
    expect(screen.getByTestId('emission-key')).toBeTruthy()
    expect(screen.getByTestId('emission-no-background')).toBeTruthy()
  })
  it('tells a load, a link and a battery of one name apart', () => {
    const named = ['Load', 'Link', 'StorageUnit', undefined].map(component => ({ level: 'unit' as const, component, unit: 'dc' }))
    render(<CampusHarmonicEmissionSection emission={{ background: { status: 'none' }, label: 'Screening', rows: named }} />)
    expect(screen.getAllByTestId('emission-row').map(r => r.querySelector('td')!.textContent))
      .toEqual(['Load dc', 'Link dc', 'Storage dc', 'dc'])
  })
  const table = (rows: HarmonicEmissionRow[]) => {
    const { unmount } = render(<CampusHarmonicEmissionSection emission={{ background: { status: 'none' }, label: 'Screening', rows }} />)
    const cells = screen.getAllByTestId('emission-row').map(r => [...r.querySelectorAll('td')].map(c => c.textContent))
    return { cells, unmount }
  }
  const poc = { level: 'poc' as const, poc: 'B1', thd_limit_pct: 5, worst_limit_pct: 3, worst_order: 5 }
  it('shows no figure of a connection point that is not judged for a source without inputs', () => {
    const note = 'no input for Load dc: a missing unit blocks a pass'
    for (const no_input_units of ["['Load dc']", ['Load dc']]) {
      const { cells, unmount } = table([{ ...poc, thd_pct: 0, worst_u_h_pct: 0, verdict: 'unknown', no_input_units, note }])
      expect(cells[0]).toEqual(['PCC B1', '— · limit 5', '— · limit 3', `Not judged${note}`])
      unmount()
    }
  })
  it('gives a floor and the reason when the known sources alone fail', () => {
    const note = 'no input for Load dc: a missing unit blocks a pass'
    const { cells } = table([{ ...poc, thd_pct: 7.8, worst_u_h_pct: 7, verdict: 'fail', no_input_units: "['Load dc']", note }])
    expect(cells[0]).toEqual(['PCC B1', 'at least 7.8 · limit 5', 'order 5: at least 7 · limit 3', `Fail${note}`])
  })
  it('keeps the plain figures when every source has its inputs', () => {
    for (const no_input_units of ['[]', [], null, undefined]) {
      const { cells, unmount } = table([{ ...poc, thd_pct: 7.8, worst_u_h_pct: 7, verdict: 'fail', no_input_units, note: 'x' }])
      expect(cells[0]).toEqual(['PCC B1', '7.8 · limit 5', 'order 5: 7 · limit 3', 'Fail'])
      unmount()
    }
  })
  it('says that a source was declared linear', () => {
    const { cells } = table([
      { level: 'unit', component: 'Load', unit: 'office', spectrum_source: 'declared linear', thd_pct: 0, verdict: 'pass' },
      { level: 'unit', component: 'Load', unit: 'drive', spectrum_source: 'demo default (6-pulse)', thd_pct: 1, verdict: 'pass' },
    ])
    expect(cells.map(c => c[0])).toEqual(['Load officedeclared linear, counted as no emission', 'Load drive'])
  })
  it('lists the connection point, then fail, not judged and pass, and at most 50 rows', () => {
    const unit = (unit: string, verdict: 'pass' | 'fail' | 'unknown') => ({ level: 'unit' as const, unit, verdict })
    const some = [unit('p1', 'pass'), unit('u1', 'unknown'), unit('f1', 'fail'), { ...poc, verdict: 'pass' as const }, unit('f2', 'fail')]
    const { cells, unmount } = table(some)
    expect(cells.map(c => c[0])).toEqual(['PCC B1', 'f1', 'f2', 'u1', 'p1'])
    expect(screen.queryByTestId('emission-more')).toBeNull()
    unmount()
    const many = table([...some, ...Array.from({ length: 60 }, (_, i) => unit(`q${i}`, 'pass'))])
    expect(many.cells.length).toBe(ROWS_SHOWN)
    expect(screen.getByTestId('emission-more').textContent).toBe('and 15 more')
    expect(screen.getByText('62 pass · 2 fail · 1 not judged')).toBeTruthy()
  })
  it('names the background in words', () => {
    expect(backgroundText({ status: 'none' })).toBe('Background: none.')
    expect(backgroundText({ status: 'used', citation: 'utility measurement of 2026-10-03' }))
      .toBe('Background: utility measurement of 2026-10-03, used.')
    expect(backgroundText({ status: 'unusable', reason: 'it was measured at another bus' }))
      .toBe('Background not used: it was measured at another bus.')
  })
  it('writes the basis as capitalised sentences', () => {
    expect(basisText('static screen; binding answer is a load-flow study'))
      .toBe('Static screen. Binding answer is a load-flow study.')
    expect(basisText('static screen; a load-flow study decides.')).toBe('Static screen. A load-flow study decides.')
  })
})
