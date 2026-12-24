// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LoadPfLines, LoadPfSummary } from './LoadPfChecks'
import type { CheckStatus, LoadPfCaseRow, LoadPfLoadRow, LoadPfResults } from '../api/campusElectrical'

const row = (over: Partial<LoadPfCaseRow>): LoadPfCaseRow => ({
  case: 'lower', check: 'campus_voltage', side: 'low', status: 'pass', value: 0.9512, limit: 0.9, unit: 'pu',
  worst_period: 2030, worst_hour: 12, worst_case: 'intact', source: 'code', detail: null,
  unsolved: 0, unsolved_period: null, unsolved_hour: null, unsolved_case: null, own_mvar: null, own_units: null, own_rating: null, ...over,
})
const load = (over: Partial<LoadPfLoadRow>): LoadPfLoadRow => ({
  case: 'lower', unit: 'COOLING', load_kind: 'cooling', project_kind: null, pf: 0.95, pf_case: 0.9, basis: 'assumed', ...over,
})
const results = (rows: LoadPfCaseRow[], over: Partial<LoadPfResults> = {}): LoadPfResults =>
  ({ equipment: 'as described', rows, loads: [load({}), load({ case: 'unity', pf_case: 1 })], demands: [], ...over })
const line = (r: LoadPfResults, base: CheckStatus = 'pass', kase = 'lower') => {
  render(<LoadPfLines check="campus_voltage" base={base} results={r} />)
  return screen.queryByTestId(`load-pf-${kase}-campus_voltage`)?.textContent ?? null
}

