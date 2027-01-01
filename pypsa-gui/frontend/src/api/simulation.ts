import client from './client'
import type { SiteParams } from '../pages/hubDesign/genericSite'
import type { StepClock } from '../pages/results/StepClockNote'
import type { SolverConfig, SimulationStatus, PreflightResult, ProcessView, GridRiskProduction } from './types'

export const simulationApi = {
  getSolverConfig: () => client.get<SolverConfig>('/simulation/solver_config').then(r => r.data),
  updateSolverConfig: (cfg: Partial<SolverConfig>) => client.put<SolverConfig>('/simulation/solver_config', cfg).then(r => r.data),
  checkSolvers: () => client.get<Record<string,boolean>>('/simulation/check_solvers').then(r => r.data),
  // Operator-controlled feature flags. Currently exposes `user_code_enabled`
  // which the UI uses to disable the `extra_functionality_code` textarea
  // unless the operator has set PYPSA_GUI_ALLOW_USER_CODE=1 server-side.
  getCapabilities: () => client.get<{ user_code_enabled: boolean }>('/simulation/capabilities').then(r => r.data),
  preflight: () => client.post<PreflightResult>('/simulation/preflight').then(r => r.data),
  // Periodized per-asset capital cost (PyPSA's annuity applied where the
  // user typed overnight_cost). Keyed as {component_attr: {asset_name: value}}.
  // Use this in capacity-expansion CAPEX views to avoid €0 rows on assets
  // that have overnight_cost set but capital_cost=0.
  getAssetCosts: () => client.get<AssetCostMap>('/simulation/asset_costs').then(r => r.data),
  run: () => client.post('/simulation/run'),
  abort: () => client.post('/simulation/abort'),
  // Disown a stuck "running" state when the worker thread is still alive but
  // we want to give up on it (e.g. the user lost the SSE log and decides the
  // solve is genuinely hung). Backend marks the old worker as orphaned so its
  // final state write is suppressed, and a new /run can start. The old solver
  // still holds the PyPSA lock until it finishes natively — if the new /run
  // blocks on that lock, only a backend restart frees it.
  forceReset: () => client.post('/simulation/force_reset'),
  getStatus: () => client.get<SimulationStatus>('/simulation/status').then(r => r.data),
  // Timeout-aware variants for `abortRunningSim` in projectActions, which
  // needs to bail out fast when the backend is hung in solver native code —
  // axios' default 30 s timeout would otherwise turn every probe in the
  // poll loop into a 30 s wait. Separate methods (rather than an optional
  // arg on the existing ones) so React Query queryFn signatures stay
  // unchanged.
  abortFast: (timeoutMs: number) =>
    client.post('/simulation/abort', undefined, { timeout: timeoutMs }),
  getStatusFast: (timeoutMs: number) =>
    client.get<SimulationStatus>('/simulation/status', { timeout: timeoutMs }).then(r => r.data),
  // Authoritative lock-released check — the `/status.running` flag flips
  // to `false` the moment `/abort` is called (just a flag set), but the
  // PyPSA lock isn't released until the solver's HiGHS/Gurobi native
  // code finishes the current iteration. Project-switch flows MUST wait
  // for this to return `lock_held: false` before attempting load.
  // Returns instantly thanks to non-blocking `lock.acquire(blocking=False)`
  // — safe to poll every 500 ms without measurable backend load.
  getLockStatus: (timeoutMs: number) =>
    client.get<{ lock_held: boolean; worker_alive: boolean }>(
      '/simulation/lock_status', { timeout: timeoutMs },
    ).then(r => r.data),
  // Replay buffer of solver log lines. Backend keeps a ring of ~5k lines per
  // solve so the frontend can reconstruct the log after a page reload or SSE
  // reconnect (the in-memory Zustand log store doesn't persist across page
  // refreshes). `running` mirrors /status.running for a single round-trip.
  getLogHistory: () =>
    client.get<{ lines: string[]; running: boolean }>('/simulation/log_history').then(r => r.data),
}

export interface CostBreakdown {
  // capex           — annualised FIXED cost of ALL installed capacity:
  //                   annuitised investment + fixed O&M, i.e. what the LP
  //                   objective paid (PyPSA's periodized_cost × capacity)
  // fom             — the fixed-O&M share already INCLUDED in `capex` (and
  //                   in `total`), broken out; capex − fom is investment only
  // capex_expansion — annualised fixed cost of NEW capacity built this run
  // capex_lifetime  — PV of the UPFRONT investment (no FOM) summed over assets
  // capex_expansion_lifetime — same as capex_expansion, upfront basis (no FOM)
  // The "_lifetime" fields back the "Total over lifetime" toggle on the
  // CapacityExpansion tab. OPEX stays per-year — multiplying it by lifetime
  // would mix construction cost with operating cost and break LCOE intuition.
  //
  // EVERY `*_lifetime` field is `number | null`. `null` means the backend
  // could not resolve an upfront (overnight) cost for at least one component
  // class — it is NOT a zero, and `?? 0` on any of them is precisely the bug
  // this nullability exists to prevent. Nulls propagate: an unknown class
  // makes the horizon total unknown too, because a total that silently omits
  // a component (Line was 95.8% of one user's CAPEX) reads as an answer.
  // `capex_lifetime_available` below is the matching summary flag.
  // The ANNUALISED fields are never null — they come from `n.statistics()`
  // and owe nothing to the upfront-cost resolve — except the expansion ones
  // (`capex_expansion`, `storage_capex_expansion`, per-component
  // `capex_expansion`): those are null when the expansion compute failed.
  capex: number
  capex_lifetime: number | null
  capex_expansion: number | null
  capex_expansion_lifetime: number | null
  opex: number
  total: number
  // What the CO₂ price costs, already inside `opex` and `total`. The penalty for
  // unserved energy is in neither. Optional: an older response has no such field.
  co2_cost?: number | null
  // What the CO₂ price pays for removed CO₂: 0 or below, inside `opex` and `total`.
  co2_removal_credit?: number | null
  // False when the backend could not resolve an upfront cost for some
  // component class. Optional because a response cached from a backend older
  // than this field has no opinion; read it as `!== false`, never `=== true`.
  capex_lifetime_available?: boolean
  /** What the plan counts for lines it sized in a ring (E1-42), one text each. */
  ring_notes?: string[]
  // Σ curtailment_t × curtailment_cost over renewables that opted in.
  // Already weighting-aware (snapshot × period years). Zero unless the
  // user set curtailment_cost > 0 on a renewable generator.
  curtailment_cost: number
  /** What the converter (PCS) and STATCOM sizes rest on; empty without them. */
  pcs_statcom_notes?: string[]
  // CAPEX-expansion bucket for StorageUnit + Store only — quick "how much
  // of the new investment goes into storage" KPI for the cost overview.
  fuel?: Array<{
    generator: string; carrier: string
    fuel_mwh: number | null; no_load_fuel_mwh: number | null
    fuel_cost_eur: number | null; no_load_cost_eur: number | null
  }>
  run_hours?: Array<{
    generator: string; carrier: string; counted_from: 'status' | 'dispatch'
    hours_run: number | null; om_cost_eur: number | null
    /** A modular committable unit only: its module size; `hours_run` is then module-hours. */
    module_mw?: number
  }>
  storage_capex_expansion: number | null
  storage_capex_expansion_lifetime: number | null
  // The commercial terms the solve charged; the note says how a sampled
  // year's monthly demand charge was taken to twelve months.
  commercial?: { demand_charge_note?: string } | null
  by_component: Array<{
    component: string
    capex: number
    capex_lifetime: number | null
    capex_expansion: number | null
    capex_expansion_lifetime: number | null
    opex: number
    fom?: number
    total: number
  }>
  by_carrier:   Array<{ component: string; carrier: string; capex: number; opex: number; fom?: number; total: number }>
  // Multi-period only: per-period roll-up of capex + opex with the per-period
  // investment_period_weightings.years multiplier baked in. Sum across this
  // list equals the top-level `capex` / `opex` numbers. Single-period
  // networks emit an empty list.
  by_period: Array<{
    period: number | string
    capex: number
    opex: number
    fom?: number
    total: number
    /** What the CO₂ price costs in the period, inside `opex`. */
    co2_cost?: number | null
    /** What the CO₂ price pays for removed CO₂ in the period: 0 or below, inside `opex`. */
    co2_removal_credit?: number | null
    by_component: Array<{ component: string; capex: number; opex: number; fom?: number }>
    // Per-carrier breakdown WITHIN the period. Lets the Dispatch tab's
    // "OPEX by carrier" section respect the period selector (when a
    // specific period is picked, use this; otherwise fall back to the
    // horizon-wide `by_carrier` at the root).
    by_carrier?: Array<{ carrier: string; capex: number; opex: number; fom?: number }>
  }>
}

// Per-asset CAPEX inputs.
//   capital_cost     — annualised cost per unit (LP-objective value). Always
//                       a real, finite number — independent of whether the
//                       upfront cost below resolves.
//   overnight_cost   — nominal upfront lump-sum per unit (PyPSA's
//                       `comp.overnight_cost`, either as-typed or back-
//                       calculated). Same value for every asset
//                       regardless of when it's built.
//   overnight_cost_pv — present value of overnight_cost, discounted from
//                       the asset's build_year back to the model's
//                       reference year (= min build_year across assets)
//                       at the per-asset discount_rate. For year-0 builds
//                       this equals overnight_cost. The "Total investment"
//                       toggle uses this so future-year capex is shown
//                       in today's money — e.g. a 2035 build at 7% looks
//                       smaller than a 2025 build of the same nominal €/MW.
//
//   `overnight_cost` / `overnight_cost_pv` are `number | null`. `null` means
//   the backend could not resolve THIS asset's upfront cost — see
//   `overnight_cost_available`. NOT a zero, and never a stand-in for
//   `capital_cost` (a different unit: EUR/MW/yr vs EUR/MW — substituting one
//   for the other was the defect this nullability exists to prevent).
//   overnight_cost_available — false exactly when the two fields above are
//                       null for this asset. Optional because a response
//                       cached from a backend older than this field has no
//                       opinion; read it as `!== false`, never `=== true`.
//   lifetime         — years, kept for tooltips / CSV.
//   build_year       — optional; only present when the asset carries one.
export type AssetCostMap = Record<string, Record<string, {
  // Annuitised INVESTMENT per unit of capacity per year (PyPSA's
  // `capital_cost` accessor, no FOM). null: a switched-off part without one.
  capital_cost: number | null
  // Fixed O&M per unit of capacity on the SAME basis as capital_cost: the
  // typed annual figure × the share of a year the model covers.
  fom_cost: number
  // Fixed O&M as typed, per unit of capacity per year.
  fom_cost_annual?: number
  // capital_cost + fom_cost — PyPSA's `periodized_cost`, the coefficient the
  // LP objective paid per unit of optimised capacity. This is the asset's
  // fixed cost, null without a capital cost; the "Annualised" cost mode reads it so the per-asset table
  // agrees with cost_breakdown.capex and the Economics tab's fixed cost.
  fixed_cost: number | null
  overnight_cost: number | null
  overnight_cost_pv: number | null
  overnight_cost_available?: boolean
  lifetime: number
  build_year?: number
}>>

// Result-source: which result set to read for time-series endpoints.
// Forwarded as `?source=lopf|ac_pf` so the backend's helper `_result_df`
// picks the right snapshot. Defaults to 'lopf' so calls without an explicit
// arg keep current behaviour. Exported — CanvasResultsContext.tsx imports
// this rather than redeclaring a duplicate local type.
export type ResultSource = 'lopf' | 'ac_pf'

export interface TSRange { from: number; to: number }

/**
 * Query params for a time-series result request.
 *
 * Omitting `range` produces exactly the request shape that existed before
 * ranges: no `from`, no `to`, and a response with no `range` block. That is
 * what lets unconverted callers keep working untouched.
 */
const tsParams = (s?: ResultSource, range?: TSRange) => {
  const params: Record<string, string | number> = {}
  if (s) params.source = s
  if (range) { params.from = range.from; params.to = range.to }
  return Object.keys(params).length > 0 ? { params } : undefined
}

// Per-period entry in the LCOH payload. One per investment period in
// multi-period runs (flat runs return `by_period: []`).
export interface LcohPeriodEntry {
  period: number
  h2_produced_mwh: number
  capex_eur: number          // fixed cost (CAPEX + FOM) allocated to this period
  fom_eur?: number           // the FOM share of capex_eur
  vom_cost_eur: number
  electricity_cost_eur: number
  lcoh_eur_per_mwh_h2: number | null
  lcoh_eur_per_kg_h2: number | null
}

// ── GET/POST /results/mc — the sequential-MC study (adequacy spec §4/§5) ────
//
// A SIBLING payload, deliberately not folded into AdequacyReport: the MC is an
// engine-local study like the COPT, so its keys mirror
// `services/adequacy/mc.py`'s metrics dict and `services/adequacy/elcc.py`'s
// nine-key row VERBATIM. Renaming anything here would fork the contract.

/** How a reliability run treats one battery (`grid_connection.BatteryUse`). */
export interface BatteryUse {
  battery: string
  use: 'held' | 'controlled' | 'off_grid' | 'connection_unknown' | 'not_counted'
  code: string | null
  reason: string | null
  /** The control's fields that an incomplete statement lacks. */
  missing: string[]
  component?: 'StorageUnit' | 'Store' | null
}

/** BATTERY-RELIEF-2: how the batteries count, in the engine's words, and the figure the other way where it differs. */
export interface BatteryResult {
  uses: BatteryUse[]
  notes: string[]
  /** How many of the first `notes` explain the rule itself. */
  rule_notes?: number
  connection_unknown?: { cause: string; names: string[] }[]
  beside?: {
    id: 'battery_help' | 'without_control'; lole_hours: number; lole_h_per_year?: number
    by_period?: Record<string, { lole_hours: number }>
  }
}

/** §2.5 metrics dict. Both intervals arrive as 2-element lists over JSON. */
export interface McMetrics {
  site_assumed?: SiteAssumed[]
  batteries?: BatteryResult
  one_unit?: OneUnit | null
  lole_hours: number
  /** [lo, hi] — an INTERVAL, not a half-width. May be asymmetric. The range that decided the goal (E4-32),
   *  without an upper end for a plan that misses it; the usual 95 % one without a goal. */
  lole_ci: [number, number | null] | null
  eue_mwh: number
  eue_ci: [number, number] | null
  /** Phase 12c: each period carries its own interval (a per-period ELCC row
   *  reports it beside the period's LOLE, never the horizon's). */
  by_period?: Record<string, {
    lole_hours: number; eue_mwh: number
    lole_ci?: [number, number]; eue_ci?: [number, number]
  }>
  n_samples: number
  converged?: boolean
  /** Without a goal (E4-32): whether the figure is as precise as asked, and whether a stop ended the drawing. */
  precise?: boolean
  stopped?: boolean
  /** "hours_per_year" only when the modelled horizon really is a year. */
  time_basis: string
  horizon_years?: number | null
  /**
   * Smallest NONZERO LOLE this many draws can resolve, in the SAME units as
   * `lole_hours`. `null` when the horizon carries no positive weight — a
   * horizon of unknown length cannot state a floor, and saying so beats
   * printing an infinity.
   */
  resolution_floor_h: number | null
  warning?: string
  /** E4-03: the time steps' length; absent when every step is one hour. */
  clock?: StepClock | null
  /** What outages the draws hardly hold add to the upper ends above; absent without any. The kind
   *  `separated parts` is no outage: loads that no open connection joins (E4-38). */
  rare_outages?: { name: string; kind?: string }[]
  /** E4-40: the same study where generators fail to start as often as the worst ones measured. */
  worst_starts?: WorstStarts | null
  starts_made?: StartsMade | null
}

export interface WorstStarts { lole_h_per_year: number; usual_h_per_year?: number; text: string }
/** How often each generator starts in a simulated year, for comparison with the log of the site. */
export interface StartsMade { per_year: Record<string, number>; text: string }

