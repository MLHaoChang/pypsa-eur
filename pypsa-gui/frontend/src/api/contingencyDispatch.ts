// GET /results/contingency_dispatch (DC study chain 26 PR3): the normal and
// emergency events result of the last solve, `backend/services/solver/contingency_dispatch_view.py`.
// The route never solves. 204 with nothing solved; 409 `solver_in_flight` while a solve runs and
// `network_busy` while a write runs. The fixture `src/test/fixtures/contingencyDispatch.json` is the
// reader's real output (backend/tests/test_contingency_dispatch_ui_fixture.py), so these types follow it.
import client from './client'

/** Each figure is null when the stored record does not hold a finite number (never 0). */
export interface ContingencyEvent {
  name: string | null
  kind: string | null
  /** A plain label: "Grid loss", "Unit trip", …, or "Event". */
  kind_label: string
  frequency_per_year: number | null
  duration_h: number | null
  /** `kind` is a plain noun: Unit, Battery, Grid link or Asset. */
  outaged: { kind: string; name: string }[]
  /** The stored length of `outaged`, before the route's cap. */
  outaged_total: number
  /** The event's share of the year, a fraction (f·D/8760). */
  weight: number | null
  cost: number | null
  covered: boolean | null
  served_share: number | null
  expected_shortfall_mwh_per_yr: number | null
  /** DC 27 PR1: the event's corrective dispatch, or null with the reason in `dispatch_message`. */
  dispatch: ContingencyDispatch | null
  /** Null only when hours are served: not recorded for this run, unreadable, or too large to keep. */
  dispatch_message: string | null
}

export type DispatchKind = 'generator' | 'storage' | 'import' | 'shed'

/** One stacked series: a kind and a carrier, one MW value per snapshot (null: not established, never 0).
 * Sign per kind: the engine stores every value at or above 0 (generator output, storage discharge, import
 * delivered at the site, shed); stage 2 has no charging. A negative value (storage charging) is passed as is. */
export interface DispatchSeries {
  kind: DispatchKind
  carrier: string
  mw: (number | null)[]
}

/** A window of the event's dispatch, capped per event (the worst-shed run inside one period when cut). */
export interface ContingencyDispatch {
  snapshots: string[]
  /** The investment period of a cut window on a multi-period run, else null. */
  period: string | null
  note: string | null
  series: DispatchSeries[]
  /** The run's snapshot count; null when the record does not hold it. */
  total: number | null
  shown: number
  truncated: boolean
  series_total: number
  series_dropped: number
  null_values: number
  /** True only for an uncut window with no dropped series and no null value. */
  complete: boolean
}

export interface CommonCauseSource {
  group: string | null
  beta: number | null
  /** Member name → [frequency per year, duration h]; [] when unreadable. */
  members: Record<string, (number | null)[]>
  members_total: number
}

export interface NotModelledList {
  component: 'Store' | 'Link'
  /** A plain sentence head served by the route. */
  label: string
  names: string[]
  total: number
}

export type DisclosureKey = 'coverage' | 'normal_stage' | 'network' | 'time_base'

export interface ContingencyReadable {
  title: string
  on: true
  readable: true
  total: number | null
  objective: number | null
  normal_cost: number | null
  emergency_cost: number | null
  expected_shortfall_mwh_per_yr: number | null
  critical_energy_mwh_per_yr: number | null
  time_base_h: number | null
  /** A fraction of the critical energy served (1 − shortfall / critical energy), not a percent. */
  availability: number | null
  events: ContingencyEvent[]
  critical_loads: string[]
  critical_loads_total: number
  voll: number | null
  common_cause: CommonCauseSource[]
  common_cause_total: number
  /** The engine's stored disclosure texts, as stored. The page shows `disclosures` instead. */
  scope: Record<DisclosureKey, string | null> & {
    not_modelled_not_credited: { Store: string[]; Link: string[] }
  }
  /** One plain sentence per stored disclosure; null when that disclosure is not in the record. */
  disclosures: Record<DisclosureKey, string | null>
  not_modelled: NotModelledList[]
  truncated: boolean
}

export type ContingencyPayload =
  | { title: string; on: false; message: string }
  | { title: string; on: true; readable: false; message: string }
  | ContingencyReadable

export const contingencyDispatchApi = {
  /** null on 204 (nothing solved). */
  get: () =>
    client.get<ContingencyPayload | ''>('/results/contingency_dispatch', { skipErrorToast: true })
      .then(r => r.data || null),
}
