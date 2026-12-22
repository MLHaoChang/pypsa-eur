import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import CampusHarmonicEmissionSection, { backgroundText, basisText, EMISSION_FAILED } from './CampusHarmonicEmissionSection'
import type { HarmonicEmission } from '../api/campusElectrical'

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
