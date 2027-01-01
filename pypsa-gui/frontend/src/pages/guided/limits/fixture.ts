// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { GuidedLimitsData } from './shape'

/** Example data from approved pictures 23 and 43, never a default for an open project. */
export const limitsFixture: GuidedLimitsData = {
  main: [
    { id: 'lowestVoltage', label: 'Lowest voltage', value: '95', unit: '% of normal', input: { type: 'number' }, source: 'gridCode', why: 'The design must hold voltage above this value.' },
    { id: 'highestVoltage', label: 'Highest voltage', value: '105', unit: '% of normal', input: { type: 'number' }, source: 'gridCode', why: 'The design must hold voltage below this value.' },
    { id: 'powerFactor', label: 'Power factor at the grid', value: '0.95 to 1', input: { type: 'text' }, source: 'gridCode', why: 'This range limits how much reactive power the site exchanges with the grid.' },
    { id: 'ramp', label: 'Fastest change of power at the grid', value: '4', unit: 'MW a minute', input: { type: 'number' }, source: 'gridCode', why: 'This sets how quickly power can change at the connection.' },
    { id: 'noise', label: 'Noise at the fence', value: 'no limit', unit: 'dB', input: { type: 'number' }, source: 'template', why: 'This caps the noise allowed at the edge of the site.' },
  ],
  more: [
    {
      id: 'quality',
      label: 'Power quality',
      summary: 'voltage distortion, at most: 3 % of the normal voltage',
      values: [{ id: 'distortion', label: 'Voltage distortion', value: '3', unit: '% of normal', input: { type: 'number' }, source: 'assumed' }],
    },
    {
      id: 'dips',
      label: 'Voltage dips and restart',
      summary: 'site stays on for: 150 ms',
      values: [{ id: 'rideThrough', label: 'Time the site stays on through a dip', value: '150', unit: 'ms', input: { type: 'number' }, source: 'assumed' }],
    },
  ],
  expertCount: 32,
  needed: [],
}
