import { expect, it } from 'vitest'
import type { LoadReactiveBasis } from '../../api/types'
import { badLoadPf, loadPfHint } from './LoadPowerFactorHint'

const basis = (more: Partial<LoadReactiveBasis> = {}): LoadReactiveBasis =>
  ({ load: 'Mill', source: 'assumed', pf: 0.95, series: false, file_zero: false, ...more })
const OWN = 'this load has its own reactive demand'

it.each([
  ['', '0', basis(), 'Assumed: 0.95'],
  ['0.9', '0', basis(), null],
  ['', '3', basis(), `Not needed: ${OWN}.`],
  ['0.9', '3', basis(), `Not used: ${OWN}, which counts first. Set that to 0 to use the power factor.`],
  ['0.9', '0', basis({ source: 'project', series: true }), `Not used: ${OWN}, which counts first. Remove its hourly series to use the power factor.`],
  ['', '0', basis({ source: 'campus file', pf: 0.82 }), 'From the campus file: 0.82'],
  ['0.9', '0', basis({ source: 'campus file', pf: 0.82 }), 'The campus file says 0.82 for this load. The value here is used.'],
  ['0.82', '0', basis({ source: 'campus file', pf: 0.82 }), null],
  ['', '0', basis({ source: 'project', pf: 1, file_zero: true }), 'From the grid file: 0 MVAr.'],
  ['0.9', '0', basis({ source: 'project', pf: 1, file_zero: true }), 'The grid file gives this load 0 MVAr. The value here is used.'],
  // the reactive demand was just set to 0 in this form: what counts then is not known before the save
  ['', '0', basis({ source: 'project', pf: 0.8 }), null],
  ['0.9', '0', undefined, null],
])('says what counts: "%s" with %s Mvar', (text, q, b, want) => {
  expect(loadPfHint(text, q, b)?.text ?? null).toBe(want)
})

it.each(['0', '-0.9', '1.01', '95', 'abc'])('refuses %s', text => {
  expect(badLoadPf(text)).toBe(true)
  expect(loadPfHint(text, '3', basis())).toEqual({ text: 'Enter a number above 0 and up to 1.', warn: true })
})

it.each(['', ' ', undefined, '1', '0.001'])('takes %s', text => {
  expect(badLoadPf(text)).toBe(false)
})

it.each(['switched off', 'not on an AC bus'] as const)('says that a number is not used for a load that is %s', unused => {
  expect(loadPfHint('0.9', '3', { load: 'Mill', unused })).toEqual({ text: `Not used: this load is ${unused}.`, warn: true })
  expect(loadPfHint('', '3', { load: 'Mill', unused })).toBeNull()
})
