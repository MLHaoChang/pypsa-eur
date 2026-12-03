// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// The words of the time-base fidelity view, one set for Guided and Expert. Figures arrive from the server;
// this file only formats them (never recomputes an error, a score or a band).
import type { FidelityBand, FidelityMetric, StressCase, TimeBaseFidelity } from '../../api/timeBaseFidelity'

export const BAND_WORDS: Record<FidelityBand, string> = { good: 'Good', fair: 'Fair', poor: 'Poor' }

/** Each metric in the user's words, with its unit. */
export const METRIC_WORDS: Record<FidelityMetric['id'], { label: string; unit: string }> = {
  severity: { label: 'Energy from other sources', unit: 'MWh' },
  peak_net_load: { label: 'Peak net load', unit: 'MW' },
  renewable_yield: { label: 'Renewable yield', unit: 'MWh' },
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
  if (id === null || err === null) return null
  return `The biggest difference from the full year is in ${METRIC_WORDS[id].label.toLowerCase()}: ${nf(err, 1)} %.`
}

/** One plain sentence per stress case. */
export function stressSentence(c: StressCase): string {
  return `${c.name}, ${fmtShare(c.probability)} of years: other sources supply ${fmtFigure(c.severity_mwh, 'MWh')} and the net load peaks at ${fmtFigure(c.peak_net_load_mw, 'MW')}.`
}
