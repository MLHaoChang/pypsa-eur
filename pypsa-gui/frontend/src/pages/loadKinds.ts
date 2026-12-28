// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// What a load can be: gridspine's `LOAD_KINDS` (gridspine/ingest/campus.py) in words, one map for the
// campus file form and the model assignment. A test fails when the engine has a kind this map lacks.
export const LOAD_KINDS: Record<string, { option: string; note: string }> = {
  it: { option: 'IT', note: 'An IT load.' },
  cooling: { option: 'Cooling', note: 'A cooling load.' },
  offices: { option: 'Office', note: 'An office load.' },
  process: { option: 'Process', note: 'A process load.' },
  electrolysis: { option: 'Electrolysis', note: 'An electrolysis load.' },
  residential: { option: 'Residential', note: 'A residential load.' },
  hospital: { option: 'Hospital', note: 'A hospital load.' },
  other: { option: 'Other', note: 'A load of another kind.' },
}
export const NOT_STATED = 'Not stated'
/** The power factor a load gets when nobody entered one: `IT_LOAD_PF` and `LOAD_PF` of
 *  gridspine/ingest/load_pf.py; a test keeps the two in step. */
export const defaultLoadPf = (kind: unknown): number => (kind === 'it' ? 0.98 : 0.95)
/** Two power factors that read the same to three digits. */
export const samePf = (a: number, b: number): boolean => Math.abs(a - b) < 5e-4
/** A kind as the campus file form lists it; one the map lacks is never shown raw. */
export const kindOption = (kind: string): string => (kind in LOAD_KINDS ? LOAD_KINDS[kind].option : 'another kind')