/** One ELCC row — nine keys, always all present (spec §3, [v1.2]). */
export interface ElccRow {
  kind: string
  name: string
  nameplate_mw: number
  /** null on every non-"ok" status; `reason` carries the refusal instead. */
  elcc_mw: number | null
  elcc_share: number | null
  status: 'ok' | 'unidentifiable' | 'not_bracketed' | 'aborted'
  /** null iff status === "ok". */
  reason: string | null
  baseline_lole_h: number
  baseline_lole_ci: [number, number]
}

/** Phase 12d: the engines' activity disclosure, on `/results/copt` and the
 *  MC result alike. `note` is null when nothing is masked anywhere. */
export interface ActivitySummary {
  by_period: Record<string, { inactive: string[]; partial: string[] }>
  note: string | null
}

/** E4-11: one period of a staged plan against the goal, per year. */
export interface EhStage {
  period: string
  years: number
  lole_h_per_year: number
  /** No upper end where the goal is missed (E4-32). */
  lole_ci_h_per_year: [number, number | null]
  /** The certification's words or `lole_verdict`'s; null without a goal. */
  verdict: string | null
  resolution_floor_h_per_year?: number | null
}

/** The MC run judged against the project's goal (`lole_verdict`, the one
 *  LOLE-vs-goal rule); `null` when no goal applies. */
export interface McGoalVerdict {
  /** E4-11: every period of a staged plan against the goal; absent with one period. */
  stages?: EhStage[]
  /** The period the verdict comes from. */
  worst_stage?: EhStage
  /** The goal in h/yr. */
  target_lole_h: number
  /** `default`: nobody set it; it is the site type's assumed goal. */
  target_source: 'stored' | 'template' | 'default' | 'override'
  verdict: 'pass' | 'miss' | 'not_confident'
  confident: boolean
  settle_draws: number | null
  settle_reason: string | null
  /** On a miss whose stores reach different loads: the order they were used in. */
  store_order?: string
  /** E4-32: why the goal stayed undecided and what to do, in words; absent when decided. */
  undecided?: string
  /** Only one of the results with and without the batteries' help meets the goal, or the run stopped before the
   *  second one: `settle_reason` says which, and no draw count settles it. */
  undecided_by_battery?: boolean
  /** E4-32: the range that decided the goal, over the horizon. */
  range_h?: [number, number | null]
  /** A stop ended the drawing before everything was decided. */
  stopped?: boolean
  /** The goal depends on how full the storage starts, or the run stopped before the second one: see `settle_reason`. */
  undecided_by_start?: boolean
}

/** One vre asset's installed capacity beside its ELCC row (walkthrough 07). */
export interface ElccInstalled { mw: number | null; basis: 'p_nom' | 'p_nom_opt' | 'not_built' }

/** E4-14: a grid link whose site side nothing in the network decides, and the bus to mark on each side. */
export interface SiteAssumed {
  link: string
  site_bus: string
  grid_bus: string
  site_mark: string
  grid_mark: string
  /** The critical buses of each side: none on either, or some on both. */
  site_critical: string[]
  grid_critical: string[]
  hub_study_differs: boolean
  /** Why this side was taken: a part of ``text``. */
  reason?: string
  /** The sentence every surface shows. */
  text: string
}

export interface McResult {
  /** The saved maintenance windows and how the run took them; absent without windows. */
  maintenance?: { summary: string }
  engine: string
  fidelity: string
  metrics: McMetrics
  /** Walkthrough asset-investment 01. Absent on older payloads. */
  goal?: McGoalVerdict | null
  assumed_ranges?: EhAssumedRanges | null
  no_failure_data?: NoFailureData | null
  /** What the hours leave out whatever the verdict: ready sentences. */
  not_counted?: string[]
  /** Walkthrough 08: the first batch, the cap and the stopping CoV. */
  draws?: { first_batch: number; max: number; cov_target: number }
  elcc: ElccRow[]
  /** Walkthrough 07: installed MW of each priced vre asset, as the MC
   *  samples it (`copt.solved_capacity`); `basis` names the figure:
   *  `not_built` is a sizable unit no solve built (0 MW). `mw` is null when
   *  the unit has no finite size. A vre row's `nameplate_mw` is its peak. */
  elcc_installed?: Record<string, ElccInstalled | null>
  /** MC_WARNING_V1, shipped with every payload — render it, never inline it. */
  warning: string
  /** Phase 12c-pre: units whose outages were sampled ON their availability
   *  series rather than at nameplate. Absent on pre-phase payloads. */
  profile_units?: string[]
  /** Phase 12h: static-CF folds and units whose outage rate was zeroed by
   *  `p_max_pu_includes_outages`. Absent on pre-phase payloads. */
  folded_units?: { name: string; folded_constant: number; source: string }[]
  deterministic_units?: string[]
  /** IEEE 39-bus review, F8: q = 0 because the rate was TYPED 0, not
   *  because `p_max_pu_includes_outages` is set — the other half of the
   *  same disclosure, disjoint from `deterministic_units`. */
  rate_zero_units?: string[]
  /** Phase 12d: which units / stores the engines masked in which period by
   *  build year, lifetime or the active flag (`inactive`), or scored below nameplate because
   *  a later vintage is not yet built (`partial`), with the one sentence that
   *  says so. Absent on pre-phase payloads. */
  activity?: ActivitySummary
  /** E4-32: the draws of the simulation behind `elcc` and `elcc_portfolio`, one of its own; absent without them. */
  elcc_draws?: number
  /** Phase 12c: the profile-bearing fleet priced as ONE portfolio, per
   *  period, beside the reserve margin's own credit for the same group. A
   *  SIBLING of `elcc`, never a row in it; `null` when not requested. */
  elcc_portfolio?: ElccPortfolioBlock | null
  /** P7: per-unit outage-rate provenance (library vs asset override). */
  units_provenance?: {
    name: string
    rate_source: string
    library_citation?: string | null
    mttr_source?: string | null
  }[]
  /** P7: storage rate provenance (missing entries omitted by the engine). */
  storage_provenance?: {
    name: string
    rate_source: string
    library_citation?: string | null
  }[]
  /** P7 honesty: rate library + provenance only — not full RAM/CMMS. */
  ram_note?: string | null
}

export type ElccPortfolioStatus =
  | 'ok' | 'no_population' | 'activity_mismatch' | 'capacity_basis_mismatch'
  | 'stale_report' | 'margin_unavailable'
export type ElccPortfolioPeriodStatus =
  | 'ok' | 'unidentifiable' | 'not_bracketed' | 'no_contribution' | 'aborted'

export interface ElccPortfolioPeriod {
  period: string
  nameplate_mw: number
  elcc_mw: number | null
  elcc_share: number | null
  status: ElccPortfolioPeriodStatus
  reason: string | null
  baseline_lole_h: number
  baseline_lole_ci: [number, number]
  /** The margin's own credit for the group in this period: Σ derate × built
   *  capacity over its payload rows; null when no margin was set. */
  credit_gross_mw: number | null
  /** The same on the net-load window; null unless that window is `ok`. */
  credit_net_mw: number | null
}

export interface ElccPortfolioBlock {
  status: ElccPortfolioStatus
  /** null iff status === "ok"; a refusal names what it saw. */
  reason: string | null
  population: {
    members: Array<{
      kind: string; name: string; capacity_mw: number
      /** Phase 12d: what the engines gave the member in each period — the
       *  quantity the block's comparison actually uses. */
      capacity_by_period?: Array<{ period: string; capacity_mw: number }>
    }>
    unbuilt: string[]
    n_vre: number
    n_generator: number
  }
  margin_available: boolean
  periods: ElccPortfolioPeriod[]
  /** Phase 12e: the run was stopped before every period was priced, so
   *  `periods` is short. A BOOLEAN beside the status, not a status of its
   *  own — `status` already carries refusals like `margin_unavailable` that
   *  coexist with real period rows. */
  truncated?: boolean
  load_basis: string
}

export interface McStatus {
  /** LC-39: true after a network edit since the study; null while running or without a captured revision. */
  edited_since_study?: boolean | null
  /** dc-expert 02: set when the run cannot stand beside the COPT shown: it measured another solve, or
   *  is from before runs named theirs. `solve_note` is the backend's sentence, printed as it comes. */
  solve_match?: 'other' | 'unknown'
  solve_note?: string
  /** With `solve_match: 'other'`: the sentence for a panel with no COPT result to compare with. */
  stale_note?: string
  /** What the last study sized and this run's fleet leaves out, in the backend's sentence. */
  left_out?: import('../pages/results/LeftOutLine').LeftOut
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  /** What that edit was, where the study can tell. */
  sites_marked?: string[]
  /** `aborted` since Phase 12e: stopped by `/results/mc/abort`, carrying the
   *  headline metrics and whichever ELCC rows completed first. */
  status: 'running' | 'done' | 'failed' | 'aborted'
  result: McResult | null
  /** Why a finished study states no hours; `result` is then null. */
  not_decided?: string | null
  error: string | null
  /** E4-32: where the drawing stands while it runs. */
  drawing?: LoopDrawingState | null
  started_at?: number
  finished_at?: number
}

export interface McRequestBody {
  /** Phase 12c: price the profile-bearing fleet as one portfolio, per period. */
  elcc_portfolio?: boolean
  draws?: number
  seed?: number
  cov_target?: number
  elcc_assets?: Array<{ kind: string; name: string }>
}

/**
 * One row of GET /results/mc/elcc_candidates — an asset the study may be asked
 * to price. `kind` is the ELCC kind, NOT a component class: an electrical
 * generator is `"generator"` when it carries occurrence data and `"vre"` when
 * it does not (must-take, netted into the residual), and the removal semantics
 * differ. `nameplate_mw` is the bracket top the bisection actually prices —
 * capacity for a unit, p_nom for a store, and the PEAK must-take contribution
 * (profile × capacity) for a vre asset, which is why it can be well below the
 * installed capacity.
 */
export interface ElccCandidate {
  kind: string
  name: string
  nameplate_mw: number
}

export interface ElccCandidatesPayload {
  /** Sorted by nameplate descending, ties by name. Possibly empty. */
  assets: ElccCandidate[]
  /** services/adequacy/elcc.py MAX_ELCC_ASSETS — never hardcode it here. */
  max_assets: number
}

// ── GET/POST /results/coupling_loop — the adequacy-coupled planning loop ────
//
// Phase 7. Solve the LP under an energy cap, run the sequential MC on the PLAN
// it produced, retune the cap, re-solve — until the plan meets the user's
// target on the MC's own LOLE rather than on the LP proxy's shed energy.
//
// Keys are copied VERBATIM from routers/results.py `post_coupling_loop`'s
// record and services/adequacy/coupling.py's `_row` / `_mc_block`. Renaming
// one here would fork the contract silently, and this payload is the only
// place several of these quantities exist at all.
//
// NOTE the deliberate absence of a top-level `engine` / `fidelity` pair
// ([N4]): the study's product is a CAP and a VERDICT, not a metric, so the
// sibling convention would misdescribe it. The engine labels live on each
// iterate's own `mc` block, which is where a metric actually is.

/** One iterate's MC evaluation — a PROJECTION of mc_adequacy's dict. */
export interface CouplingMcBlock {
  engine: string
  fidelity: string
  lole_hours: number
  /** [lo, hi] — an INTERVAL, not a half-width. May be asymmetric. The range that decided the plan
   *  (E4-27; no upper end for a plan that misses), or a 95 % one in a loop without `draws_limit`. */
  lole_ci: [number, number | null] | null
  eue_mwh: number
  eue_ci: [number, number] | null
  n_samples: number
  /** Rides on every evaluated iterate: on a multi-period network it is the
   *  only way to see WHICH period drives a miss ([N4]/[N5]). */
  by_period: Record<string, { lole_hours: number; eue_mwh: number }>
}

/** One row of `iterations` — services/adequacy/coupling.py `_row`. */
export interface CouplingIteration {
  eps_permyriad: number
  solve_status: string
  condition: string | null
  /** null on every non-solved iterate — an infeasible solve has no cost. */
  cost_eur: number | null
  /** Why a solved iterate has no cost, in words. */
  cost_reason?: string | null
  ens_mwh: number | null
  cap_mwh: number | null
  binding: string | null
  /** true when the plan hash repeated and the metrics were REUSED, not sampled. */
  plateau: boolean
  /** null when the iterate was never evaluated (failed / infeasible solve). */
  mc: CouplingMcBlock | null
}

export type CouplingLoopStatus =
  | 'running' | 'met' | 'not_confident' | 'unreachable' | 'budget_exhausted' | 'aborted' | 'failed'

/** E4-27: where the plan being priced stands; `rare_runs` while outages too rare to draw are simulated on their own. */
export type LoopDrawingState = LoopDraws | { rare_runs: true }

export interface LoopDraws {
  draws: number
  /** The count at which it will probably be decided; null when no count would, as far as can be seen. */
  expected_draws: number | null
  limit_draws: number
  seconds_left: number | null
  seconds_left_at_most: number
}

export interface CouplingLoopPayload {
  study: 'coupling_loop'
  /** E4-03: the time steps' length; absent when every step is one hour. */
  clock?: StepClock | null
  status: CouplingLoopStatus
  /** LC-41b: true after an edit since the study started; null while running. */
  edited_since_study?: boolean | null
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  /** What that edit was, where the study can tell. */
  sites_marked?: string[]
  site_assumed?: SiteAssumed[]
  batteries?: BatteryResult
  /** HORIZON-basis hours — the panel converts the user's h/yr entry. */
  target_lole_h: number
  /** "hours_per_year" | "hours_per_horizon" — feeds `basisSuffix`. */
  basis: string
  horizon_years?: number | null
  /** The first look at a plan; it is drawn further until it is decided. */
  draws: number
  /** The most draws for one plan; absent on loops from before E4-27. */
  draws_limit?: number
  /** Set while outages are drawn, else null. */
  drawing?: LoopDrawingState | null
  seed: number
  eps0: number
  max_solves: number
  restore: 'base' | 'final'
  base_restored: boolean
  /** template-e2e 59: the loop solves a private copy, so this is
   *  `not_needed (private copy)` unless `restore: 'final'` applied a met plan:
   *  then `withheld (…)` when the apply was refused, the final re-solve's
   *  termination CONDITION (never the solver STATUS, which reads `ok` on a
   *  time limit), or `raised: …` when it raised. `base_restored` is false
   *  only when that final re-solve did not put the plan in place. */
  base_restore_status?: string | null
  /** The range's upper end cleared the target. Reported, never iterated for. */
  confident: boolean
  eps_star: number | null
  /** Smallest NONZERO LOLE these draws can resolve; null when unknowable. */
  resolution_floor_h: number | null
  solves_used: number
  /** REBOUND by the worker between iterates, so a mid-run GET sees a prefix
   *  of the next one — the list GROWS while the study runs. */
  iterations: CouplingIteration[]
  final: CouplingIteration | null
  /** Adequacy loops 04: the cheapest not-confident iterate when `status` is `not_confident`; never the met plan. */
  nearest?: CouplingIteration | null
  /** Why no plan can be judged at all: the study then has no nearest one. */
  not_decided?: string | null
  /** A ready sentence ([N6]/v1.3 §4) — RENDER IT, never re-word it here. */
  verdict: string | null
  /** The supply counted as never failing: a met target then holds only if it never fails. */
  no_failure_data?: NoFailureData | null
  one_unit?: OneUnit | null
  warning: string
  error: string | null
  started_at?: number
  finished_at?: number | null
}

/** Default solve budget of the coupling and reserve-margin loops when the
 *  request omits `max_solves`. Mirrors backend `services/adequacy/coupling.py`
 *  MAX_LOOP_SOLVES (also the upper bound the runners accept). */
export const MAX_LOOP_SOLVES = 8

export interface CouplingLoopRequestBody {
  /** Horizon-basis when sent. W3b-R: the panel omits it, and the backend
   *  takes the stored goal's h/yr target on the horizon basis. */
  target_lole_h?: number
  draws?: number
  seed?: number
  eps0?: number
  max_solves?: number
  restore?: 'base' | 'final'
}