describe('the line under a check', () => {
  it.each([
    ['fail', 'pass', 'Pass, but fails at load power factor 0.9: 0.951 pu, 2030 · h12.'],
    ['fail', 'unknown', 'Fails at load power factor 0.9: 0.951 pu, 2030 · h12.'],
    ['pass', 'pass', 'Also passes at load power factor 0.9: 0.951 pu, 2030 · h12.'],
    ['pass', 'unknown', 'Passes at load power factor 0.9: 0.951 pu, 2030 · h12. The check itself is still not judged.'],
    ['pass', 'not_rated', 'Passes at load power factor 0.9: 0.951 pu, 2030 · h12. The check itself is still not judged.'],
    ['pass', 'not_rechecked', 'Passes at load power factor 0.9: 0.951 pu, 2030 · h12. The check itself is still not judged.'],
    ['unknown', 'pass', 'Not judged at load power factor 0.9.'],
    ['pass', 'fail', null],
    ['unknown', 'unknown', null],
  ] as const)('%s in the case, %s as it is', (status, base, want) => {
    expect(line(results([row({ status })]), base)).toBe(want)
  })
  const lost = { unsolved: 1, unsolved_period: 2030, unsolved_hour: 1, unsolved_case: 'intact' }
  it('says why a case is not judged, and the range when the loads get different power factors', () => {
    expect(line(results([row({ status: 'unknown', ...lost })])))
      .toBe('Not judged at load power factor 0.9: the load flow has no solution in 1 case (2030 · h1 · intact).')
    const r = results([row({ case: 'unity', status: 'unknown', ...lost, unsolved: 3 })],
      { loads: [load({ case: 'unity', pf_case: 0.82 }), load({ case: 'unity', unit: 'ELY', pf_case: 0.9 })] })
    expect(line(r, 'pass', 'unity'))
      .toBe('Not judged at load power factors 0.82 to 0.9: the load flow has no solution in 3 cases, first 2030 · h1 · intact.')
  })
  it('keeps a fail and names the unsolved cases after it', () => {
    expect(line(results([row({ status: 'fail', ...lost })])))
      .toBe('Pass, but fails at load power factor 0.9: 0.951 pu, 2030 · h12. The load flow also has no solution in 1 case (2030 · h1 · intact).')
  })
  it('says that a pass depends on the inverters', () => {
    const r = results([row({ case: 'unity', own_mvar: 18.3, own_units: 'inverters', own_rating: 'rated power factor 0.95, assumed' })])
    expect(line(r, 'pass', 'unity'))
      .toBe("Also passes at load power factor 1: 0.951 pu, 2030 · h12. Passes only with 18.3 Mvar from the site's inverters (rated power factor 0.95, assumed).")
  })
  it('does not let a pass with measures stand as checked when nothing was bought', () => {
    render(<LoadPfLines check="campus_voltage" base="fail" withMeasures="pass" results={results([row({ status: 'fail' })])} />)
    expect(screen.getByTestId('load-pf-measures-campus_voltage').textContent).toBe('The pass with measures was not checked at other load power factors.')
  })
  it('writes the value as the table does, so that a fail never looks like a pass', () => {
    const r = row({ check: 'pcc_reactive', status: 'fail', value: 21.8349, limit: 21.818, unit: 'Mvar' })
    render(<LoadPfLines check="pcc_reactive" base="pass" results={results([r])} />)
    expect(screen.getByTestId('load-pf-lower-pcc_reactive').textContent).toContain('fails at load power factor 0.9: 21.835 Mvar')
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
    expect(text({ error: 'boom' }).textContent).toContain('The checks at other load power factors could not run: boom. The results above still stand.')
  })
  it('lists each varied load with the three power factors, and says what was held fixed', () => {
    const el = text(results([row({}), row({ case: 'unity' }), row({ case: 'unity', check: 'pcc_reactive' })], { equipment: 'bought' }))
    expect(el.textContent).toContain('Checked again with other power factors for 1 load')
    expect(el.textContent).toContain('With the least-cost purchases as they are; nothing was sized again. Power factor 1 was checked for “Voltages inside the campus” and “PCC reactive power” only.')
    expect(el.querySelector('tbody')?.textContent).toContain('COOLING0.950.9Assumed1')
  })
  it('says that the joint choice was not checked, only when there is one', () => {
    const { rerender } = render(<LoadPfSummary results={results([row({})], { equipment: 'bought' })} joint />)
    const said = screen.getByTestId('load-pf-joint')
    expect(said.textContent).toBe('The joint optimisation’s choice was not checked at other load power factors.')
    expect(said.closest('details')).toBeNull()
    rerender(<LoadPfSummary results={results([row({})], { equipment: 'bought' })} />)
    expect(screen.queryByTestId('load-pf-joint')).toBeNull()
    rerender(<LoadPfSummary results={results([], { loads: [] })} joint />)                 // nothing was checked at all
    expect(screen.queryByTestId('load-pf-joint')).toBeNull()
  })
  it('says outside the fold what was not covered', () => {
    const el = text(results([row({})]))
    const said = [...el.querySelectorAll('p')].find(p => p.textContent?.startsWith('Other assumed values'))
    expect(said?.textContent).toBe('Other assumed values were not varied, and leading power factors were not checked.')
    expect(said?.closest('details')).toBeNull()
  })
  it('names both kinds of a contradicted load, and the source of an electrolyser\'s lower value', () => {
    const el = text(results([row({})], { loads: [
      load({ unit: 'X', load_kind: 'it', project_kind: 'cooling', pf: 0.98 }), load({ unit: 'ELY', load_kind: 'electrolysis', pf_case: 0.82, basis: 'simulated' })] }))
    expect(screen.getByTestId('load-pf-kind-X').textContent).toBe('“X”: the campus file says IT, but the project says Cooling. The study used power factor 0.98 from the file; the lower value is the one for Cooling. Set the same kind in both and run the study again.')
    expect(screen.queryByTestId('load-pf-kind-ELY')).toBeNull()
    expect(el.textContent).toContain('0.82Simulation of one design')
    expect(el.textContent).toContain('A thyristor rectifier without filters draws more reactive power than this')
  })
  it('says when no load is on a default, and names a load whose demand changed with both values', () => {
    const el = text(results([], { loads: [], demands: [
      { unit: 'DC', load: 'dc', pf: 0.95, source: 'measured', pf_project: 0.816, q_leading_mvar: 0 },
      { unit: 'SAME', load: 's', pf: 0.8165, source: 'user', pf_project: 0.81649, q_leading_mvar: 0 }] }))
    expect(el.textContent).toContain('No load has an assumed power factor, so no other values were checked.')
    expect(screen.getByTestId('load-pf-moved-DC').textContent).toContain('“DC”: the study used power factor 0.95 from the campus file, but the project gives 0.816. Set the same value in both and run the study again.')
    expect(screen.queryByTestId('load-pf-moved-SAME')).toBeNull()
  })
})
