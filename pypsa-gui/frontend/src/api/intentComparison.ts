// The preference comparison of the asset-sizing loop (AS-10), `POST /api/projects/{name}/intent-comparison`.
import client from './client'

export type DesignIntent = 'A' | 'B' | 'C' | 'D' | 'E'
/** The preset table of `backend/models/design_intent.py`; `designIntents.parity.test.ts` fails when they drift. */
export const DESIGN_INTENTS: { id: DesignIntent; label: string }[] = [
  { id: 'A', label: 'Replace the gensets' },
  { id: 'B', label: 'Keep the gensets + MV smoothing BESS' },
  { id: 'C', label: 'Keep the gensets, no new BESS' },
  { id: 'D', label: 'No UPS (BESS-EPS in parallel)' },
  { id: 'E', label: 'MV UPS (series)' },
]

/** `pass` only for a converged loop with no failing or unresolved check. */
export type Outcome = 'pass' | 'fail' | 'not_converged' | 'unresolved' | 'failed' | 'aborted'
export type CheckState = 'ok' | 'fail' | 'unresolved' | 'not_run'

export interface IntentSpecIn { intent: DesignIntent; backup_autonomy_h?: number }
export interface IntentRow {
  intent: DesignIntent
  status: string
  outcome: Outcome
  verdict: string
  cost_eur: number | null
  /** Captured when the scenario was prepared. Older comparisons have no basis. */
  cost_basis?: 'annual' | 'staged'
  /** Why the cost is not that of the sizes shown; null when it is. */
  cost_note?: string | null
  assets: Record<string, { value: number; unit: 'MW' | 'MWh' | 'Mvar' }>
  transformer_mva: number | null
  statcom_mvar: number | null
  checks: { name: string; state: CheckState; value: number | null; limit: number | null; note: string }[]
  basis_note: string
  warnings: string[]
  /** The three parts of `warnings`: the grid code's, the sizing loop's (the user should act on them), and the loop's
   *  notes, which state a fact (an existing transformer). */
  grid_code_warnings?: string[]
  loop_warnings?: string[]
  loop_notes?: string[]
  backup_autonomy_h: number | null
  backup_energy_mwh: number | null
  /** The row's control-settings sheet: whether it passed and its flags; null when it has none (not converged). */
  sheet_ok?: boolean | null
  sheet_flags?: string[] | null
  /** DC 20 (a): the loop's firm-power facts; absent when it had none. */
  firm_power?: IntentFirmPower
}

/** `sizing_loop_runner.firm_power_facts`: the k a reliability (RAM) row applied, and each period's k and loss. */
export interface IntentFirmPower {
  ram: { ram_k: number | null; existing_k: number | null; firm_power_k: number | null; kept_existing: boolean } | null
  periods: Record<string, {
    k: number; loss_assumed_mw: number; loss_built_mw: number; forced_by_unbuilt_mw: number
    solved_firm_mw: number; margin_after_trip_mw: number
  }> | null
}
export interface IntentComparisonRequest {
  intents: IntentSpecIn[]
  critical_mw: number
  inputs: Record<string, unknown>
  /** The campus study's grid-code profile id; null = none set. */
  grid_code: string | null
}
export type JobStatus = 'running' | 'done' | 'failed' | 'aborted'
export type RowProgress = 'queued' | 'running' | 'done'
/** The point-of-connection values the PQ and Pst checks read (`intent_inputs.PQ_COLUMNS`). */
export type PqField = 'x_pu' | 'pf' | 'pf_req' | 's_n_mva' | 'p_cap_mw' | 'statcom_capital_cost'
/** One project-held input: its value, where it came from in words, and its kind (`intent_inputs.KINDS`). */
export interface Sourced<T> { value: T | null; source: string | null; kind?: SourceKind; reason?: string }
export type SourceKind = 'project' | 'assumed' | 'load_envelope' | 'grid_code'
export interface Envelope {
  phases: unknown[]
  max: { swing_mw: number; oscillation_amplitude_mw: number; oscillation_period_s: number }
}
/** `GET .../intent-comparison/defaults`: what a run takes for each input the request leaves out. */
export interface IntentInputDefaults {
  link: Sourced<string>
  ramp_mw_per_min: Sourced<number>
  envelope: Sourced<Envelope>
  pq: Partial<Record<PqField, Sourced<number>>>
  /** The grid code the campus study applies: its saved one, else its default. */
  grid_code: { value: string | null; title: string | null; source: 'saved' | 'default' }
  /** That code's Pst limit (shipped or the project's own code), or a reason. */
  pst_limit: Sourced<number>
}
export interface IntentJob {
  /** Names this run, so a pick names the comparison the user saw (DC 10a). */
  job_id?: string
  status: JobStatus
  progress: Record<string, RowProgress>
  rows: IntentRow[]
  error: string | null
  /** The inputs the run used, each with its source ("project", "request", or an "assumed ..." note). */
  inputs?: { values: Record<string, unknown>; sources: Record<string, string | Record<string, string>> } | null
}

const base = (project: string) => `/projects/${encodeURIComponent(project)}/intent-comparison`
const quiet = { skipErrorToast: true } as const

export const intentComparisonApi = {
  start: (project: string, body: IntentComparisonRequest) =>
    client.post<IntentJob>(base(project), body, quiet).then(r => r.data),
  /** null: no comparison has run for this project. */
  get: (project: string) =>
    client.get<IntentJob | null>(base(project), quiet).then(r => r.data ?? null),
  /** `link`: the link the user chose; `pq` is then that link's, the values a run on it takes. */
  defaults: (project: string, link?: string) =>
    client.get<IntentInputDefaults>(`${base(project)}/defaults`, { ...quiet, params: link ? { link } : undefined })
      .then(r => r.data),
  /** Keep `intent`'s control-settings sheet of run `job_id` (DC 10a). 409 run not held or not done, 404 no such
   *  intent, 422 not converged. */
  choose: (project: string, job_id: string, intent: DesignIntent) =>
    client.post<{ intent: string }>(`${base(project)}/choose`, { job_id, intent }, quiet).then(r => r.data),
  abort: (project: string) => client.post<{ status: string; aborting: boolean }>(`${base(project)}/abort`, {}, quiet).then(r => r.data),
}