// ── GET/POST /results/margin_loop — the SAME loop on the OTHER lever ────────
//
// Phase 9 (margin-loop spec §2.6). The controller is `coupling.py`, unchanged
// and unmodifiable; only the lever differs. The route substitutes
// `x = 1/(1+m)` so the controller's "smaller is stricter" ordering holds for a
// reserve MARGIN, and translates every row back to a margin before storing it
// — so the controller's internal `x` never reaches this file at all.
//
// ★ THE PAYLOADS ARE NOT THE SAME SHAPE and no alias joins them. The cap loop
// carries `eps_permyriad` / `eps0` / `eps_star`; this one carries
// `lever_value` / `margin0` / `lever_star` plus `probe_solves`, `margin_tight`
// and `margin_ceiling` (amendment v1.1(5)). A "nullable alias" that let one
// row type stand for both would put a `null` where the panel's `compact()` is
// typed `number` — and `isFinite(null)` is TRUE in JS, so the guard passes it
// through to `.toPrecision(2)`, which throws inside `rows.map` and unmounts
// the panel. Both value types below are NON-NULLABLE for that reason.
//
// Keys are copied VERBATIM from routers/results.py `post_margin_loop`'s
// record and its `_translate`.

/** One row of `iterations` — routers/results.py `post_margin_loop._translate`.
 *
 *  The controller's `_row` with `eps_permyriad` REPLACED by `lever_value`.
 *  There is no `eps_permyriad` key on the wire and there must be none here. */
export interface MarginIteration {
  /** The planning reserve margin as a FRACTION (0.15 = 15%), never `x` and
   *  never a per-myriad cap. Always a number: the route translates every row
   *  it stores, so a row without one is a row that does not exist. */
  lever_value: number
  solve_status: string
  condition: string | null
  /** null on every non-solved iterate — an infeasible solve has no cost. */
  cost_eur: number | null
  /** Why a solved iterate has no cost, in words. */
  cost_reason?: string | null
  ens_mwh: number | null
  /** ALWAYS null for this lever (spec §2.2): the margin has no energy cap,
   *  and the route returns `cap_mwh=None` deliberately so the controller's
   *  ENERGY_FLOOR test stays a genuine no-op instead of ending every run
   *  `unreachable` after one solve. */
  cap_mwh: number | null
  binding: string | null
  /** true when the plan hash repeated and the metrics were REUSED. */
  plateau: boolean
  /** null when the iterate was never evaluated (failed / refused solve). */
  mc: CouplingMcBlock | null
}

export type MarginLoopStatus = CouplingLoopStatus

export interface MarginLoopPayload {
  study: 'margin_loop'
  /** E4-03: the time steps' length; absent when every step is one hour. */
  clock?: StepClock | null
  /** LC-39: true after a network edit since the study; null while running or without a captured revision. */
  edited_since_study?: boolean | null
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  /** What that edit was, where the study can tell. */
  sites_marked?: string[]
  site_assumed?: SiteAssumed[]
  batteries?: BatteryResult
  /** ★ THE DISCRIMINATOR (spec §3). The solver-config FIELD this study
   *  writes — `restoreSentence` takes its field name from here, so a margin
   *  run can never tell the user to set the energy cap's field. */
  lever: string
  /** Human copy for the column header, e.g. "planning reserve margin". */
  lever_label: string
  /** The badge/column suffix — "%" here, "‱" on the cap loop. */
  lever_unit: string
  status: MarginLoopStatus
  /** HORIZON-basis hours — the panel converts the user's h/yr entry. */
  target_lole_h: number
  basis: string
  horizon_years?: number | null
  /** The first look at a plan; it is drawn further until it is decided. */
  draws: number
  /** The most draws for one plan; absent on loops from before E4-27. */
  draws_limit?: number
  /** Set while outages are drawn, else null. */
  drawing?: LoopDrawingState | null
  seed: number
  /** The margin the search STARTED from — measured by the probing solve
   *  (spec §2.3), never a user parameter. Null until the probe lands. */
  margin0: number | null
  /** The smallest margin at which the incumbent plan is already tight. */
  margin_tight: number | null
  /** The largest margin the fleet can reach; null = unbounded. */
  margin_ceiling: number | null
  // The bound the SEARCH stops at, always a number: `min(fleet ceiling,
  // the schema's own cap)`. Distinct from `margin_ceiling`, which is the
  // FLEET's reach and is null when every extendable is unbounded — the
  // panel used to show only that one and read "ceiling unbounded" beside
  // a verdict saying the search is bounded above by 500%.
  search_ceiling?: number | null
  max_solves: number
  restore: 'base' | 'final'
  base_restored: boolean
  /** template-e2e 59: the loop solves a private copy, so this is
   *  `not_needed (private copy)` unless `restore: 'final'` applied a met plan:
   *  then `withheld (…)` when the apply was refused, the final re-solve's
   *  termination CONDITION (never the solver STATUS, which reads `ok` on a
   *  time limit), or `raised: …` when it raised. `base_restored` is false
   *  only when that final re-solve did not put the plan in place. */
  base_restore_status?: string | null
  confident: boolean
  /** The CERTIFIED MARGIN (a fraction), not `x` and not a cap. */
  lever_star: number | null
  resolution_floor_h: number | null
  solves_used: number
  /** The probing solve is OUTSIDE the controller's budget (amendment
   *  v1.1(5)): folding it into `solves_used` would break the budget's
   *  meaning, hiding it would misreport the wall-clock. */
  probe_solves: number
  /** REBOUND by the worker between iterates — the list GROWS mid-run. */
  iterations: MarginIteration[]
  final: MarginIteration | null
  /** Adequacy loops 04: the cheapest not-confident iterate when `status` is `not_confident`; never the met plan. */
  nearest?: MarginIteration | null
  /** Why no plan can be judged at all: the study then has no nearest one. */
  not_decided?: string | null
  /** A ready sentence — RENDER IT, never re-word it here. */
  verdict: string | null
  /** The supply counted as never failing: a met target then holds only if it never fails. */
  no_failure_data?: NoFailureData | null
  one_unit?: OneUnit | null
  warning: string
  error: string | null
  started_at?: number
  finished_at?: number | null
}

export interface MarginLoopRequestBody {
  /** Horizon-basis when sent. W3b-R: the panel omits it, and the backend
   *  takes the stored goal's h/yr target on the horizon basis. */
  target_lole_h?: number
  draws?: number
  seed?: number
  max_solves?: number
  restore?: 'base' | 'final'
  // NO `m0`. The starting margin is a MEASUREMENT, not a parameter
  // (`MarginLoopRequest` in routers/results.py refuses to take one): too
  // small and the search walks a region where the plan does not change, too
  // large and it overshoots the bracket entirely.
}

/** Energy Hub archetype packs the study can run (backend EnergyHubArchetype). */
export type EhArchetype = 'strong_grid' | 'weak_flexible' | 'off_grid'

export interface EhStudyRequestBody {
  /** W3b-R: omitted, the project's stored site type. */
  archetype?: EhArchetype
  stages?: string[]
  budget_solves?: number
  /** P13: validated server-side (422 names the field). Omit blank knobs. */
  pack_overrides?: {
    ens_cap_permyriad?: number
    target_lole_h?: number
    certification_metric?: 'mc_lole' | 'none'
    import_p_nom_mw?: number
    import_energy_mwh_per_year?: number
    mc_certify_required?: boolean
    frontier_default?: boolean
    dtc_stress_default?: boolean
    dtc_planning_default?: boolean
    levers?: {
      redundancy?: boolean; import_cap?: boolean; storage_duration?: boolean
      import_energy?: boolean
    }
  }
  dtc_config?: {
    critical_bus_ids?: string[]
    critical_load_ids?: string[]
    islanding_contingencies: string[]
    attribution?: 'bus_aggregate_not_per_load' | 'per_load'
  }
  dsr_buses?: string[]
  /** P18: attribution for the DtC config the study derives from tags. */
  dtc_attribution?: EhDtcAttribution
  mc?: { draws?: number; seed?: number; cov_target?: number }
}

export type EhSectionStatus = 'ok' | 'not_established' | 'skipped'

/** P9 dynamics gate product fields (warn-only thin slice; fail reserved). */
export type EhScrVerdict = 'pass' | 'warn' | 'fail'

export interface EhGatesBlock {
  scr?: EhScrVerdict | null
  emt_recommended?: boolean | null
}

export interface EhSectionState {
  status: EhSectionStatus
  payload?: Record<string, unknown> | null
  note?: string | null
}

/** One asset the study sized: `sections.sizing.payload.assets` (walkthrough
 *  asset-investment 03). A Store is sized in MWh (`*_mwh`); the others in MW.
 *  An infinite bound reads null. */
export interface EhSizedAsset {
  component: 'Generator' | 'StorageUnit' | 'Link' | 'Store'
  name: string
  carrier: string
  built_mw?: number | null
  min_mw?: number | null
  max_mw?: number | null
  built_mwh?: number | null
  min_mwh?: number | null
  max_mwh?: number | null
  max_hours?: number | null
  /** A Link's MW is on its bus0 side. */
  basis?: 'bus0'
  /** The size's unit from its bus (MW or t/h; a Store's MWh or t); absent
   *  on a report stored before it was written, null where not known. */
  unit?: string | null
  /** A staged build's period (its build_year); only on a staged plan. */
  stage?: number | null
}

/** TEA wrap (spec decision 9). LCOH is null + a flag when it cannot be
 *  established (ADR-0001) — `lcoh_status` says `skipped` (no electrolyser
 *  Links) or `not_established` (Links that produced no H₂). */
export interface EhTeaBlock {
  lcoe_eur_per_mwh?: number | null
  lcoh_eur_per_kg?: number | null
  notes?: string | null
  lcoh_status?: EhSectionStatus | null
  lcoh_note?: string | null
  /** Levelised cost of ammonia, per t NH3 (template-e2e 28a); null + `lcoa_status`
   *  (`skipped`: no ammonia synthesis) when not established, never 0. */
  lcoa_eur_per_t?: number | null
  lcoa_status?: EhSectionStatus | null
  lcoa_note?: string | null
  /** Electrolysers built but never run: their fixed cost is in the cost of hydrogen. */
  idle_electrolysers?: string[] | null
  /** A cost above is withheld: an older rule worked it out, and its note says which. */
  unit_costs_out_of_date?: boolean
  /** Why there is no cost per MWh. */
  lcoe_note?: string | null
  /** A study from before E1-28: its cost per MWh is withheld. */
  lcoe_out_of_date?: boolean
  /** Currency of the cost figures, as the engine reports it (absent in older reports). */
  currency?: string | null
}

/** MC LOLE certification verdict (spec decision 2, §4 P11 Q1): `pass` iff
 *  the 95% CI upper bound is within the target, `fail` iff its lower bound
 *  exceeds it, else `inconclusive`; null = no target. Reports stored by a
 *  build that used `certified` / `failed` / `no_target` / `not_established`
 *  are still read (the panel normalises them). */
export type EhCertificationVerdict =
  | 'pass' | 'fail' | 'inconclusive'
  | 'certified' | 'failed' | 'no_target' | 'not_established'

/**
 * How the import enters the hub's MC / COPT fleet (plan 2026-09-27):
 * a sampled two-state Link unit, a firm block at the planning cap, an
 * islanded Link (0 MW), a mix of those, or the zonal two-area path that also
 * samples the grid behind the Link.
 */
export type EhImportModel =
  | 'sampled_unit' | 'firm_block' | 'islanded' | 'mixed' | 'zonal'
  /** Not counted in the MC: no outage data of its own (decision 6). */
  | 'excluded'

export type EhImportFirmness =
  | 'planning_limit_only' | 'outage_sampled' | 'partially_outage_sampled'
  | 'grid_sampled' | 'outage_and_grid_sampled' | 'common_mode_sampled'
  | 'outage_and_common_mode_sampled' | 'not_counted'
  /** A grid without outage data: it never fails, but gives no more than its size. */
  | 'grid_limited' | 'outage_and_grid_limited'

/** One import Link in `fleet_scope.import_link_models`. */
export interface EhImportLinkModel {
  name: string
  model: 'sampled_unit' | 'firm_block' | 'islanded' | 'excluded'
  cap_mw_max: number
  q?: number | null
  mttr_hours?: number | null
  basis?: string | null
  source?: string
  reason?: string | null
}

/** One grid-side area in `fleet_scope.grid_areas` (null = not resolvable). */
export interface EhGridArea {
  area: number
  links: string[]
  buses?: string[]
  sampled: boolean
  /** Without outage data, held to what its generators have left. */
  limited?: boolean
  reason?: string | null
  units: string[]
  n_units: number
  capacity_mw: number | null
  demand_peak_mw: number | null
  storage: string[]
  storage_dispatched: boolean
  copt_surplus_fraction_min?: number | null
  /** Why the expected surplus could not be computed (screening fell back to v1). */
  copt_note?: string | null
  note?: string | null
}

/** One entry in `fleet_scope.import_common_mode`. */
export interface EhCommonModeEvent {
  link: string
  rate: number
  mttr_hours: number | null
  basis: string
  area: number | null
  applied: boolean
  reason: string | null
}

/** Which fleet the MC / COPT saw (`fleet_scope` on certification / fmea_top). */
/** One Link that is the only path to a must-stay-on bus inside the hub
 *  (`critical_feeders.critical_feeder_rows`, walkthrough 2026-11-17 issue 02). */
export interface EhCriticalFeeder {
  name: string
  /** composed: added to the LOLE; unsampled: own units, chained or beside a
   *  feeder without data, an upper bound when `upper_bound`; no_outage_data:
   *  its rate is not known and is taken as 1 (GK R2), so its pocket is
   *  bounded (`upper_bound`) unless chained; sampled: its outages are drawn in
   *  the certification's MC, the bus on its own units and storage while cut
   *  off (DC COH 28); no_capacity: 0 MW, it feeds nothing (E4-06). */
  model: 'composed' | 'unsampled' | 'no_outage_data' | 'sampled' | 'no_capacity'
  buses: string[]
  pocket_buses?: string[]
  feeders?: string[]
  /** The pocket's feeders without usable outage data. */
  no_data_feeders?: string[]
  own_units?: boolean
  /** null for a feeder without usable outage data. */
  q?: number | null
  mttr_hours?: number | null
  pocket_unavailability?: number
  reason?: string | null
  chained?: boolean
  /** Its far side is never supplied: always out (DC COH 28 keeps the pocket unsampled). */
  dead?: boolean
  upper_bound?: boolean
  /** h/yr the pocket is cut off (an upper bound when `upper_bound`). */
  lole_h?: number | null
  eue_mwh?: number | null
}

/** What a verdict says of assumed failure data (`services/adequacy/range_text.py`): the sentences are the server's. */
export interface EhAssumedRanges {
  /** The verdict and what it rests on; null without a goal and when more runs settle it. */
  text: string | null
  figure: string
  notes: string[]
  /** The shortfall of each case; no bad one where none is published or entered. The study's review gives them. */
  good_h_per_year?: number | null
  bad_h_per_year?: number | null
  /** The hours at the average of how often a plant's units fail together: shown, while the two cases decide. */
  average_h_per_year?: number | null
  /** With an average: the two cases differ in assumed failure data too. */
  failure_data?: boolean
  /** The periods the two cases are for, only where both miss the goal in different ones (the review gives them). */
  period?: string
  good_period?: string
  /** Which case the hours in the list of periods are for. */
  stages_note?: string
}
/** Plants whose unit size is only assumed, mostly as one unit; `text` stands right after the verdict. */
export interface OneUnit { rows: { name: string; mw: number; units: number; sizes: string }[]; text: string }
/** Supply without failure data, counted as never failing. */
export interface NoFailureData {
  names: string[]; text: string
  /** It alone holds back a reached goal: `text` is then the verdict. */
  holds?: boolean
}

/** Outages too rare for the runs that alone hold back a pass: `text` says what they may add and what settles it. */
export interface EhRareOutagesHeld { text: string; names: string[]; draws_needed: number | null }

