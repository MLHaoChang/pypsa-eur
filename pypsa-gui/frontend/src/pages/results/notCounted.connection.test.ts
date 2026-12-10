// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { connectionCell } from './notCounted'

// The same payloads and sentences as backend/tests/test_flow_assumed_connection_rows.py (the report's cell).
const STAGED = {
  grid_connection_mw: 55, grid_connection_by_period: { '2027': 15, '2035': 55 },
  grid_import_peak_mw: 40, grid_import_peak_by_period: { '2027': 12, '2035': 40 },
  connection_check: 'within' as const, grid_connection_breaches: [],
}

describe('connectionCell on a staged plan (coherence 07, S19)', () => {
  it('reads each period against its own limit', () => {
    expect(connectionCell(STAGED as never)).toBe(
      "2027: peak import 12.0 MW of 15.0 MW · 2035: peak import 40.0 MW of 55.0 MW · within each period's limit")
  })

  it('names a period that is over its own limit', () => {
    const p = { ...STAGED, connection_check: 'exceeds' as const, grid_import_peak_by_period: { '2027': 20, '2035': 40 },
      grid_connection_breaches: [{ period: '2027', at: 'hour 5', margin_mw: 5 }] }
    const cell = connectionCell(p as never)
    expect(cell.startsWith('2027: peak import 20.0 MW of 15.0 MW · 2035: peak import 40.0 MW of 55.0 MW')).toBe(true)
    expect(cell).toContain('exceeds the limit in 2027')
  })
})
