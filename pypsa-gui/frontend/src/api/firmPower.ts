// GET /results/firm_power (DC study chain 20, follow-up (a)): firm power after
// a unit trip, per period, and the cost split by asset and technology, from
// `backend/services/solver/firm_power_view.py`. The route never solves. 204
// when no run is served (null here), 409 `solver_in_flight` while a solve runs
// and `network_busy` while a write runs (raised quietly here).
import client from './client'

/** The figures of one period; null when the record does not hold it (`unknown` names those keys). */
export interface FirmPowerPeriod {
  /** "ALL" on a run without investment periods, else the period's year. */
  period: string
  k: number | null
  peak_mw: number | null
  solved_firm_mw: number | null
  loss_assumed_mw: number | null
  loss_built_mw: number | null
  forced_by_unbuilt_mw: number | null
  margin_after_trip_mw: number | null
  unknown: string[]
  /** How the solve counted built units (a part-built unit trips whole); null when it never finished. */
  built_units_basis: string | null
}

export interface CostSplitRow {
  component: string
  name: string
  carrier: string
  extendable: boolean
  capacity: number
  capex_eur: number
  opex_eur: number
  total_eur: number
  capex_fixed_eur: number
}

export interface CostSplit {
  rows: CostSplitRow[]
  by_carrier: Record<string, { capex_eur: number; opex_eur: number; total_eur: number }>
  total_eur: number
  residual: { objective_constant: number; unexplained: number }
  objective: number
}

export interface CostSplitRefused { refused: string; code: string; error_kind: string }

export interface FirmPowerPayload {
  /** True: the solve kept the facts. False: the rule was off. Null: it was on but this copy kept none. */
  on: boolean | null
  reason: string | null
  k_setting?: number
  availability_target?: number | null
  bess_duration_h?: number | null
  periods: FirmPowerPeriod[] | null
  cost_split: CostSplit | CostSplitRefused
}

export const isRefused = (s: CostSplit | CostSplitRefused): s is CostSplitRefused => 'refused' in s

export const firmPowerApi = {
  get: () =>
    client.get<FirmPowerPayload>('/results/firm_power', { skipErrorToast: true })
      .then(r => (r.status === 204 ? null : r.data)),
}