/** Why a pass was withheld by pockets the certification cannot simulate
 *  (GK A F6'); null when it was not. */
export interface EhFeederBound {
  pockets: { buses: string[]; feeders: string[]; bound_h_per_year: number
    /** Feeders whose outage rate is not known, taken as always out (GK R2). */
    no_data?: string[]; own_units?: boolean }[]
  chained: string[]
  /** Why the feeders in `chained` have no bound, when it is not a chain (E4-06). */
  unbounded?: string[]
  target_h_per_year?: number
}

export interface EhFleetScope {
  mode: 'hub_side' | 'whole_network'
  critical_feeders?: EhCriticalFeeder[]
  import_links?: string[]
  excluded_buses?: string[]
  excluded_units?: string[]
  import_model?: EhImportModel | null
  import_firmness?: EhImportFirmness | null
  import_firm_mw_max?: number | null
  import_cap_mw_max?: number | null
  import_link_models?: EhImportLinkModel[]
  /** One entry per grid area behind the hub (zonal only; plan 2026-09-28). */
  grid_areas?: EhGridArea[]
  /** How the COPT screening (fmea_top class A) holds the import. */
  copt_import_model?: 'expected_surplus_profile' | 'two_state' | 'firm_block' | null
  copt_import_note?: string | null
  /** Common-mode events from opt-in Link data (applied or with a reason). */
  import_common_mode?: EhCommonModeEvent[]
  /** True when an applied event with a positive rate is sampled. */
  import_common_mode_sampled?: boolean
  /** How the screening holds common-mode events ('event_mixture' = exact). */
  copt_common_mode?: 'event_mixture' | null
  /** Unit name in the MC / COPT fleet → import Link name. */
  import_units?: Record<string, string>
  note?: string
}

/** `sections.certification.payload` from the mc_certify stage. */
export interface EhCertificationPayload {
  /** On a fail whose stores reach different loads: the order they were used in. */
  store_order?: string
  batteries?: BatteryResult | null
  /** E4-03: the time steps' length; absent when every step is one hour. */
  clock?: StepClock | null
  /** Must-stay-on feeders inside the hub, one sentence (walkthrough 2026-11-17 issue 02). */
  critical_feeder_note?: string | null
  worst_starts?: WorstStarts | null
  starts_made?: StartsMade | null
  /** A repair longer than the hours modelled at a time is cut off. */
  repair_note?: string
  critical_feeders?: EhCriticalFeeder[]
  critical_pocket_lole_h_per_year?: number | null
  /** The bounded pockets' upper bound, h/yr (GK R1); null with none. */
  critical_pocket_bound_h_per_year?: number | null
  critical_pocket_eue_overlap_bound_mwh?: number | null
  feeder_bound?: EhFeederBound | null
  rare_outages_held?: EhRareOutagesHeld | null
  /** Why the goal is open where it depends on how full the storage starts. */
  undecided_by_start?: string
  metric?: string
  target_lole_h?: number | null
  /** LOLE per YEAR (the report headline). */
  mc_lole_h?: number | null
  lole_h_per_year?: number | null
  /** E4-11: every period, and the one the verdict comes from; null with one period. The two above are averages. */
  stages?: EhStage[] | null
  worst_stage?: EhStage | null
  lole_h_per_horizon?: number | null
  horizon_years?: number | null
  target_lole_h_per_horizon?: number | null
  /** Over the whole horizon; no upper end for a missed goal (E4-32). */
  lole_ci?: (number | null)[] | null
  /** E4-32: why the study stayed undecided and what to do, in words. */
  undecided?: string | null
  stopped?: boolean
  eue_mwh?: number | null
  n_samples?: number | null
  draws_requested?: number | null
  converged?: boolean | null
  resolution_floor_h?: number | null
  /** Studies before E4-32 only. template-e2e 21: the target is under the floor; `min_draws` resolve it (null for a zero target). */
  below_floor?: boolean | null
  min_draws?: number | null
  time_basis?: string | null
  ens_met?: boolean | null
  verdict?: EhCertificationVerdict
  warning?: string | null
  import_model?: EhImportModel | null
  import_firmness?: EhImportFirmness | null
  fleet_scope?: EhFleetScope | null
}

/** `sections.frontier.payload` (the fields the panel reads). The knee needs
 *  at least 3 solved points (owner's Q3 rule, 2026-09-29); below that
 *  `knee_index` is null, `knee_status` is `not_established` and `knee_note`
 *  says why. */
export interface EhFrontierPayload {
  points?: EhFrontierPoint[]
  pack_target_permyriad?: number
  knee_index?: number | null
  knee_status?: EhSectionStatus | null
  knee_note?: string | null
  /** The plans do not decide where the knee is; `knee_note` says why in a full sentence. */
  knee_open?: boolean
  period_basis?: string | null
  warning?: string | null
}

/** One ε-constraint point in `sections.frontier.payload.points`. */
export interface EhFrontierPoint {
  target_permyriad: number
  status: string
  /** Why there is no cost, in words. */
  cost_reason?: string | null
  point?: {
    cap_mwh?: number
    achieved_ens_mwh?: number
    achieved_shed_hours?: number
    /** Null on a target that solved without an established cost. */
    total_system_cost_eur?: number | null
    engine?: string
    fidelity?: string
  } | null
  binding?: string | null
  period_basis?: string | null
  excludes_shed_cost?: boolean
}

/** One ranked mode in `sections.fmea_top.payload.top`. */
export interface EhFmeaTopMode {
  rank: number
  mode_id: string
  component_class: string
  name: string
  failure_class: string
  occurrence_per_year?: number | null
  severity_eur?: number | null
  criticality_eur_per_year?: number | null
  delta_eue_mwh?: number | null
  /** C#14: what the ΔEUE is (expected_per_year, expected_per_horizon, …). */
  delta_eue_basis?: string | null
  engine?: string
  note?: string
}

/** Durable product artifact from GET /results/eh_reference_design. */
export interface EhReferenceDesignReport {
  archetype: EhArchetype
  /** Export route only: true when a later solve cleared the stored report and this
   *  is the study record's copy (the review's `stale`). */
  stale?: boolean
  /** Export route only: the study record's `edited_since_study`. */
  edited_since_study?: boolean | null
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  /** Export route only: the study record's own. */
  corrected_since_study?: boolean
  /** The cause in words. */
  corrected_since_text?: string
  pack_hash: string
  assumptions_hash: string
  ens_cap_permyriad?: number | null
  achieved_ens_permyriad?: number | null
  achieved_shed_hours?: number | null
  /** MC LOLE, hours per YEAR, when the mc_certify stage ran. */
  mc_lole_h?: number | null
  /** Decision 2: true only on a `pass` verdict; null = not established. */
  certified?: boolean | null
  cost_at_target_eur?: number | null
  /** Why the cost at target is withheld: an older rule worked it out. */
  cost_note?: string | null
  /** The part of it sizing charged for the wear of battery cells: no payment. */
  battery_wear_eur?: number | null
  /** How the plan runs its process units; absent without one, and in a report from before it. */
  process_plan?: { state: 'real_starts' | 'passed' | 'flagged' | 'not_verified'; gap?: number | null; gap_eur?: number | null; text: string } | null
  period_basis?: string | null
  /** The year a multi-period study's cost runs to, recorded when it was solved (issue 28). */
  valued_to_year?: number | null
  excludes_shed_cost?: boolean
  completeness?: Record<string, EhSectionStatus>
  sections?: Record<string, EhSectionState>
  tea?: EhTeaBlock | null
  pipeline?: {
    aborted?: boolean
    solves_consumed?: number
    budget_solves?: number
    stages?: EhPipelineStage[]
  } | null
  /** Dynamics feasibility gate (SCR → EMT flag). Absent when section skipped. */
  gates?: EhGatesBlock | null
  /** Study-level disclosures belonging to no single section (e.g. DSR preflight). */
  notes?: string[]
}

/** One pipeline stage record (``failed`` = ran, produced no evidence). */
export interface EhPipelineStage {
  stage: string
  status: 'run' | 'skipped' | 'aborted' | 'failed' | 'pending'
  solves_charged?: number
  note?: string | null
}

/** One Class-C stress scenario (`services/adequacy/stress.py`). Fields the
 * editor does not know (inline series, provenance) round-trip untouched. */
export interface StressScenario {
  id: string
  name?: string
  kind: 'parametric' | 'profiles'
  frequency_per_year: number
  electrical_load_multiplier?: number | null
  renewable_availability_multiplier?: number | null
  profile_pack?: string | null
  [extra: string]: unknown
}

/** A shipped synthetic profile pack (GET .../stress_profile_packs). */
export interface StressProfilePack {
  id: string
  name?: string
  frequency_per_year?: number | null
  snapshots?: number | null
  loads?: string[]
  generators?: string[]
  provenance?: string | null
  error?: string
}

export type EhDtcAttribution = 'bus_aggregate_not_per_load' | 'per_load'

/** P19 template metadata (project_templates/<id>/eh_template.json). */
export interface EhTemplateMeta {
  id: string
  name: string
  description?: string
  recommended_archetype: EhArchetype
  pack_overrides?: Record<string, unknown>
  stages?: string[] | null
  dtc_attribution?: EhDtcAttribution | null
  /** The study size the template recommends (calculation steps); absent = the server default. */
  budget_solves?: number | null
  study_notes?: string[]
  provenance?: string
  // The generic site (`eh_site`, G1/G2): its type, the full parameters, the
  // ones the user set, the load and connection schedule and the ledger.
  site_type?: string
  site_type_label?: string
  params?: SiteParams
  entered?: string[]
  projected_load?: { year: number; peak_mw?: number; it_mw?: number; pue?: number; note?: string }[]
  energization?: { year: number; available_import_mw: number; connection_mw: number;
    source?: string; note?: string }[]
  /** Template assumptions. The grid-readiness rows (DC 02) are numbers with
   *  a unit, a label and the flow target of the field they belong to. */
  ledger?: {
    item: string; value: string | number; source: string; note?: string
    label?: string; unit?: string; section?: string; panel?: string | null
    component?: string | null; entity?: string | null; field?: string | null
  }[]
  /** The Results tab a project made from this template opens on (IPP
   *  ticket 05); a `ResultsTab` id. */
  initial_results_tab?: string | null
  /** A section within that tab (the Investment tab's 'case', …). */
  initial_results_section?: string | null
}

/** Read-only preflight from GET /results/eh_readiness (P14). */
export interface EhReadiness {
  archetype: EhArchetype
  import: { rule: string; links: string[]; applied: boolean }
  critical_buses: string[]
  dtc: { derivable: boolean; reason: string | null }
  scr: { status: string; note: string | null; min_scr: number | null }
  storage_units: number
  /** `unsized`: links not swept in this plan that may be once the study sizes it; absent for none. */
  class_b: { k: number; closed_import_links: string[]; error: string | null; unsized?: number }
  mc_boundary: { ok: boolean; error: string | null; hub_buses?: string[] }
  budget_solves: number
  estimated_solves: number
  /** Its plans run process units with real starts and stops, which takes long. */
  real_starts?: boolean
  /** Its reliability check can need many simulated years: assumed failure data, and generators that have to start. */
  many_years?: boolean
  stages: { stage: string; prediction: string; solves: number; basis: string;
            reason: string | null }[]
  warnings: string[]
  // P24 (additive; the Expert panel ignores them): the pack the study would
  // run after overrides, units with usable outage data, and the import rating.
  pack_defaults?: {
    target_lole_h: number | null
    ens_cap_permyriad: number | null
    certification_metric: string
  }
  outage_units?: {
    count: number
    by_class: { Generator: number; Link: number; StorageUnit: number }
    missing: { class: string; name: string }[]
  }
  /** The pack's own value for each blank Expert-panel field (template-e2e 65). */
  pack_values?: {
    import_p_nom_mw: number | null
    import_energy_mwh_per_year: number | null
    mc_seed: number
    dsr_buses: string[]
    levers: Record<'storage_duration' | 'import_cap' | 'import_energy' | 'redundancy', boolean>
  }
  import_p_nom_mw?: number | null
  /** The import available in every period when the connection is energized in steps. */
  import_firm_mw?: number | null
  /** Each battery's role (DC chain 04); null when the network uses no roles. `missing` has no role.
   *  `derived` (DC chain 73b): the split stores in `missing` the engine takes as load side from their
   *  smoothing_tier flag; absent when there are none. `contradicted` (DC chain 73d): the split stores in
   *  `missing` whose set role takes no smoothing while they are flagged smoothing_tier, which every engine
   *  refuses; absent when there are none. */
  bess_roles?: {
    units: Record<string, BessRole | null>; missing: string[]; flagged: string[]; derived?: string[]
    contradicted?: string[]
  } | null
}

/** A StorageUnit's `eh_bess_role` (`models.energy_hub.EH_BESS_ROLES`); '' is unset. */
export type BessRole = '' | 'load_side' | 'generation_side' | 'both'

export type EhReviewSeverity = 'high' | 'medium' | 'low' | 'info'

/** One finding of GET /results/eh_review (same body as review_eh_study). */
export interface EhReviewFinding {
  id: string
  severity: EhReviewSeverity
  title: string
  evidence: Record<string, unknown>
  recommendation: string
  actions: { tool: string; args: Record<string, unknown>; effect: string }[]
}

/** GET /results/eh_review (P24). 204 → null (no study, no stored report).
 * ``stale`` is true when a later solve cleared the stored report and the
 * study record's copy was reviewed — read the boolean, never ``source``. */
export type EhReview =
  | { status: 'running'; message: string }
  | {
      status: 'ok'
      source: string
      stale: boolean
      /** P33b: the network was edited since the study started (independent
       *  of `stale`); null when the record cannot say (Unavailable). */
      edited_since_study?: boolean | null
      /** The server's reason when it is out of date with no edit; absent otherwise. */
      out_of_date_note?: string | null
      summary: {
        archetype?: EhArchetype | null
        certified?: boolean | null
        batteries?: BatteryResult | null
        verdict?: string | null
        feeder_bound?: EhFeederBound | null
        rare_outages_held?: EhRareOutagesHeld | null
        undecided_by_battery?: boolean
        undecided_by_start?: string
        assumed_ranges?: EhAssumedRanges | null
        no_failure_data?: string | null
        /** Plants counted as one unit because no unit size was entered: ", if the 40 MW of … (assumed)". */
        one_unit?: string | null
        /** The sentence above is the verdict: only this supply holds back a reached goal. */
        no_failure_data_holds?: boolean
        /** What the hours leave out whatever the verdict: ready sentences. */
        not_counted?: string[]
        /** The average over all years; `worst_stage` holds what the verdict is about in a staged plan. */
        mc_lole_h_per_year?: number | null
        worst_stage?: EhStage | null
        target_lole_h?: number | null
        ens_cap_permyriad?: number | null
        achieved_ens_permyriad?: number | null
        cost_at_target_eur?: number | null
        solves?: string | null
        completeness?: Record<string, string>
        template?: string
        [extra: string]: unknown
      }
      findings: EhReviewFinding[]
      next_steps: string[]
      how_to_apply?: string
    }

/** One default a study assumed (#1645 `run_assumptions`): what it is, its value in words, where it comes from,
 *  and the flow section, component, unit(s) and field it names ("d1, d2" when it joins several units). */
export interface EhStudyAssumption {
  key: string
  label: string
  value: unknown
  shown: string
  source: string
  reason: string | null
  section: string
  card: string
  component: string
  entity: string
  field: string
}

/** Study lifecycle record from GET /results/eh_study. */
/** One live study on the active project (`GET /results/running_study`). */
export interface RunningStudyRow {
  study: string
  label: string
  aborting: boolean
  /** A decision study's kind (`run`, `tornado`, …); null for every other key. */
  kind: string | null
  study_id: string | null
}

