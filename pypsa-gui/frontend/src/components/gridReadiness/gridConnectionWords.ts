// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07b (DC-COH-D3 (a)): the one word map of the "Grid connection" card and the scorecard it
// opens. Both import these words, so a label cannot read two ways (gridConnectionWords.parity.test.tsx).
import type { CheckStatus, ComplianceRow, GridReadinessVerdict } from '../../api/campusElectrical'

export const CONNECTION_WORDS = {
  card: 'Grid connection',
  connectionType: 'Connection type',
  limit: 'Connection limit',
  faultLevel: 'Fault level at the connection point',
  gridCode: 'Grid code',
  /** The one link from every count to the scorecard. */
  openScorecard: 'Open the scorecard ›',
  afterRun: 'After the run: grid checks at the connection point',
  checksTab: 'Checks',
  complianceTab: 'Grid compliance (TRGC)',
} as const

export const VERDICT_WORDS: Record<GridReadinessVerdict, string> = {
  pass: 'Pass', warn: 'Warn', fail: 'Fail', unknown: 'Unknown',
}


/** The campus run's PCC grid checks, named once: the results panel and the scorecard's "after the run" rows. */
export const CHECK_LABEL: Record<ComplianceRow['check'], string> = {
  pcc_reactive: 'PCC reactive power',
  pcc_voltage: 'PCC voltage',
  campus_voltage: 'Voltages inside the campus',
  transformer_loading: 'Transformer loading',
  switchgear: 'Switchgear short circuit',
  cable_loading: 'Cable loading',
  switch_loading: 'Current through switches',
  switch_fault_level: 'Fault current through switches',
  switch_over: 'After switching over',
  pcc_q_band: 'Reactive power band against active power at the PCC',
  pcc_power_factor: 'Minimum power factor at the PCC',
}
export const STATUS_TEXT: Record<CheckStatus, string> = {
  pass: 'pass', fail: 'fail', not_rated: 'not rated', not_rechecked: 'not re-checked', unknown: 'not checked',
}

/** A verdict as written: one that rests on an assumed value is never a bare "pass" or "fail" (INPUT-ASSUMED-1). */
export function statusText(s: CheckStatus, onAssumed?: string | null): string {
  return (s === 'pass' || s === 'fail') && onAssumed ? `${STATUS_TEXT[s]}, on 1 assumed value` : STATUS_TEXT[s]
}

/** A check the map does not know yet reads generically, never as its raw key. */
export const GENERIC_CHECK_LABEL = 'Grid check'
