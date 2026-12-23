// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LoadPfLines, LoadPfSummary } from './LoadPfChecks'
import type { LoadPfCaseRow, LoadPfLoadRow, LoadPfResults } from '../api/campusElectrical'

const row = (over: Partial<LoadPfCaseRow>): LoadPfCaseRow => ({
  case: 'lower', check: 'campus_voltage', side: 'low', status: 'pass', value: 0.9512, limit: 0.9, unit: 'pu',
  worst_period: 2030, worst_hour: 12, worst_case: 'intact', source: 'code', detail: null, ...over,
})
const load = (over: Partial<LoadPfLoadRow>): LoadPfLoadRow => ({
  case: 'lower', unit: 'COOLING', load_kind: 'cooling', project_kind: null, pf: 0.95, pf_case: 0.9, basis: 'default', ...over,
})
const results = (rows: LoadPfCaseRow[], over: Partial<LoadPfResults> = {}): LoadPfResults =>
  ({ equipment: 'as described', rows, loads: [load({}), load({ case: 'unity', pf_case: 1 })], demands: [], ...over })
const line = (r: LoadPfResults, base: 'pass' | 'fail' | 'unknown' = 'pass', kase = 'lower') => {
  render(<LoadPfLines check="campus_voltage" base={base} results={r} />)
  return screen.queryByTestId(`load-pf-${kase}-campus_voltage`)?.textContent ?? null
}

describe('the line under a check', () => {
  it.each([
    ['fail', 'pass', 'Pass, but fails at load power factor 0.9: 0.951 pu in 2030, hour 12.'],
    ['fail', 'unknown', 'Fails at load power factor 0.9: 0.951 pu in 2030, hour 12.'],
    ['pass', 'pass', 'Also passes at load power factor 0.9: 0.951 pu in 2030, hour 12.'],
    ['unknown', 'pass', 'Not judged at load power factor 0.9.'],
    ['pass', 'fail', null],
    ['unknown', 'unknown', null],
  ] as const)('%s in the case, %s as it is', (status, base, want) => {
    expect(line(results([row({ status })]), base)).toBe(want)
  })
  it('names the range when the loads get different power factors, and says why a case is not judged', () => {
    const r = results([row({ status: 'unknown', detail: 'No load-flow solution in 1 case: period 2030 hour 1 intact.' })],
      { loads: [load({}), load({ unit: 'ELY', pf_case: 0.82 }), load({ case: 'unity', pf_case: 1 })] })
    expect(line(r)).toBe('Not judged at load power factors 0.82 to 0.9. No load-flow solution in 1 case: period 2030 hour 1 intact.')
  })
  it('names what a pass needs, and the case at 1', () => {
    const r = results([row({ case: 'unity', check: 'campus_voltage', detail: 'with 5.0 Mvar from the site\'s inverters (rated power factor 0.95, assumed)' })])
    expect(line(r, 'pass', 'unity')).toBe('Also passes at load power factor 1: 0.951 pu in 2030, hour 12. With 5.0 Mvar from the site\'s inverters (rated power factor 0.95, assumed)')
  })
  it('is only under its own check', () => {
    expect(line(results([row({ check: 'pcc_reactive' })]))).toBeNull()
  })
})

describe('the line under the table', () => {
  const text = (r?: LoadPfResults | null) => {
    render(<LoadPfSummary results={r} />)
    return screen.getByTestId('load-pf-summary')
  }
  it('never lets a missing or failed stage read as holding', () => {
    expect(text(null).textContent).toContain('This run did not check other load power factors. Run the study again to add them.')
  })
  it('gives the reason when the stage could not run', () => {
    expect(text({ error: 'boom' }).textContent).toContain('The checks at other load power factors could not run: boom')
  })
  it('lists each varied load with the three power factors, and says what was held fixed', () => {
    const el = text(results([row({})], { equipment: 'bought' }))
    expect(el.textContent).toContain('Checked again with other power factors for 1 load')
    expect(el.textContent).toContain('With the purchased assets as they are; nothing was sized again. Other assumed values were not varied.')
    expect(el.querySelector('tbody')?.textContent).toContain('COOLING0.950.91')
  })
  it('says when no load is on a default, and names a load whose demand changed with both values', () => {
    const el = text(results([], { loads: [], demands: [
      { unit: 'DC', load: 'dc', pf: 0.95, source: 'measured', pf_project: 0.816, q_leading_mvar: 0 },
      { unit: 'SAME', load: 's', pf: 0.8165, source: 'user', pf_project: 0.81649, q_leading_mvar: 0 }] }))
    expect(el.textContent).toContain('No load has an assumed power factor, so none was varied.')
    expect(screen.getByTestId('load-pf-moved-DC').textContent).toContain('DC: the study used power factor 0.95 from the campus file; the project gives 0.816.')
    expect(screen.queryByTestId('load-pf-moved-SAME')).toBeNull()
  })
})