/** The first live study (all null when none runs) and every live one. */
export interface RunningStudyProbe {
  study: string | null
  label: string | null
  aborting: boolean
  kind: string | null
  study_id: string | null
  running: RunningStudyRow[]
  /** The active project these run on, as the backend has it: `{name}` in an abort path. */
  project?: { id: string | null; name: string | null }
}

export interface EhStudyPayload {
  status: string
  study?: string
  archetype?: EhArchetype
  stages?: string[] | null
  budget_solves?: number
  /** Calculation steps used so far: 0 at start, live while running (template-e2e 69). */
  solves_consumed?: number
  /** E4-32: where the certification's drawing stands while it runs. */
  drawing?: LoopDrawingState | null
  report?: EhReferenceDesignReport | null
  error?: string | null
  started_at?: number
  finished_at?: number | null
  /** P33b: the project's edit counter when the study started. */
  network_revision?: number | null
  /** P33b: true when the network was edited since the study started; null
   *  while running or for a record that cannot say (Unavailable). */
  edited_since_study?: boolean | null
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  /** True when an app update corrected the Monte Carlo since; absent otherwise. */
  corrected_since_study?: boolean
  /** The cause in words. */
  corrected_since_text?: string
  /** The electrical model marks other loads as critical than the network does; absent otherwise. */
  critical_load_note?: string
  /** The defaults the study assumed; absent on an older record (not recorded), `[]` when none. */
  assumptions?: EhStudyAssumption[]
}

export interface EhRedundancyOption {
  scenario_id: string
  status: string
  condition?: string | null
  cost_at_target_eur?: number | null
  /** Why it has no cost, in words. */
  cost_reason?: string | null
  achieved_ens_mwh?: number | null
  meets_target?: boolean | null
  not_applicable?: boolean
  binding_metric?: string
}

export interface EhRedundancyTable {
  certify_method?: string
  ens_cap_permyriad?: number
  options?: EhRedundancyOption[]
  comparable_solved?: number
  aborted?: boolean
  /** `undecided_with`: options whose cost differs by less than the precision of the plans. */
  selection?: { selected_id?: string | null; undecided_with?: string[] } | null
  selection_error?: string | null
  /** Set where only some of the solved options keep the reserves for running without the grid. */
  reserves_note?: string | null
}

export interface EhLeverOption {
  kind: string
  value: number
  unit?: string
  status: string
  cost_at_target_eur?: number | null
  /** Why it has no cost, in words. */
  cost_reason?: string | null
  achieved_ens_mwh?: number | null
  meets_target?: boolean | null
  ineffective?: boolean
  ineffective_reason?: string | null
  /** True when the option is looser than the pack or connection permits
   *  (an import rating above the connection's, an import cap above the
   *  pack's); null when the lever has no such limit. */
  exceeds_pack_cap?: boolean | null
  /** The engine's plain-words note, e.g. why the pack does not permit it. */
  autonomy_note?: string | null
  /** Why this import cap was not solved, in words; null when it was. */
  refusal?: string | null
  /** The solved size in MW of each connection the solve sizes, where one is smaller than this cap allows,
   *  or where a cap of 0 MW closes one that keeps a size. */
  solved_sizes_mw?: Record<string, number> | null
  /** The largest size in MW of each, where this import cap is above them all and so changes nothing. */
  cap_without_effect_mw?: Record<string, number> | null
}

export interface EhLeverTable {
  kind?: string
  options?: EhLeverOption[]
  comparable_solved?: number
  skipped_kinds?: string[]
  /** As in `EhRedundancyTable`; the base design counts too. */
  reserves_note?: string | null
  honesty_notes?: string[]
  aborted?: boolean
  /** True when a later solve cleared the stored table and this is the kept study report's copy. */
  stale?: boolean
  /** The base design's cost at the same target, on the same basis as each
   *  option's `cost_at_target_eur` (template-e2e 22 S3). */
  base_cost_eur?: number | null
}

export interface EhDtcContingency {
  contingency: string
  status: string
  condition?: string | null
  /** `per_load` only (P16): unserved MWh per critical Load. */
  critical_unserved_by_load?: Record<string, number> | null
  critical_loads?: string[]
  noncritical_loads?: string[]
  critical_unserved_mwh?: number | null
  noncritical_unserved_mwh?: number | null
  cost_at_target_eur?: number | null
  /** Why it has no cost, in words. */
  cost_reason?: string | null
  built_p_nom_mw?: number | null
}

export interface EhDtcStressTable {
  mode?: string
  attribution?: string
  /** `per_load` only: critical Loads' VOLL premium ε (priority, not a price). */
  voll_premium_eps?: number | null
  /** `per_load` only: false where a lossy path can invert the priority. */
  priority_exact?: boolean
  priority_caveat_links?: string[]
  priority_caveat_line_losses?: boolean
  /** Set when `per_load` refused (no Load-keyed shed data). */
  refused?: string | null
  contingencies?: EhDtcContingency[]
  honesty_notes?: string[]
  comparable_solved?: number
  aborted?: boolean
}

export interface EhDtcPlanningTable {
  mode?: string
  attribution?: string
  contingencies?: EhDtcContingency[]
  comparable_solved?: number
  aborted?: boolean
}

// ── The firm-capacity (planning reserve margin) standard, Phase 8 §4 ────────
//
// KEY NAMES ARE VERBATIM from the backend and must stay that way: they come
// from `services/adequacy/report.py::reserve_margin_payload` and its
// `sanitize_reserve_margin_payload` wire pass, and the identical shape is
// published a second time as `AdequacyReport.reserve_margin` (amendment
// v1.2(7)) so the two surfaces cannot drift. The panel is the only reader, so
// a rename here would fork the contract with nothing going red.

/** One derating row — per (asset, PERIOD): a must-take credit is measured over
 *  that period's peak hours, so the same unit derates differently per period
 *  (amendment v1.1(3)). */
export interface ReserveMarginAsset {
  name: string
  period: string
  kind: 'generator' | 'storage'
  /** The BUILT capacity in the solved plan — `p_nom_opt` for an extendable
   *  (which is the point of the standard: the capacity it forced into being),
   *  the fixed constant otherwise. `null` when the solve has no number for it. */
  capacity_mw: number | null
  /** (1 − outage rate) × availability, clamped to [0, 1]. A PROXY — see
   *  `basis`/`source`, which are what make it inspectable. */
  derate: number
  /** "FOR" | "EFORd" — never silently converted. `1 − FOR` is not a UCAP
   *  derate: FOR excludes reserve-shutdown hours and is optimistic exactly
   *  for the peakers that sit at the margin. */
  basis: string
  /** "asset" (the user entered it) | "carrier_default" (a class average they
   *  did not) | "missing". */
  source: string
  extendable: boolean
  /** derate × capacity_mw, or less where the connections let less through to the loads. */
  firm_mw: number
  /** A reservoir takes full POWER credit while its ENERGY limit is what binds
   *  it — recorded, not fixed (plan §1.4). */
  energy_limited: boolean
  /** Phase 12b — what this row's availability looked like IN THIS PERIOD:
   *  "none" (no time series — storage, a static p_max_pu), "constant" (a
   *  series that does not vary here — window-independent), or "varying".
   *  Optional: a payload persisted before 12b lacks it. */
  profile_kind?: 'none' | 'constant' | 'varying'
  /** `profile_kind === "varying"`. */
  nettable?: boolean
  /** `nettable` AND built — the row actually shaped the net-load window. */
  netted?: boolean
  /** What `derate` would have been had the standard been built on the
   *  net-load window. A SECOND PROXY, never a correction. null when the row
   *  has no varying profile or the period has no `ok` net window. */
  derate_net?: number | null
  /** In how many of the period's peak hours it reaches the site (E1-31). Absent on an older result. */
  peak_hours_reached?: number | null
  /** Why a battery counts for less than in full: how the margin treats it after a failure. */
  battery_reason?: string
}

/** Phase 12b — the net-load window for one period. ALWAYS present on a
 *  period row served by a 12b backend, with a status rather than a null:
 *  `nothing_netted` = no row is both nettable and built (the net window IS
 *  the gross window; no zero-delta "finding" is published);
 *  `no_finite_demand` = the stashed demand had no finite value. "Netted
 *  capacity" is NOT "VRE": every unit whose availability varies over the
 *  period is netted, a thermal maintenance schedule included. */
export interface NetWindowBlock {
  status: 'ok' | 'nothing_netted' | 'no_finite_demand' | 'empty_window'
  netted_assets: string[]
  snapshots: string[]
  n_hours: number
  net_peak_mw: number | null
  gross_at_net_peak_mw: number | null
  netted_mw: number | null
  overlap_hours: number | null
  firm_gross_mw: number | null
  firm_net_mw: number | null
}

/** The peak hour that decides the firm capacity. */
export interface DecidingHour {
  hour: string
  load_mw: number
  /** What arrives in that hour at most. The rows of the assets add up to it. Over the load, times the peak, it is
   *  the firm capacity. */
  arrives_mw: number | null
  /** The loads that hold it down; empty when they are all the loads there are. */
  buses: string[]
  reaches_mw: number | null
  needs_mw: number
  /** In how many peak hours there is too little. */
  hours_short: number
  shut: string[]
  at_limit: string[]
  /** Those at their limit that hold back their ring, because power splits by impedance there. */
  split_by?: string[]
  uncounted: string[]
  /** The lowest hour with another cause. */
  next: { hour: string; firm_mw: number; shut: string[]; at_limit: string[]; split_by?: string[] } | null
}

/** One investment period's standard and what met it. */
export interface ReserveMarginPeriod {
  period: string
  /** Unweighted MW maximum of electrical demand — never a weighted sum.
   *  null when the stashed demand had no finite value (Phase 12b widened it
   *  so the report surface degrades as the route already did). */
  peak_mw: number | null
  required_mw: number | null
  firm_mw: number
  /** firm_mw / peak_mw − 1; null when the period has no demand. */
  margin_achieved: number | null
  /** The plan REACHES the standard. */
  met: boolean
  /** The standard SHAPED the plan — firm capacity on the bound. SEPARATE from
   *  `met` (amendment v1.2(5)): a margin the fixed fleet already satisfies is
   *  met and NOT binding, and reporting it as binding would credit the margin
   *  for capacity that was always there. */
  binding: boolean
  /** N, the number of peak hours the must-take credit was measured over. */
  n_peak_hours: number
  /** The selected timestamps — longer than N when snapshots tie. Published
   *  because a proxy nobody can inspect is a number nobody can check. */
  peak_snapshots: string[]
  /** null when an active extendable has an unbounded `p_nom_max`: "unbounded"
   *  is not a number and `inf` is not JSON (amendment v1.2(4)). The flag below
   *  says which case the null is — a clamp would have invented a ceiling
   *  nobody entered. */
  max_achievable_mw: number | null
  max_achievable_unbounded: boolean
  /** Phase 12b. Optional: a payload persisted before 12b lacks it. */
  net_window?: NetWindowBlock | null
  /** The peak hour that is covered least. Absent on an older result. */
  deciding?: DecidingHour | null
  /** What the last MW of the margin costs in the plan; null when the solve chose no size under it. */
  price_eur_per_mw?: number | null
  /** What the euros cover: a year, or all investment periods together. */
  price_covers?: 'year' | 'horizon'
}

export interface ReserveMarginPayload {
  /** Fraction: 0.15 == 15 %. */
  margin: number
  /** True under the myopic strategy: the block describes the LAST period
   *  solved only. Optional: a payload persisted before 12b lacks it. */
  partial_periods?: boolean
  /** True when the periods share ONE `Generator-p_nom` variable set and the
   *  system degenerates to a single standard at `max_P peak_P`. Calling that
   *  "per period" would be a claim the constraint does not support. */
  horizon_wide: boolean
  by_period: ReserveMarginPeriod[]
  assets: ReserveMarginAsset[]
  /** basis → how many credited assets carried it. */
  derating_bases: Record<string, number>
  /** How the margin counts each battery. Absent without one, and on a result from before the rule. */
  batteries?: BatteryResult
  /** On such an older result: that it still counted the batteries in full. */
  battery_note?: string
  /** Batteries drawn as a store with a charger and a discharger, which the margin leaves out. Absent on an older result. */
  store_batteries?: string[]
  /** Grid imports without outage data, counted as always available. Absent on an older result. */
  imports_without_data?: string[]
  /** Judged by an older rule: the average over the peak hours, not the lowest one. */
  judged_by_average?: boolean
}

/** One plant's curtailment split by cause (IPP ticket 05), in MWh. */
export interface CurtailmentCauses {
  export_limit: number | null
  negative_price: number | null
  both: number | null
  other: number | null
}

export interface CurtailmentByCausePlant {
  /** Null for a plant of unlimited size, which has no figure. */
  total_mwh: number | null
  available_mwh: number | null
  /** Absent when the split is not established. */
  by_cause_mwh?: CurtailmentCauses
  by_period?: Record<string, CurtailmentCauses>
}

export type CurtailmentNotEstablishedReason =
  | 'export_link_missing' | 'export_price_missing'
  | 'no_commercial_solve_record' | 'export_price_changed_since_solve'
  | 'export_flow_missing'

/** GET /results/curtailment/by_cause (204 → null before a solve). */
export type CurtailmentByCausePayload =
  | { status: 'ok'; export_link: string; export_capacity_mw: number | null
      negative_price_hours: number; plants: Record<string, CurtailmentByCausePlant> }
  | { status: 'not_established'; reason: CurtailmentNotEstablishedReason | (string & {})
      plants: Record<string, CurtailmentByCausePlant> }

export interface AcPfNotes {
  // `carried_mw`: the part of `peak_mw` that the flow still carries, as the input of a link.
  unserved: { hours: number; peak_mw: number; carried_mw: number } | null
  // Snapshots in which the optimisation's record is incomplete; the flow carries the whole load there.
  no_balance: number
  above_rating: Array<{ generator: string; hours: number; worst_mw: number; limit_mw: number }>
  /** The reactive limits of the machines that hold a voltage (E2-21); missing or null on a flow from before. */
  reactive?: {
    // Still beyond a limit: the bus that balances the grid, and the `unsettled` snapshots, solved without the limits.
    beyond: Array<{ bus: string; generators: string[]; hours: number; worst_mvar: number; limit_mvar: number; side: 'max' | 'min'; balances: boolean }>
    // Held at a limit, so the voltage moved; `worst_pu` is farthest from the set point.
    at_limit: Array<{ bus: string; generators: string[]; hours: number; limit_mvar: number; side: 'max' | 'min'; worst_pu: number; set_pu: number }>
    unsettled: number
    not_stated: string[]
  } | null
  // Largest change against the optimisation, per generator that balances the flow.
  balancing: Array<{ generator: string; max_mw: number }>
  // `max_mw` is null when no snapshot has a solution.
  without_generator: Array<{ bus: string; buses: number; max_mw: number | null }>
  // Buses with neither a generator nor a branch: only links reach them.
  single_buses: string[]
}

// One AC PF convergence row: `ok: null` means PyPSA did not report convergence
// for that snapshot (unknown: neither converged nor failed).
export type AcPfConvergenceRow = { snapshot: string | null; period?: number | string | null; ok: boolean | null }

