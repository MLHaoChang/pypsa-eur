// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// DC study chain step 3 (issue 12): how well the linked representative days stand in for the year.
// One read-only route, `GET /projects/{name}/time-base-fidelity`. Every figure, the score and the
// band come from the server; the frontend only words and draws them.
import { AxiosError } from 'axios'
import client from './client'

export interface FidelityMetric {
  id: 'severity' | 'peak_net_load' | 'renewable_yield'
  label: string
  full: number
  linked: number
  /** Signed, in %. Null when the full-year figure is zero or not finite; then `reason` says why. */
  error_pct: number | null
  reason: string | null
}

export type FidelityBand = 'good' | 'fair' | 'poor'

export interface FidelityScore {
  /** 0 to 100. Null when any metric has no error; then `reason` says why. */
  value: number | null
  band: FidelityBand | null
  basis: string
  worst_metric: FidelityMetric['id'] | null
  worst_error_pct: number | null
  tolerance_pct: number
  fair_pct: number
  reason: string | null
}

export interface StressCase {
  id: string
  name: string
  /** 0 to 1. */
  probability: number
  severity_mwh: number
  peak_net_load_mw: number
  renewable_yield_mwh: number
}

export interface DurationCurve {
  hours: number[]
  net_load_mw: number[]
  total_hours: number
}

export interface MemberTrace {
  id: string
  name: string
  timestamps: string[]
  net_load_mw: number[]
}

export interface TimeBaseFidelity {
  n_days: number
  steps_linked: number
  steps_full: number
  total_hours: number
  metrics: FidelityMetric[]
  score: FidelityScore
  stress_cases: StressCase[]
  duration_curves: { full: DurationCurve; linked: DurationCurve }
  member_traces: MemberTrace[]
  notes: string[]
}

/** The route's refusal kind for a project that does not use linked days: the view does not apply, so it shows nothing. */
export const NOT_LINKED_KIND = 'time_base_not_linked'

interface NotLinked { state: 'not_linked'; error_kind: string; message: string }

export class FidelityRefusal extends Error {
  constructor(message: string, readonly status: number | null, readonly kind: string | null = null) {
    super(message)
  }
}

/** The 409's sentence: a plain string, or the busy notice's `{ message }` object. */
function refusalText(e: unknown): FidelityRefusal {
  if (e instanceof AxiosError) {
    const d = e.response?.data?.detail
    const text = typeof d === 'string' ? d : typeof d?.message === 'string' ? d.message : null
    const kind = typeof d?.error_kind === 'string' ? d.error_kind : null
    if (e.response?.status === 409 && text) return new FidelityRefusal(text, 409, kind)
    return new FidelityRefusal('', e.response?.status ?? null)
  }
  return new FidelityRefusal('', null)
}

export const timeBaseFidelityApi = {
  get: (project: string) =>
    client.get<TimeBaseFidelity | NotLinked>(`/projects/${encodeURIComponent(project)}/time-base-fidelity`)
      .then(r => {
        // An expected state answered 200 (no 4xx in the console); the views keep reading it as the refusal.
        if ('state' in r.data && r.data.state === 'not_linked') throw new FidelityRefusal(r.data.message, 409, NOT_LINKED_KIND)
        return r.data as TimeBaseFidelity
      }, e => { throw refusalText(e) }),
}
