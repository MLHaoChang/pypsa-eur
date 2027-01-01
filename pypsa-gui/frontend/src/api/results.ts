// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// "Why this number" for the Guided Energy Hub study's figures (guided-results 02a route, 02b disclosure):
// GET /results/eh_study/why/{figure}, a provenance walk from the figure to the study run and each input it rests
// on, each pinned recorded-vs-current. Reads only.
import { client } from './client'

export type EhStudyWhyFigure = 'expected_shortfall' | 'design_cost' | 'verdict'

/** fresh: every input compared equal; stale: one changed; uncompared: one could not be compared. */
export type WhyState = 'fresh' | 'stale' | 'uncompared'

export interface WhyRecorded {
  label?: string
  recorded?: unknown
  /** Why the study's own value cannot be compared (not recorded, wrong type, busy). */
  unrecorded?: string
}

export interface WhyStep {
  node: string
  kind: string
  label: string
  value: unknown
  unit: string | null
  state: WhyState
  stamp: Record<string, unknown> | null
  stamp_missing: string[]
  via: { edge: string; from: string; recorded: WhyRecorded | null } | null
  broken: {
    reason: string
    compared: { field?: string | null; recorded?: unknown; current?: unknown; current_field?: string | null }
    uncompared: string[]
  } | null
}

export interface EhStudyWhy {
  target: { study: 'eh_study'; figure: EhStudyWhyFigure }
  node: string
  outcome: { state: WhyState; uncompared: string[]; complete: boolean; truncated: boolean; steps_total: number }
  steps: WhyStep[]
}

/** Read for the open project: no `project_id`, which the route compares with the open project's UUID (the
 *  frontend knows the project by name only; a name there is refused 409 `project_not_open`). */
export const getEhStudyWhy = (figure: EhStudyWhyFigure): Promise<EhStudyWhy> =>
  client.get(`/results/eh_study/why/${figure}`, { skipErrorToast: true })
    .then(r => r.data as EhStudyWhy)

export interface OutOfRange { what: 'lifetime' | 'discount rate'; rule: string }

/** `GET /results/objective_decomposition`: why the LP objective and the reported total system cost differ
 *  (template-e2e 18). `lp_total = cost_breakdown_total − nonextendable_fixed_cost_eur +
 *  period_weighting_adjustment_eur − reserve_revenue_eur + battery_wear_eur + residual_gap_eur`; the bridge fields are null under
 *  myopic foresight and rolling horizon (no single LP total), and every field may be null. */
export interface ObjectiveDecomposition {
  n_objective: number | null
  n_objective_constant: number | null
  /** The part of the constant that is existing assets' fixed cost; null when it cannot be told (a
   *  curtailment-cost run whose baseline did not survive a reload). */
  existing_asset_constant?: number | null
  lp_total: number | null
  cost_breakdown_total: number | null
  gap_eur: number | null
  lp_total_scope?: 'horizon' | 'last_period' | 'last_window'
  nonextendable_fixed_cost_eur: number | null
  period_weighting_adjustment_eur: number | null
  reserve_revenue_eur?: number
  /** The sizing's charge for cells that wear out before their stated life; no payment. Only where charged. */
  battery_wear_eur?: number
  battery_wear?: BatteryWear[]
  /** The same wear on the cost totals' basis: in what the solve minimised, in no total. */
  battery_wear_total_eur?: number
  /** Batteries whose cells have no price and life of their own: the sizing cannot count their wear. */
  battery_wear_not_charged?: string[]
  /** Of those, the ones with a lifetime or discount rate outside the limits: which one, and the limits in words. */
  battery_wear_out_of_range?: Record<string, OutOfRange>
  /** The stored record of the wear is damaged: the results leave the wear out. */
  battery_wear_unreadable?: boolean
  /** How the plan runs its process units, in words, and whether that needs a warning; absent without one. */
  process_plan?: { text: string; warn: boolean }
  residual_gap_eur: number | null
  /** The auto period discount the solve applied (its stamp); null when it applied none, "unknown" for a
   *  result solved before the stamp. */
  discount: { ref_year: number; real_rate: number } | null | 'unknown'
  /** The solve's objective less its lost-load cost: the Guided study's "cost before any shortfall costs"
   *  (`cost_at_target_eur`), the same number (template-e2e 58). Null when not established. */
  cost_before_shortfall_eur?: number | null
  /** Why it is null, in words. */
  cost_before_shortfall_reason?: string | null
  /** That cost is withheld: the solve is from an older version of the app. */
  cost_before_shortfall_out_of_date?: boolean
  /** Which solve answered (template-e2e 58): 'study' when the backend served the Guided study's own solve
   *  (`X-Results-Source: study`), 'live' for the project's own solve. Set by the client, not the payload. */
  served_from?: 'study' | 'live'
}

/** What the sizing charged one battery for the wear of its cells, per period and purchase stage. */
export interface BatteryWear {
  asset: string
  stage: string | null
  period: number | null
  mwh: number
  eur_per_year: number
  /** Null for a battery of size 0. */
  life_years: number | null
  stated_years: number
  /** The battery's own running cost (€/MWh), which counts on top. */
  own_cost: number
  /** The cycles are shallow: the charge is well above the real wear. */
  may_be_too_small: boolean
  /** The size in the stored result from before the sizing counted wear; null when there was none. */
  before_mw: number | null
}

export const RESULTS_SOURCE_HEADER = 'x-results-source'

/** 'study' when a results reply came from the study's solve (the `X-Results-Source` header), else 'live'. */
export function servedFrom(headers: unknown): 'study' | 'live' {
  const h = headers as { get?: (k: string) => unknown } | undefined
  const v = typeof h?.get === 'function' ? h.get(RESULTS_SOURCE_HEADER)
    : (headers as Record<string, unknown> | undefined)?.[RESULTS_SOURCE_HEADER]
  return v === 'study' ? 'study' : 'live'
}

/** Null when nothing is solved (204). */
export const getObjectiveDecomposition = (): Promise<ObjectiveDecomposition | null> =>
  client.get<ObjectiveDecomposition>('/results/objective_decomposition', { skipErrorToast: true })
    .then(r => (r.status === 204 ? null : { ...r.data, served_from: servedFrom(r.headers) }))