/** One card of the Results headline strip (`GET /results/headline_kpis`). */
export interface HeadlineCard {
  id: string
  value: number | null
  /** "currency/yr", "currency" (whole horizon), "%", "MWh" or "<ISO code>/MWh". */
  unit: string | null
  state: 'ready' | 'zero' | 'not_run' | 'running' | 'not_modelled' | 'not_applicable' | 'stale' | 'unavailable'
  /** One plain sentence when there is no figure. */
  reason: string | null
  formula_id: string | null
  /** What the figure belongs to, e.g. the line at the peak loading. */
  detail: string | null
  /** LCOE card only (guided-results 04): the year whose money the real LCOE is in; null when not stated. */
  money_year?: number | null
  /** LCOE card only: its basis line, e.g. "investment case · per MWh generated, after tax · real basis, 2024 EUR". */
  basis?: string
  /** LCOE card only (te-24, LCOE-CAVEAT-1): one sentence when the figure is above the owner's
   *  bound, e.g. "Above € 300/MWh, high for a hospital: …"; null at or below it. */
  caveat?: string | null
  /**
   * This case minus its base case, in the card's unit (`?compare=1` only).
   * `pct` is null over a zero base; `value` is null, with `note` saying why,
   * when the base has no figure to subtract.
   */
  delta: { value: number | null; pct: number | null; note: string | null } | null
  /** The figure per investment period, for a run with two or more; `basis` says what a point is. */
  trend: { basis: string; points: { period: number | string; value: number }[] } | null
  /** `co2_annual` only (DC review 02): the CO₂ limit goal's limit (t CO₂/yr),
   *  whether it was reached (bound), its cost (€/t, only when reached) and,
   *  on a multi-period run, the period the figure is (the highest). */
  limit_t_per_yr?: number | null
  reached?: boolean
  shadow_price_eur_per_t?: number | null
  period?: number | string | null
}
/** `GET /results/co2_limit` (DC review 02, `services/solver/co2_cap.py`). */
export interface Co2LimitResult {
  /** null on a refusal of a limit that could not be read. */
  limit_t_per_yr: number | null
  /** Set when the solve under the limit was infeasible or the limit was refused. */
  refusal?: {
    /** `co2_cap_unreachable`, `co2_cap_invalid`, or another refusal's code. */
    code: string
    /** One plain sentence, the solve log's own. */
    message: string
    /** The least emissions reachable per period ("all" on a single-period run); null when not found. */
    least_t_per_yr?: Record<string, number | null> | null
    without_limit?: 'feasible' | 'infeasible' | 'not_found'
    extra_solves?: number
  } | null
}
/** The open project against its base case: the base itself, or a sensitivity case of it. */
export interface HeadlineComparison {
  role: 'base' | 'case'
  /** The base case's name and id; the server always sends both. */
  base_name: string
  base_project_id: string
  comparable: boolean
  /** One plain sentence when the case is not compared with its base. */
  reason: string | null
  /** What each change is a change of, on a case that compares. */
  basis: string | null
}
export interface HeadlineKpis {
  kind: 'energy_hub' | 'microgrid' | 'network'
  cards: HeadlineCard[]
  /** Null on the plain fetch; `?compare=1` reads the base case. */
  comparison: HeadlineComparison | null
}

export interface ReserveHolder { name: string; kind: 'generator' | 'storage_unit'; held_mw: number }

export interface OperatingReserveResult {
  shares: { load: number; pv: number; wind: number } | null
  not_counted: string[]
  // `holders` (01d) is on binding hours only: the units holding the reserve, largest first.
  per_snapshot: { snapshot: string; required_mw: number; held_mw: number; binding: boolean; holders?: ReserveHolder[] }[]
  binding: string[]
  reason: string | null
}

/** `/results/prices` and `/results/price_drivers` on a solve whose bus prices are not
 *  marginal prices (assistant-assurance 17: an integer solve), in place of the payload. */
export type PricesWithheld = { status: 'unavailable'; reason: string }

export function isPricesWithheld(x: unknown): x is PricesWithheld {
  return !!x && typeof x === 'object' && (x as { status?: unknown }).status === 'unavailable'
}

/** The reactive demand the AC power flow gave each load and each link that draws power, and where it came from (LOAD-PF-2). */
export interface LoadPfRow {
  load: string
  /** Only on a link that draws power (an electrolyser). */
  component?: 'Link'
  source: 'project' | 'load' | 'campus file' | 'assumed'
  /** At the load's peak MW; negative = leading; null = the load never draws power. */
  pf: number | null
  /** What the campus file says where the project's own number won over it. */
  pf_campus_file: number | null
  /** The number typed on the load where its own reactive demand counts first. */
  pf_load?: number | null
  /** The number typed on the load counts, not the grid file's 0 Mvar. */
  file_zero?: boolean
  kind: string | null
}
export interface LoadPfStatus {
  /** null = a run from before the loads' power factors were recorded. */
  load_mvar?: { rows: LoadPfRow[], error: string | null, campus_file: boolean, /** An older run: counted at power factor 1. */ links?: string[], /** A load and a link share them, so their number in the campus file was not used. */ shared_names?: string[] } | null
  /** Loads whose power factor in the campus file changed since the run. */
  load_pf_changed?: string[]
  /** Loads, or beside a table the links, that an older run counted at power factor 1, because nothing gave one. */
  loads_at_pf_one?: string[]
  /** "Assumes a power factor for 3 of 5 loads.", for the places that show a figure of the flow elsewhere. */
  load_pf_assumed?: string | null
  /** The run took power factors that no longer hold (an older run, or a changed campus file). */
  load_pf_outdated?: boolean
  load_pf_defaults?: { it?: number, other?: number }
}

