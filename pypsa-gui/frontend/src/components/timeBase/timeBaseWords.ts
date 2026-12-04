// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// The words of the time-base fidelity view, one set for Guided and Expert. Figures arrive from the server;
// this file only formats them (never recomputes an error, a score or a band).
import type { FidelityBand, FidelityMetric, StressCase, TimeBaseFidelity } from '../../api/timeBaseFidelity'

export const BAND_WORDS: Record<FidelityBand, string> = { good: 'Good', fair: 'Fair', poor: 'Poor' }

/** Each metric's unit. The label is the server's (`FidelityMetric.label`), so the table, the sentences and the
 *  server's reasons name a metric one way. */
export const METRIC_UNITS: Record<FidelityMetric['id'], string> = {
  severity: 'MWh', peak_net_load: 'MW', renewable_yield: 'MWh',
}

const nf = (v: number, digits = 0) =>
  v.toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits })

export const fmtFigure = (v: number, unit: string) => `${nf(v, unit === 'MW' ? 1 : 0)} ${unit}`

/** "+7.6 %" / "-0.5 %": the minus is the plain hyphen the tables use elsewhere. */
export const fmtPct = (v: number) => `${v > 0 ? '+' : ''}${nf(v, 1)} %`

export const fmtShare = (p: number) => `${nf(p * 100)} %`

export function headline(d: TimeBaseFidelity): string {
  return `${d.n_days} days stand in for the year`
}

export function scoreLine(d: TimeBaseFidelity): string | null {
  const s = d.score
  if (s.value === null || s.band === null) return null
  return `Fidelity ${s.value} of 100 · ${BAND_WORDS[s.band]}`
}

export function bandKey(d: TimeBaseFidelity): string {
  const { tolerance_pct: good, fair_pct: fair } = d.score
  return `Good: within ${nf(good)} % · Fair: within ${nf(fair)} % · Poor: beyond ${nf(fair)} %`
}

export function worstLine(d: TimeBaseFidelity): string | null {
  const { worst_metric: id, worst_error_pct: err } = d.score
  const label = d.metrics.find(m => m.id === id)?.label
  if (id === null || err === null || !label) return null
  return `The biggest difference from the full year is in ${label.toLowerCase()}: ${nf(err, 1)} %.`
}

/** One plain sentence per stress case. */
export function stressSentence(c: StressCase): string {
  return `${c.name}, ${fmtShare(c.probability)} of years: other sources supply ${fmtFigure(c.severity_mwh, 'MWh')} and the net load peaks at ${fmtFigure(c.peak_net_load_mw, 'MW')}.`
}