export const resultsApi = {
  // The strip says so itself when this fails (one message, not a toast as well).
  // The CO₂ limit goal of the last solve (DC review 02); null when it had none. After an
  // infeasible solve under the limit, `refusal` says so and names the least emissions reachable.
  getCo2Limit: () => client.get<Co2LimitResult>('/results/co2_limit', { skipErrorToast: true }).then(r => r.status === 204 ? null : r.data),
  getHeadlineKpis: () => client.get<HeadlineKpis>('/results/headline_kpis', { skipErrorToast: true }).then(r => r.status === 204 ? null : r.data),
  // The same cards with the base case read as well; slower, so the strip asks after it has painted.
  getHeadlineComparison: () => client.get<HeadlineKpis>('/results/headline_kpis', { params: { compare: 1 }, skipErrorToast: true }).then(r => r.status === 204 ? null : r.data),
  // Operating reserve of the last solve (homer-parity 01b/01c): shares are fractions of load / PV / wind; null when off.
  getOperatingReserve: () => client.get<OperatingReserveResult>('/results/operating_reserve', { skipErrorToast: true }).then(r => r.status === 204 ? null : r.data),
  getCostBreakdown: () => client.get<CostBreakdown>('/results/cost_breakdown').then(r => r.status === 204 ? null : r.data),
  getStatistics: () => client.get('/results/statistics').then(r => r.status === 204 ? null : r.data),
  getGeneratorResults: (source?: ResultSource, range?: TSRange) => client.get('/results/generators', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  getStorageResults: (source?: ResultSource, range?: TSRange) => client.get('/results/storage', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  // StorageUnit / Store power-flow time series (signed MW; positive = discharge,
  // negative = charge). Frontend splits these into "production" and "consumption"
  // for display, mirroring how generators/loads are visualised in the Dispatch tab.
  getStorageDispatchResults: (source?: ResultSource, range?: TSRange) => client.get('/results/storage_dispatch', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  getStoreDispatchResults:   (source?: ResultSource, range?: TSRange) => client.get('/results/store_dispatch',   tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  getStoreEnergyResults:     (source?: ResultSource, range?: TSRange) => client.get('/results/store_energy',     tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  getLineResults: (source?: ResultSource, range?: TSRange) => client.get('/results/lines', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  // Per-link p0 (signed MW): positive = bus0 → bus1. Drives the Links
  // section of the Dispatch tab, grouped by link carrier (DC, H2, electrolyser, …).
  getLinkResults: (source?: ResultSource, range?: TSRange) => client.get('/results/links', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  // Per-electrolyser LCOH (€/MWh_H2 and €/kg_H2). One row per electrolyser-
  // like link plus a fleet-aggregated `total`. 204 / empty rows when no
  // qualifying links exist or the run isn't solved.
  getLcoh: () => client.get<{
    rows: Array<{
      name: string
      carrier: string
      p_nom_opt_mw: number
      efficiency: number
      // Fixed cost: (capital_cost + fom_cost) × p_nom_opt — the LP coefficient.
      // The name predates FOM and is API; `fom_eur_per_year` is the O&M share.
      capex_eur_per_year: number
      fom_eur_per_year?: number
      // The same for the years in service of all periods: what the LCOH counts.
      capex_eur: number
      vom_cost_eur: number
      electricity_cost_eur: number
      h2_produced_mwh: number
      lcoh_eur_per_mwh_h2: number | null
      lcoh_eur_per_kg_h2: number | null
      by_period?: Array<LcohPeriodEntry>
    }>
    total: null | {
      h2_produced_mwh: number
      capex_eur_per_year: number
      fom_eur_per_year?: number
      // The same for the years in service of all periods: what the LCOH counts.
      capex_eur: number
      vom_cost_eur: number
      electricity_cost_eur: number
      lcoh_eur_per_mwh_h2: number
      lcoh_eur_per_kg_h2: number
      by_period?: Array<LcohPeriodEntry>
    }
    currency: string
    /** Links left out because the carriers of their buses don't say what they make. Only when there are any. */
    unsure_links?: string[]
  }>('/results/lcoh').then(r => r.status === 204 ? null : r.data),
  // The cost per tonne of ammonia (guided-results 10): the Energy Hub report's figure
  // (`eh_report._fill_lcoa`), read from the served run. `total.buses` names the product bus it
  // is made on; `unavailable_reason` (integer solve) or `not_established` say why it has none.
  getLcoa: () => client.get<{
    rows: Array<{ name: string; bus: string; nh3_t: number; cost_eur: number; lcoa_eur_per_t: number | null }>
    total: null | { lcoa_eur_per_t: number; nh3_t: number; cost_eur: number; t_basis: string[]; buses: string[] }
    currency: string
    unavailable_reason?: string
    message?: string
    not_established?: string
  }>('/results/lcoa').then(r => r.status === 204 ? null : r.data),
  getTransformerResults: (source?: ResultSource, range?: TSRange) => client.get('/results/transformers', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  getPrices: (source?: ResultSource, range?: TSRange) => client.get('/results/prices', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  // Per-generator unit-commitment results (status, start/shut counts, on-hours,
  // capacity factor when on, UC costs). Populated only when committable=True
  // on at least one generator; otherwise n_committable=0 and the panel hides.
  // status_grid is the binary on/off matrix (snapshot × committable_gen) used
  // by the heatmap visualisation.
  getUnitCommitment: (range?: TSRange) =>
    client.get<{
      generators: Array<{
        name: string; carrier: string; p_nom_MW: number
        n_starts: number; n_shuts: number
        hours_on: number; energy_mwh: number
        capacity_factor_when_on_pct: number
        total_uc_cost_eur: number
      }>
      status_grid: { index: string[]; columns: string[]; data: number[][] } | null
      n_committable: number
      note?: string
    }>('/results/unit_commitment', tsParams(undefined, range)).then(r => r.status === 204 ? null : r.data),
  // Per-line congestion shadow prices (€/MWh) from the LP duals. Captures
  // binding_hours / max_mu / mean_mu_when_binding / congestion_rent_eur.
  // Requires assign_all_duals=True at solve time (backend default).
  getLineDuals: () =>
    client.get<{
      rows: Array<{
        name: string
        s_nom_MW: number
        binding_hours: number
        // Subset of binding_hours where |mu| ≥ 10,000 €/MWh — typically
        // VOLL-priced load shedding, not physical congestion. UI surfaces
        // separately so users don't mistake it for transmission scarcity.
        voll_bound_hours: number
        max_mu_eur_per_MWh: number
        mean_mu_when_binding_eur_per_MWh: number
        congestion_rent_eur: number
      }>
      total_congestion_rent_eur: number
      n_snapshots: number
      note?: string
    }>('/results/line_duals').then(r => r.status === 204 ? null : r.data),
  // Per-carrier KPIs (capacity factor / curtailment / market value / revenue /
  // energy / capacity) for Generator + StorageUnit + Store + Link. Wraps
  // PyPSA's n.statistics helpers groupby='carrier'. Decimal CF returned as
  // percent (× 100). curtailment_pct is computed against (energy + curtailment).
  getCarrierKpis: () =>
    client.get<{
      rows: Array<{
        component: string
        carrier: string
        capacity_mw: number
        energy_mwh: number
        capacity_factor_pct: number
        // null where the row has no curtailment (storage, thermal plant, unlimited size).
        curtailment_mwh: number | null
        curtailment_pct: number | null
        // null (never 0) on an integer (MIP) solve: priced at bus prices
        // that are not prices — see price_limit.
        market_value_eur_per_mwh: number | null
        revenue_eur: number | null
      }>
      // "mip_duals_not_marginal" when the price-based columns are withheld.
      price_limit?: string
    }>('/results/carrier_kpis').then(r => r.status === 204 ? null : r.data),
  // Per-carrier + per-generator CO₂ emissions over the solved horizon, plus
  // the shadow price of any active primary-energy CO₂ cap. See backend
  // docstring for the computation (Σ p·weight × co2/efficiency).
  getEmissions: () =>
    client.get<{
      total_tCO2: number
      // Set while a fuel unit states no efficiency, so every figure is too low (E5-34).
      efficiency_note?: string | null
      by_carrier: Array<{ carrier: string; tCO2: number; share_pct: number }>
      by_generator: Array<{
        name: string; carrier: string; energy_mwh: number; tCO2: number
        intensity_tCO2_per_MWh_out: number
        component?: string  // present for StorageUnit / Store contributors
      }>
      // Legacy single-cap field — first active cap. Kept for older
      // consumers; new code should iterate `caps[]` to handle per-period
      // caps and horizon-wide caps in one pass.
      cap: {
        active: boolean
        name?: string
        cap_tCO2?: number | null
        // null when the cap's dual is missing or non-finite (unknown).
        shadow_price_eur_per_tCO2?: number | null
        slack_tCO2?: number | null
      }
      // All active primary_energy + co2_emissions constraints. `scope` =
      // 'period' when investment_period is set on the constraint, 'horizon'
      // otherwise. `binding` is true when slack ~= 0 (the cap is tight).
      caps: Array<{
        active: true
        name: string
        investment_period: number | null
        scope: 'period' | 'horizon'
        cap_tCO2: number | null
        // null on a CO₂ limit goal row whose period's tonnes were not counted.
        used_tCO2: number | null
        // null when the cap's dual is missing or non-finite (unknown).
        shadow_price_eur_per_tCO2: number | null
        slack_tCO2: number | null
        binding: boolean | null
        // The CO₂ limit goal's own rows (DC review 02), named "CO₂ limit".
        goal?: boolean
      }>
      is_multi_period: boolean
      // Per-investment-period breakdown. Empty on flat (single-period)
      // networks. Each entry mirrors the top-level shape but scoped to
      // one period.
      by_period: Array<{
        period: number | string
        total_tCO2: number
        by_carrier: Array<{ carrier: string; tCO2: number; share_pct: number }>
        by_generator: Array<{
          name: string; carrier: string; energy_mwh: number; tCO2: number
          intensity_tCO2_per_MWh_out: number; component?: string
        }>
      }>
    }>('/results/emissions').then(r => r.status === 204 ? null : r.data),
  // AC-PF-only result series. The LP stage doesn't compute v_mag_pu or q —
  // these endpoints return null (204) when no Stage 2 snapshot is available.
  // Frontend uses the null to hide the corresponding LoadFlow sections.
  getVoltages: (source?: ResultSource, range?: TSRange) =>
    client.get('/results/voltages', tsParams(source ?? 'ac_pf', range)).then(r => r.status === 204 ? null : r.data),
  getLineReactive: (source?: ResultSource, range?: TSRange) =>
    client.get('/results/line_reactive', tsParams(source ?? 'ac_pf', range)).then(r => r.status === 204 ? null : r.data),
  getTransformerReactive: (source?: ResultSource, range?: TSRange) =>
    client.get('/results/transformer_reactive', tsParams(source ?? 'ac_pf', range)).then(r => r.status === 204 ? null : r.data),
  // Per-cell diagnosis for prices above a threshold — used by the Load Flow
  // "Price drivers" panel to answer "why is the price 3000 at hour X?".
  // Returns the most-likely marginal generator + a one-word category
  // (load_shedding / thermal_peaker / transmission / unattributed).
  getPriceDrivers: (threshold = 2000, limit = 200) =>
    client.get<PricesWithheld | {
      threshold: number; total_above_threshold: number; truncated: boolean
      rows: Array<{
        snapshot: string; bus: string; price: number
        marginal_gen: string | null; marginal_cost: number; carrier: string
        dispatch: number; voll_slack_active: boolean; voll_dispatch: number
        diagnosis: 'load_shedding' | 'thermal_peaker' | 'transmission' | 'unattributed'
      }>
    }>(`/results/price_drivers`, { params: { threshold, limit } })
      .then(r => r.status === 204 ? null : r.data),
  // No `source` (LP-only, see `getUnitCommitment`) — `range` is the first
  // param. Every caller that referenced this bare as a `queryFn`
  // (AggregatedOverview.tsx, Dispatch.tsx) has been updated to wrap it in
  // an arrow (`() => resultsApi.getCurtailment()`); calling with no
  // arguments still produces a byte-identical request to before.
  getCurtailment: (range?: TSRange) => client.get('/results/curtailment', tsParams(undefined, range)).then(r => r.status === 204 ? null : r.data),
  // The horizon's curtailment per plant, split by export limit / negative
  // price / both / other (IPP ticket 05); not windowed.
  getCurtailmentByCause: () => client.get<CurtailmentByCausePayload>('/results/curtailment/by_cause')
    .then(r => (r.status === 204 ? null : r.data)),
  // Per-carrier economic roll-up on the LIVE in-memory network. Powers the
  // per-carrier KPI strips in the Results / Dispatch tab. Shape mirrors
  // `CarrierEconomics` in Compare View (revenue_meur, opex_meur split into
  // gen_cost / storage_charge_cost / curtailment_cost / lost_load_cost,
  // capex_meur, dispatch_gwh, lcoe_eur_per_mwh).
  getEconomicsByCarrier: () => client.get<{
    // False means the figures were never resolved (unsolved network, or the
    // roll-up itself failed) and every number below is a default zero rather
    // than a measurement — ADR-0001. Optional so a response from an older
    // backend, which omitted the field entirely, is not read as `false`.
    available?: boolean
    /** Unserved energy whose cost the solve did not record: the 0 below is no figure. */
    lost_load_cost_unknown?: boolean
    // revenue / storage charge cost (and opex + LCOE of a carrier holding
    // one) are null on an integer (MIP) solve — see unavailable_reason.
    by_carrier?: Record<string, {
      revenue_meur: { total: number; by_period: Record<string, number> } | null
      opex_meur:    { total: number; by_period: Record<string, number> } | null
      gen_cost_meur?: { total: number; by_period: Record<string, number> }
      storage_charge_cost_meur?: { total: number; by_period: Record<string, number> } | null
      curtailment_cost_meur?:    { total: number; by_period: Record<string, number> }
      lost_load_cost_meur?:      { total: number; by_period: Record<string, number> }
      capex_meur:   { total: number; by_period: Record<string, number> }
      dispatch_gwh: { total: number; by_period: Record<string, number> }
      lcoe_eur_per_mwh: { total: number; by_period: Record<string, number> } | null
    }>
    // "mip_duals_not_marginal" when the price-based figures are withheld.
    unavailable_reason?: string
    error?: string
  }>('/results/economics_by_carrier').then(r => r.status === 204 ? null : r.data),
  getLoadResults: (source?: ResultSource, range?: TSRange) => client.get('/results/loads', tsParams(source, range)).then(r => r.status === 204 ? null : r.data),
  // VOLL slack-generator dispatch — only populated when the solver ran with
  // voll > 0 AND the LP shed any load. Returns TSPayload + totals or null.
  // `voll_eur_per_mwh` is the per-MWh VOLL the solver used; consumers
  // should prefer this over re-deriving it via cost/mwh division (which
  // breaks at zero MWh).
  // No `source` (LP-only) — `range` is the first param. Every bare-reference
  // caller (AggregatedOverview.tsx, Dispatch.tsx) has been updated to wrap
  // this in an arrow; calling with no arguments is still byte-identical to
  // before.
  // Minimal AdequacyReport from the last target-constrained solve
  // (GET /results/adequacy; 204 = not solved, 200 `{configured: false}` =
  // solved without a target — both null here, as before S2b; the panels'
  // "no target was applied" copy covers them). Shape:
  // pages/results/adequacy.tsx AdequacyReportPayload.
  getAdequacy: () => client.get('/results/adequacy')
    .then(r => (r.status === 204 || r.data?.configured === false ? null : r.data)),
  // COPT screening adequacy + FMECA ranking (Phase 2; 204 = no occurrence
  // data). Shape: pages/results/adequacy.tsx CoptPayload.
  getCopt: () => client.get('/results/copt')
    .then(r => (r.status === 204 ? null : r.data)),
  // The firm-capacity (planning reserve margin) standard the last solve
  // enforced (Phase 8 §4; 204 = nothing solved, no margin set, or no dispatch
  // to judge one against). The endpoint serves the PERSISTED solve-time stash
  // and never a recomputation — the wrapper measured its peaks with the
  // load-scaling transforms applied and the restore has since reverted them.
  // Shape: `ReserveMarginPayload` above.
  getReserveMargin: () => client.get('/results/reserve_margin')
    // S2b: 200 `{configured: false}` (solved without a margin) maps to null,
    // like the 204 (not solved) it used to share with it.
    .then(r => (r.status === 204 || r.data?.configured === false ? null : r.data as ReserveMarginPayload)),
  // Cost-vs-availability frontier (Phase 5; 204 = no study run this session).
  // Shape: pages/results/FrontierPanel.tsx FrontierPayload.
  getFrontier: () => client.get('/results/frontier')
    .then(r => (r.status === 204 ? null : r.data)),
  // Starts the epsilon-constraint study in a backend worker thread and
  // returns immediately; poll getFrontier for progress. Omitting targets uses
  // the backend's default spread.
  startFrontier: (targets_permyriad?: number[]) =>
    client.post('/results/frontier',
      targets_permyriad ? { targets_permyriad } : {}).then(r => r.data),
  // Sequential Monte-Carlo adequacy study, optionally with an ELCC table
  // (Phase 6; 204 = no study run this session). Shape: `McStatus` below.
  getMc: () => client.get('/results/mc')
    .then(r => (r.status === 204 ? null : r.data as McStatus)),
  // Starts the sampler in a backend worker thread and returns immediately;
  // poll getMc for progress. A bare POST is the useful default — every field
  // has an engine-side default this client must not fork, so `{}` is sent
  // rather than a hand-rolled set of frontend defaults. Rejects with the
  // axios error on 409 (a solve/sweep/frontier/MC is running); the detail
  // string NAMES the blocker and the panel renders it (see McPanel's
  // `blockerMessage`).
  startMc: (body?: McRequestBody) =>
    client.post('/results/mc', body ?? {}).then(r => r.data),
  // The assets an ELCC study may be asked for, for McPanel's picker. Always
  // 200 — an EMPTY `assets` list is an answer ("nothing in this network has a
  // capacity credit that could be measured"), not a 204, so there is no null
  // case to unwrap here. Membership agrees by construction with what
  // `startMc` accepts as `elcc_assets`, which is the whole reason the endpoint
  // exists: a name the picker offers and the run 404s on would be worse than
  // no picker at all.
  getElccCandidates: () => client.get('/results/mc/elcc_candidates')
    .then(r => r.data as ElccCandidatesPayload),
  // The adequacy-coupled planning loop (Phase 7; 204 = no loop has been run in
  // this session). While the worker runs, the SAME record is served with
  // `status: "running"` and an `iterations` list that GROWS between polls —
  // that is the whole point of the surface, since a run is up to eight full
  // capacity expansions plus an MC evaluation each.
  getCouplingLoop: () => client.get('/results/coupling_loop')
    .then(r => (r.status === 204 ? null : r.data as CouplingLoopPayload)),
  // Starts the loop in a backend worker thread and returns immediately; poll
  // getCouplingLoop for progress. `target_lole_h`, when sent, is the
  // horizon-basis number; omitted, the backend fills it (converted) and the
  // draws from the stored reliability goal (W3b-R). Every other field has an
  // engine-side default this client must not fork.
  // Rejects with the axios error on 409 (a solve/sweep/frontier/MC/loop is
  // running) and on the route's 422 set; the detail string NAMES the blocker
  // and the panel renders it through McPanel's `blockerMessage`.
  startCouplingLoop: (body: CouplingLoopRequestBody) =>
    client.post('/results/coupling_loop', body).then(r => r.data),
  // Asks a running loop to stop. IDEMPOTENT and 200 even when the run is
  // already finishing: the stop event is read before each solve and while
  // outages are drawn, so an abort costs at most the solve in flight; the loop ran on a
  // private copy, so the user's network is left as it was. 404 only when no
  // loop has ever been recorded.
  // Phase 12e: every study can be stopped. Same contract as the loops' —
  // 200 and idempotent whatever the run's state, 404 only if none was ever run.
  abortMc: () => client.post('/results/mc/abort')
    .then(r => r.data as { status: string; aborting: boolean }),
  abortFrontier: () => client.post('/results/frontier/abort')
    .then(r => r.data as { status: string; aborting: boolean }),
  abortFmeaSweep: () => client.post('/results/fmea_sweep/abort')
    .then(r => r.data as { status: string; aborting: boolean }),

  abortCouplingLoop: () => client.post('/results/coupling_loop/abort')
    .then(r => r.data),
  // The MARGIN-driven loop (Phase 9; 204 = no margin loop has been run in
  // this session). A SEPARATE study key from the coupling loop — both are in
  // the 409 mesh in both directions — serving its own record with its own
  // growing `iterations` list.
  getMarginLoop: () => client.get('/results/margin_loop')
    .then(r => (r.status === 204 ? null : r.data as MarginLoopPayload)),
  // Starts the margin loop in a backend worker thread and returns
  // immediately; poll getMarginLoop for progress. `target_lole_h` is REQUIRED
  // and horizon-basis. Rejects with the axios error on 409 (a
  // solve/sweep/frontier/MC/coupling-loop/margin-loop is running) and on the
  // route's 422 set — the unreachable ceiling and the unpriceable-asset
  // refusal both name themselves in the detail, which the panel renders
  // through McPanel's `blockerMessage`.
  startMarginLoop: (body: MarginLoopRequestBody) =>
    client.post('/results/margin_loop', body).then(r => r.data),
  // Asks a running margin loop to stop. IDEMPOTENT and 200 even when the run
  // is already finishing; 404 only when no margin loop has ever been
  // recorded. NOT folded into the coupling loop's abort: that route's stop
  // event belongs to a different record, and pressing it would report success
  // while this loop kept solving.
  abortMarginLoop: () => client.post('/results/margin_loop/abort')
    .then(r => r.data),
  // Energy Hub reference-design study (P1.5 HTTP / P5 panel). 204 = none this
  // session. Poll while status === 'running'; durable report also on
  // getEhReferenceDesign.
  // `quiet`: no global error toast — the hub-design panel shows its own
  // error line with Retry (P24-FE re-gate B4). The Expert panel is unchanged.
  getEhStudy: (opts?: { quiet?: boolean }) => client.get('/results/eh_study',
    opts?.quiet ? { skipErrorToast: true } : undefined)
    .then(r => (r.status === 204 ? null : r.data as EhStudyPayload)),
  startEhStudy: (body: EhStudyRequestBody) =>
    client.post('/results/eh_study', body).then(r => r.data),
  abortEhStudy: () => client.post('/results/eh_study/abort')
    .then(r => r.data as { status: string; aborting: boolean }),
  // Every study running on the active project (template-e2e 59 item 3): a
  // switch or delete stops each through `utils/studyAbortTable` and polls
  // until `study` is null. Quiet: the caller words its own failure.
  getRunningStudy: () => client.get('/results/running_study', { skipErrorToast: true })
    .then(r => r.data as RunningStudyProbe),
  // POST one study's abort path from `utils/studyAbortTable` (already filled in).
  abortStudyAt: (path: string) => client.post(path, undefined, { skipErrorToast: true })
    .then(r => r.data as { status?: string; aborting?: boolean }),
  getEhReadiness: (archetype: EhArchetype, budgetSolves?: number,
    dtcAttribution?: EhDtcAttribution,
    preview?: { stages?: string[]; pack_overrides?: Record<string, unknown> }) =>
    client.get('/results/eh_readiness', {
      params: {
        archetype,
        ...(budgetSolves ? { budget_solves: budgetSolves } : {}),
        ...(dtcAttribution ? { dtc_attribution: dtcAttribution } : {}),
        // E2E review m3: preview what will actually run.
        ...(preview?.stages ? { stages: preview.stages.join(',') } : {}),
        ...(preview?.pack_overrides
          ? { pack_overrides: JSON.stringify(preview.pack_overrides) } : {}),
      },
    }).then(r => r.data as EhReadiness),
  getEhReferenceDesign: () => client.get('/results/eh_reference_design')
    .then(r => (r.status === 204 ? null : r.data as EhReferenceDesignReport)),
  // P24: the review_eh_study findings as a route (one source). 204 = no study
  // and no stored report; a running study is 200 {status: 'running'}.
  getEhReview: () => client.get('/results/eh_review')
    .then(r => (r.status === 204 ? null : r.data as EhReview)),
  getEhRedundancy: () => client.get('/results/eh_redundancy')
    .then(r => (r.status === 204 ? null : r.data as EhRedundancyTable)),
  getEhLevers: () => client.get('/results/eh_levers')
    .then(r => (r.status === 204 ? null : r.data as EhLeverTable)),
  getEhDtc: () => client.get('/results/eh_dtc')
    .then(r => (r.status === 204 ? null : r.data as EhDtcStressTable)),
  getEhDtcPlanning: () => client.get('/results/eh_dtc_planning')
    .then(r => (r.status === 204 ? null : r.data as EhDtcPlanningTable)),
  // FMEA worksheet sidecar (Phase 3): manual class-D rows + mitigability
  // overlays, persisted per project. Computed rows come from getCopt and
  // merge client-side (pages/results/fmea.ts).
  getWorksheet: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/worksheet`).then(r => r.data),
  putWorksheet: (project: string, body: {
    manual_rows: Array<Record<string, unknown>>
    overlays: Record<string, { mitigability?: string; notes?: string }>
  }) => client.put(`/projects/${encodeURIComponent(project)}/worksheet`, body).then(r => r.data),
  // DC chain 16: the FMECA worksheet from the reliability-block diagram, and
  // the same rows as xlsx. Its states are drawn by FmecaSection, so no toast.
  getFmeca: () => client.get('/results/fmeca', { skipErrorToast: true }).then(r => r.data),
  getFmecaXlsx: () => client.get('/results/fmeca.xlsx', { skipErrorToast: true, responseType: 'blob' })
    .then(r => r.data as Blob),
  // DC chain 72: the project's common-cause groups (Expert editor); fmeca and the MC read them.
  getCommonCause: () => client.get('/results/fmeca/common_cause', { skipErrorToast: true })
    .then(r => r.data as CommonCausePayload),
  putCommonCause: (expected_version: number, groups: CommonCauseGroup[], replace_unreadable = false) =>
    client.put('/results/fmeca/common_cause', { expected_version, groups, replace_unreadable }, { skipErrorToast: true })
      .then(r => r.data as { version: number; groups: CommonCauseGroup[] }),
  // DC chain 72 PR 2c: the project's maintenance windows (Expert editor); the study records disclose them.
  getMaintenance: () => client.get('/results/fmeca/maintenance', { skipErrorToast: true })
    .then(r => r.data as MaintenancePayload),
  putMaintenance: (expected_version: number, windows: MaintenanceWindow[], replace_unreadable = false) =>
    client.put('/results/fmeca/maintenance', { expected_version, windows, replace_unreadable }, { skipErrorToast: true })
      .then(r => r.data as { version: number; windows: MaintenanceWindow[] }),
  // All computed failure-mode rows (A + last sweep's B/C) on one list.
  getFmeaModes: () => client.get('/results/fmea_modes')
    .then(r => (r.status === 204 ? null : r.data)),
  // Contingency sweep lifecycle (class B links + class C scenarios).
  getFmeaSweep: () => client.get('/results/fmea_sweep')
    .then(r => (r.status === 204 ? null : r.data)),
  postFmeaSweep: (scenarios: Array<Record<string, unknown>>) =>
    client.post('/results/fmea_sweep', { scenarios }).then(r => r.data),
  getStressScenarios: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/stress_scenarios`).then(r => r.data),
  // Class-C registry (P15): whole-list replace; the backend's 422 names the
  // rule a scenario breaks and the editor shows it verbatim.
  putStressScenarios: (project: string, scenarios: StressScenario[]) =>
    client.put(`/projects/${encodeURIComponent(project)}/stress_scenarios`,
      { scenarios }).then(r => r.data as { scenarios: StressScenario[] }),
  // P19: the EH template a project was created from (204 → null).
  getEhTemplate: (project: string, opts?: { quiet?: boolean }) =>
    client.get(`/projects/${encodeURIComponent(project)}/eh_template`,
      opts?.quiet ? { skipErrorToast: true } : undefined)
      .then(r => (r.status === 204 ? null : r.data as EhTemplateMeta)),
  getStressProfilePacks: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/stress_profile_packs`)
      .then(r => r.data as { packs: StressProfilePack[] }),
  // Process view (ticket 04): products and process units; both lists empty on a network with neither.
  getProcessView: () => client.get<ProcessView>('/results/process_view').then(r => r.data),
  // Grid risk to production (ticket 13): the open project's grid risks in t/yr and EUR/yr.
  getGridRiskProduction: () =>
    client.get<GridRiskProduction>('/results/grid_risk_production', { skipErrorToast: true }).then(r => r.data),
  getLostLoad: (range?: TSRange) => client.get<{
    index: string[]; columns: string[]; data: number[][];
    // null when the capture lacks them, or VoLL was not in the solve; a
    // captured 0 is 0. VoLL is null when neither captured nor derivable.
    total_mwh: number | null; total_cost_eur: number | null;
    voll_eur_per_mwh: number | null;
    // UX overhaul S2b: whether VoLL was in the solve (solve-time settings,
    // not the draft). Absent on older backends.
    voll_applied?: boolean
    // Weighted loss-of-load hours, electrical buses, horizon scope (not the
    // sliced range). Absent on payloads from older backends.
    shed_hours?: { total: number; by_period: Record<string, number> };
    // Per-bus carrier ("AC" / "H2" / "heat" / …). Solver adds VOLL slacks on
    // every bus, so lost load is captured for ALL energy carriers; this map
    // lets the frontend split the total per carrier.
    bus_carriers?: Record<string, string>
    // Multi-period: parallel array of period years for each `index` entry.
    periods?: number[]
    // Present on ranged requests (routers/results.py::_serve_ts /
    // _ts_payload) — see the matching field on `TSPayload` in
    // pages/results/shared.tsx for the full contract. Not re-exported from
    // there (api/ doesn't depend on pages/) so the shape is inlined; keep it
    // in sync if `TSPayload.range` ever changes.
    range?: { from: number; to: number; total: number; complete: boolean; capped: boolean }
  }>('/results/lost_load', tsParams(undefined, range)).then(r =>
    // null = no lost load to show: not solved (204), or solved without VoLL
    // (S2b `voll_applied: false`, whose totals are null, never 0). Inside a
    // results tab — which needs a solve — null therefore means not modelled.
    r.status === 204 || r.data?.voll_applied === false ? null : r.data),
  // Transmission-losses summary. `enabled=false` ⇒ the solve didn't model
  // losses, in which case totals/peak are 0 (intentional: the LoadFlow tab
  // renders "0 MWh" instead of a not-solved placeholder). For source='ac_pf',
  // losses are computed post-hoc from p0+p1 (real losses) — meaningful even
  // when transmission_losses was off during Stage 1.
  getLosses: (source?: ResultSource) => client.get<{
    enabled: boolean
    // null when the AC power flow solved no snapshot.
    total_mwh: number | null
    peak_mw: number | null
    total_demand_mwh: number | null
    loss_pct_of_demand: number | null
    // AC PF only: the figures cover the solved snapshots. `left_out` names at most 50 of the others.
    hours?: { total: number; solved: number; left_out: Array<{ snapshot: string | null; period: number | string | null }> } | null
    by_branch: Array<{ component: string; name: string; loss_mwh: number; peak_mw: number; share_pct: number }>
  }>('/results/losses', tsParams(source)).then(r => r.status === 204 ? null : r.data),
  // Stage 2 (AC PF) status. `available=false` when no AC PF has run since
  // the last solve — the frontend hides the result-source toggle in that
  // case. When available, the convergence map drives per-snapshot UI
  // (badges in the picker, banner on the canvas for non-converged hours).
  getAcPfStatus: () => client.get<{
    available: boolean
    // Why the last flow gave no result; absent when it did not fail.
    failed?: string
    // `failed` names no cause: the log does.
    failed_internally?: boolean
    slack_bus_used?: string | null
    stripped_voll_slacks?: string[]
    // Shifting transformers that made lpf() seed the flow (DGS-SEED-1); empty = flat start.
    seeded_by?: string[]
    // What the flow did that the optimisation did not; null for a flow run before these notes existed.
    notes?: AcPfNotes | null
  } & LoadPfStatus & {
    // Legacy `{iso: bool}` dict — ambiguous on multi-period (same iso under
    // different periods collapses). Kept for backward compatibility.
    // `null` = PyPSA did not report convergence for that snapshot (AA-12).
    converged_per_snapshot?: Record<string, boolean | null>
    // Period-aware list — preferred. Each entry carries the original tuple
    // info so the frontend can match snapshot+period unambiguously.
    // `ok: null` is unknown: neither converged nor failed.
    converged_list?: AcPfConvergenceRow[]
    // null while any snapshot's convergence is unknown.
    converged_count?: number | null
    // Display only: snapshots known to have converged ("k / n · u unknown").
    known_converged_count?: number
    unknown_count?: number
    total_snapshots?: number
  }>('/results/ac_pf/status').then(r => r.status === 204 ? null : r.data),
  // Per-asset economics: revenue, fixed/variable cost, net profit, LCOE/LCOS.
  // Computed at the asset level so users can compare profitability across
  // individual generators / storage units / stores. The `by_period` arrays
  // are populated only on multi-period runs (empty list otherwise) — flat
  // single-period horizons collapse to the row's top-level totals.
  getAssetEconomics: () =>
    client.get<AssetEconomicsPayload>('/results/asset_economics')
      .then(r => r.status === 204 ? null : r.data),
}

// ── Asset economics types ──────────────────────────────────────────────
//
// `fixed_cost_eur` / `fom_cost_eur` / `net_profit_eur` / `lcoe_eur_per_mwh` /
// `lcos_eur_per_mwh` are `number | null` on EVERY row and every `by_period`
// entry. `null` means the backend's capital-cost resolver raised and the
// figure could not be computed — it is NOT a zero and must never be coalesced
// into one (`?? 0` here is the bug this nullability exists to prevent).
// `AssetEconomicsPayload.capital_costs_available` is the matching summary
// flag; see its comment below.
//
// On an integer (MIP) solve the bus prices are not prices: every figure priced
// at them (revenue, charge cost, net profit, LCOS / link LCOE, spreads and
// average prices) is also `null`, and `AssetEconomicsPayload.price_limit`
// says so ("mip_duals_not_marginal").
export interface GeneratorEconomicsRow {
  name: string
  bus: string
  carrier: string
  p_nom_opt_mw: number
  energy_mwh: number
  capacity_factor: number | null
  revenue_eur: number | null
  vom_cost_eur: number
  fixed_cost_eur: number | null       // (capital_cost + fom_cost) × p_nom_opt × years — the LP's fixed-cost term
  fom_cost_eur: number | null         // fom_cost × p_nom_opt × years — the FOM share OF fixed_cost_eur
  net_profit_eur: number | null       // revenue − fixed − vom
  lcoe_eur_per_mwh: number | null
  avg_price_eur_per_mwh: number | null
  by_period: Array<{
    period: number | string
    energy_mwh: number
    revenue_eur: number | null
    fixed_cost_eur: number | null
    fom_cost_eur: number | null
    vom_cost_eur: number
    net_profit_eur: number | null
    lcoe_eur_per_mwh: number | null
    avg_price_eur_per_mwh: number | null
  }>
}
export interface StorageUnitEconomicsRow {
  name: string
  bus: string
  carrier: string
  p_nom_opt_mw: number
  max_hours: number
  energy_capacity_mwh: number
  round_trip_efficiency: number | null
  discharge_mwh: number
  charge_mwh: number
  discharge_revenue_eur: number | null
  charge_cost_eur: number | null
  vom_cost_eur: number
  wear_cost_eur?: number              // cells' wear the sizing charged by use; absent from an older backend
  fixed_cost_eur: number | null
  fom_cost_eur: number | null
  net_profit_eur: number | null       // discharge_revenue − charge_cost − vom − wear − fixed
  lcos_eur_per_mwh: number | null
  spread_eur_per_mwh: number | null
  avg_discharge_price_eur_per_mwh: number | null
  avg_charge_price_eur_per_mwh: number | null
  by_period: Array<{
    period: number | string
    discharge_mwh: number
    charge_mwh: number
    discharge_revenue_eur: number | null
    charge_cost_eur: number | null
    fixed_cost_eur: number | null
    fom_cost_eur: number | null
    vom_cost_eur: number
    wear_cost_eur?: number
    net_profit_eur: number | null
    lcos_eur_per_mwh: number | null
    spread_eur_per_mwh: number | null
  }>
}
export interface StoreEconomicsRow {
  name: string
  bus: string
  carrier: string
  e_nom_opt_mwh: number
  discharge_mwh: number
  charge_mwh: number
  discharge_revenue_eur: number | null
  charge_cost_eur: number | null
  vom_cost_eur: number
  fixed_cost_eur: number | null
  fom_cost_eur: number | null
  net_profit_eur: number | null
  lcos_eur_per_mwh: number | null
  spread_eur_per_mwh: number | null
  avg_discharge_price_eur_per_mwh: number | null
  avg_charge_price_eur_per_mwh: number | null
  by_period: StorageUnitEconomicsRow['by_period']
}
// Converters — electrolysers, heat pumps, P2X. A Link BUYS at bus0 and SELLS
// at bus1, so it carries both a gross revenue and the cost of the energy it
// consumed. `revenue_eur` is already NET of that input; `gross_revenue_eur`
// and `input_cost_eur` are the halves, so the table can show the same
// two-sided layout it uses for storage.
export interface LinkEconomicsRow {
  name: string
  bus: string                  // bus0 — where the Link buys
  bus1: string                 // where it delivers
  carrier: string
  efficiency: number | null
  p_nom_opt_mw: number
  energy_mwh: number           // OUTPUT at bus1, not input
  input_energy_mwh: number
  capacity_factor: number | null   // measured on the input, which p_nom bounds
  revenue_eur: number | null          // gross_revenue − input_cost
  gross_revenue_eur: number | null
  input_cost_eur: number | null
  vom_cost_eur: number
  fixed_cost_eur: number | null
  fom_cost_eur: number | null
  net_profit_eur: number | null       // revenue − fixed − vom
  lcoe_eur_per_mwh: number | null  // ALL-IN per MWh of output; matches /results/lcoh
  avg_price_eur_per_mwh: number | null
  by_period: Array<{
    period: number | string
    energy_mwh: number
    revenue_eur: number | null
    gross_revenue_eur: number | null
    input_cost_eur: number | null
    fixed_cost_eur: number | null
    fom_cost_eur: number | null
    vom_cost_eur: number
    net_profit_eur: number | null
    lcoe_eur_per_mwh: number | null
    avg_price_eur_per_mwh: number | null
  }>
}
export interface AssetEconomicsPayload {
  currency: string
  is_multi_period: boolean
  // False when the backend's capital-cost resolver raised. Every
  // capital-cost-derived field in every row is then `null` rather than 0.0.
  // Optional because a response cached from a backend older than this field
  // has no opinion; read it as `!== false`, never as `=== true`.
  capital_costs_available?: boolean
  periods: Array<number | string>
  generators: GeneratorEconomicsRow[]
  storage_units: StorageUnitEconomicsRow[]
  stores: StoreEconomicsRow[]
  links: LinkEconomicsRow[]
  /** "mip_duals_not_marginal" when every price-based figure is null because
   *  the solve was an integer one. Absent on an LP. */
  price_limit?: string
  /** Framing the surfaces must show beside the numbers, e.g. the
   *  zero-profit-by-construction note for an interior optimum. Absent or
   *  empty when there is nothing to say. */
  reading_notes?: string[]
}

/** Shown when the server ends a live stream; the run itself is not affected. */
export const LIVE_LOG_ENDED =
  'The live log stopped here. The run itself may still be going on. Reload the page to see where it stands.'

export function createLogStream(
  onMessage: (line: string) => void,
  onDone: (data: Record<string,unknown>) => void,
  onError?: (reason: string) => void,
  onClosed?: () => void,
): () => void {
  const es = new EventSource('/api/simulation/log_stream')
  let doneReceived = false
  let lastEventAt = Date.now()
  // EventSource fires `error` for any transient disconnect — browser sleep,
  // brief network blip, server hiccup. Closing on the first error (the old
  // behaviour) silently stranded the UI in "running" forever. Now: only
  // declare failure if no event has arrived for STALE_MS AND we never got a
  // `done` event. Otherwise let the browser's built-in auto-reconnect work.
  const STALE_MS = 30_000

  es.onmessage = (e) => { lastEventAt = Date.now(); onMessage(e.data) }
  es.addEventListener('done', (e) => {
    doneReceived = true
    lastEventAt = Date.now()
    try { onDone(JSON.parse((e as MessageEvent).data)) } catch { onDone({}) }
    es.close()
  })
  // The server ended the stream itself: no outcome, and no reconnect.
  let closed = false
  es.addEventListener('closed', () => {
    closed = true
    es.close()
    onClosed?.()
  })
  es.onerror = () => {
    if (closed) return
    if (doneReceived) {
      es.close()
      return
    }
    if (es.readyState === EventSource.CLOSED) {
      onError?.('Log stream lost before solve completed')
      return
    }
    // STALE_MS elapsed with no event. Before declaring the solve dead,
    // verify with /status — long native-code phases (HiGHS solving, AC PF
    // iteration) emit NO log lines and look identical to a hung backend
    // over SSE. Only flip to "failed" if the backend agrees the solve is
    // over. Otherwise reset the stale timer and let EventSource keep
    // auto-reconnecting.
    if (Date.now() - lastEventAt > STALE_MS) {
      simulationApi.getStatus()
        .then(s => {
          if (closed) return
          if (!s.running) {
            es.close()
            onError?.(`Log stream silent for ${Math.round((Date.now() - lastEventAt) / 1000)}s — solve is no longer running`)
          } else {
            lastEventAt = Date.now()
          }
        })
        .catch(() => {
          if (closed) return
          es.close()
          onError?.('Log stream silent and /status unreachable — connection lost')
        })
    }
  }
  return () => es.close()
}


export interface CommonCauseGroup { name: string; kind: string; members: string[]; beta: number }
export interface CommonCausePayload {
  version: number
  groups: CommonCauseGroup[]
  kinds: string[]
  max_groups: number
  candidates: { name: string; why: string | null }[]
  // Members renamed or deleted since the save, by group name.
  unknown_members: Record<string, string[]>
  saved: boolean
}

export interface MaintenanceWindow { component: string; start_h: number; end_h: number }
export interface MaintenancePayload {
  version: number
  windows: MaintenanceWindow[]
  // Components renamed or deleted since the save.
  unknown_components: string[]
  candidates: { name: string; why: string | null }[]
  max_windows: number
  max_per_component: number
  horizon_h: number
  hours_of: string
  saved: boolean
  /** What the reliability simulation does with the windows, where it cannot simply place them on dates (E4-10). */
  simulation_note?: string
  /** Set when the simulation cannot run with these windows; the note says why. */
  simulation_refused?: boolean
}
