import type { ReserveDirection, ReserveKind } from './reserves'

export interface Bus {
  name: string; v_nom: number; carrier: string; x: number; y: number
  country: string; unit: string; control: string; sub_network: string
  /** What the last solve found (absent before one); `control` and `sub_network` stay as typed. */
  control_solved?: string | null
  sub_network_solved?: string | null
  // Energy Hub tags (P14, custom columns — absent until first set).
  eh_poc?: boolean | null
  eh_critical?: boolean | null
  eh_sk_mva?: number | null
  eh_ibr_mva?: number | null
}
export interface Carrier {
  name: string; co2_emissions: number; color: string; nice_name: string; unit: string
}
/** M5c: a shunt to ground at a bus (`n.shunt_impedances`), read only by the AC power flow. */
export interface ShuntImpedance {
  name: string; bus: string; g: number; b: number
}
export interface Line {
  // Adequacy occurrence attributes (custom GUI columns, spec §5.4).
  // null/NaN = unset → per-carrier library default at analysis time.
  // S1c-2: the investment typed per MVA and km (GUI columns); the cost columns
  // are derived from it times the length.
  inv_per_km_overnight?: number | null
  inv_per_km_fom_share?: number | null
  outage_rate_value?: number | null
  outage_rate_basis?: 'FOR' | 'EFORd' | null
  mttr_hours?: number | null
  name: string; bus0: string; bus1: string; length: number; r: number; x: number
  /** Optimised capacity after a solve (sent by the API with every static column; absent before any solve). */
  s_nom_opt?: number
  b: number; s_nom: number; s_nom_extendable: boolean; s_nom_min: number
  s_nom_max: number | null; capital_cost: number; fom_cost: number
  overnight_cost: number | null
  // Per-asset discount rate. null ⇒ fall back to solver config's global
  // rate at solve time (PyPSA needs a finite value when overnight_cost is set).
  discount_rate: number | null
  carrier: string
  // PyPSA vintage attributes — same shape as Generator / Link / Storage.
  // Default build_year=0 ("exists from the start"); null lifetime ⇒ infinite.
  // Surfaced so multi-period validators have the same set of knobs across
  // every component class.
  build_year: number
  lifetime: number | null
}
export interface Link {
  // Energy Hub role (P14, custom column — absent until first set).
  eh_role?: string | null
  // Adequacy occurrence attributes (custom GUI columns, spec §5.4).
  // null/NaN = unset → per-carrier library default at analysis time.
  outage_rate_value?: number | null
  outage_rate_basis?: 'FOR' | 'EFORd' | null
  mttr_hours?: number | null
  name: string; bus0: string; bus1: string; carrier: string; efficiency: number
  /** km. PyPSA's default is 0 ("not measured"); plan M2 derives it from the map like a line's. */
  length: number
  /** Third port (CHP heat output, …). PyPSA's default for an unused port is ''. */
  bus2?: string
  bus3?: string
  /** Per-port efficiencies (`p_i = -p0 × efficiency_i`); PyPSA's default is 1. */
  efficiency2?: number
  efficiency3?: number
  p_nom_opt?: number
  p_nom: number; p_nom_extendable: boolean; p_nom_min: number; p_nom_max: number | null
  p_min_pu: number; p_max_pu: number
  marginal_cost: number; capital_cost: number; fom_cost: number
  overnight_cost: number | null
  discount_rate: number | null
  build_year: number; lifetime: number | null
  /** Links with the same text are one cable or transformer. */
  physical_connection?: string | null
}
export interface Generator {
  // Adequacy occurrence attributes (custom GUI columns, spec §5.4).
  // null/NaN = unset → per-carrier library default at analysis time.
  outage_rate_value?: number | null
  outage_rate_basis?: 'FOR' | 'EFORd' | null
  mttr_hours?: number | null
  // Phase 12h, Generator only: "the availability I gave this asset already
  // includes forced outages". Set, the outage rate is not applied on top of
  // it — by either adequacy engine or by the reserve margin.
  p_max_pu_includes_outages?: boolean | null
  name: string; bus: string; carrier: string; p_nom: number; p_nom_extendable: boolean
  p_nom_min: number; p_nom_max: number | null; p_min_pu: number; p_max_pu: number
  p_nom_opt?: number
  // PyPSA AC control mode. Consumed by n.pf() in Stage 2; defaults to 'PQ'.
  control: 'PQ' | 'PV' | 'Slack'
  /** What the last solve found; `control` stays as typed. */
  control_solved?: string | null
  marginal_cost: number; capital_cost: number; fom_cost: number
  overnight_cost: number | null
  discount_rate: number | null
  // Custom non-PyPSA-native attribute. Solver-time extra_functionality adds
  // a Σ curtailment_cost × (p_max_pu × p_nom_opt − p) term to the LP objective
  // when this is > 0. Renewable-only in the UI but stored on every generator.
  curtailment_cost: number
  efficiency: number; committable: boolean
  ramp_limit_up: number | null; ramp_limit_down: number | null
  start_up_cost: number; shut_down_cost: number; min_up_time: number; min_down_time: number
  // PyPSA's e_sum_min / e_sum_max: per-generator annual energy floor/ceiling
  // (MWh). Default sentinels are -Infinity / +Infinity ("unbounded"); the
  // backend serialises those as null after `_clean`. Frontend treats null
  // the same as "no bound" and renders an empty field.
  e_sum_min: number | null
  e_sum_max: number | null
  build_year: number; lifetime: number | null; unit: string
}
export interface StorageUnit {
  // Adequacy occurrence attributes (custom GUI columns, spec §5.4).
  // null/NaN = unset → per-carrier library default at analysis time.
  outage_rate_value?: number | null
  outage_rate_basis?: 'FOR' | 'EFORd' | null
  mttr_hours?: number | null
  name: string; bus: string; carrier: string; p_nom: number; p_nom_extendable: boolean
  p_nom_min: number; p_nom_max: number | null
  p_nom_opt?: number
  max_hours: number; efficiency_store: number; efficiency_dispatch: number
  standing_loss: number; cyclic_state_of_charge: boolean; state_of_charge_initial: number
  // Exogenous energy input to the SoC equation (MW). Constant here; the
  // time-varying override lives in `storage_units_t.inflow` via the
  // /timeseries upload path. Required for hydro reservoirs.
  inflow: number
  capital_cost: number; marginal_cost: number; fom_cost: number
  overnight_cost: number | null
  discount_rate: number | null
  build_year: number
  lifetime: number | null
  /** Battery role (DC chain 04): '' unset, load_side, generation_side or both. */
  eh_bess_role?: string
}
export interface Store {
  // Adequacy occurrence attributes (custom GUI columns, spec §5.4).
  // null/NaN = unset → per-carrier library default at analysis time.
  outage_rate_value?: number | null
  outage_rate_basis?: 'FOR' | 'EFORd' | null
  mttr_hours?: number | null
  name: string; bus: string; carrier: string; e_nom: number; e_nom_extendable: boolean
  e_nom_min: number; e_nom_max: number | null
  e_nom_opt?: number
  e_min_pu: number; e_max_pu: number; e_initial: number; e_cyclic: boolean
  capital_cost: number; marginal_cost: number; fom_cost: number
  overnight_cost: number | null
  discount_rate: number | null
  standing_loss: number
  // Used by PyPSA's multi-investment-period planning to gate when the store
  // becomes available (build_year) and when it's retired (build_year +
  // lifetime). Defaults: build_year=0, lifetime=∞ (serialised as null).
  build_year: number
  lifetime: number | null
}
export interface Load {
  name: string; bus: string; carrier: string; p_set: number; q_set: number; sign: number
  load_pf?: number | null
  // Read-only, from `_serialize_component`: the largest-magnitude value of
  // `loads_t.p_set[name]` when the load has a profile, else the static p_set,
  // else null. The Bus card's "Peak load" row reads it (bug 4).
  p_set_peak?: number | null
  /** Critical wherever it is connected (custom column, absent until first set). */
  eh_critical?: boolean | null
}
export interface Transformer {
  name: string; bus0: string; bus1: string; type: string; s_nom: number
  r: number; x: number; tap_ratio: number; tap_side: number; phase_shift: number
  s_nom_extendable: boolean; s_nom_min: number; s_nom_max: number | null
  s_nom_opt?: number
  capital_cost: number; fom_cost: number
  overnight_cost: number | null
  discount_rate: number | null
  // Derived from the connected buses on the read path (PyPSA stores voltage
  // on the Bus, not the Transformer). Sent on create/update as the user's
  // declared step, then validated server-side against the buses' v_nom.
  v_nom_0?: number | null
  v_nom_1?: number | null
  // PyPSA vintage attributes — same shape as Generator / Link / Storage.
  // Default build_year=0 ("exists from the start"); null lifetime ⇒ infinite.
  build_year: number
  lifetime: number | null
}

export interface TransformerType {
  label: string
  v_nom_0: number
  v_nom_1: number
  s_nom: number
  x: number
}
export interface SnapshotInfo {
  count: number; snapshots: string[]
  // Rows of `df_to_json(n.snapshot_weightings)`. Flat networks carry a
  // `snapshot` ISO string; MultiIndex networks carry `period` (number) +
  // `timestep` (ISO string) instead — hence the mixed value type.
  weightings: Record<string, number | string>[]
  // Present only when n.snapshots is a MultiIndex (multi-period planning).
  // Parallel to `snapshots`: periods[i] is the investment period that
  // snapshots[i]'s timestep belongs to.
  periods?: Array<number | string>
  // Min start / max end datetime across all flat uploaded time-series
  // (_user_ts). null when nothing flat has been uploaded. The Model Horizon
  // page uses this to default the snapshot range to the uploaded data.
  /** On a weekly or monthly axis, whether each step still weighs its real
   *  hours; null/absent on a fixed step, where the frequency says it. */
  calendar_weights_default?: boolean | null
  /** The last hour a flat weekly or monthly axis covers (its last label opens
   *  a whole step); null/absent on any other axis. */
  calendar_end?: string | null
  ts_start?: string | null
  ts_end?: string | null
  // True when a flat uploaded profile spans all 12 months of one year at
  // hourly resolution — gates the representative-week sampler.
  can_sample_weeks?: boolean
  /** Why sampling is unavailable: `not_supported_for_freq` on a sub-hourly axis,
   *  otherwise the backend's reason text; null when sampling is available. */
  sample_weeks_reason?: string | null
  // Snapshot resolution as a pandas offset alias ("h", "3h", "D"), measured
  // from the FIRST investment period on MultiIndex networks. null when the
  // backend could not infer one. The Resolution stat card renders this —
  // it used to render the page's own form state, which was never seeded
  // from the network.
  freq?: string | null
}
export interface NetworkMeta {
  name: string; snapshot_count: number; bus_count: number
  /** The project the backend is bound to (`null` for an unbound draft) —
   *  the A2 mismatch check compares it with `currentProject`. */
  loaded_project?: string | null
}
/** One normal-and-emergency event (`models/schemas.py` ContingencyScenarioSchema). `outaged` unset: the kind's
 *  builder picks the assets; a common-cause event names its `group` and may take f and D from its rates. */
export interface ContingencyScenario {
  kind: 'grid_loss' | 'unit_trip' | 'fuel_interruption' | 'common_cause'
  frequency_per_year?: number | null
  duration_h?: number | null
  name?: string | null
  outaged?: [string, string][] | null
  group?: string | null
}

export interface SolverConfig {
  /** Read-only: the commercial block's `If-Match` token (SC-UX 06d). */
  commercial_revision?: string
  solver_name: string; mode: string; transmission_losses: boolean
  multi_investment_periods: boolean; solver_options: Record<string, unknown>
  extra_functionality_code: string
  // Modelling assumptions — applied transiently during solve. Backend
  // restores originals after. Safe defaults reproduce pre-feature behaviour.
  discount_rate: number              // 0..1 (7% = 0.07)
  // Expected inflation rate (decimal). Combined with discount_rate via the
  // Fisher relation real = (1+nom)/(1+infl) − 1 to derive the real rate of
  // the annuity and of the cross-period PV factor. Default 0.0: real ≡ nominal.
  inflation_rate: number             // 0..1 (2% = 0.02)
  /** 'nominal': a project from before REAL-RATE-1 whose annuities leave the inflation out. */
  annuity_rate_basis?: 'real' | 'nominal'
  default_lifetime: number           // years; fallback when asset.lifetime is empty
  co2_price: number                  // €/tCO2 — added to fossil marginal_cost
  // Per-investment-period override of the scalar co2_price. Keyed by period
  // year (string). When non-empty AND the network is multi-period, each
  // snapshot uses the period's price; periods missing from the dict fall
  // back to the scalar `co2_price`. Ignored on flat (single-period) networks.
  co2_price_per_period?: Record<string, number>
  // Pay the CO₂ price for removed CO₂ too (CO2-REMOVAL-1). Missing or false: it earns nothing.
  co2_price_pays_removal?: boolean
  // The CO₂ limit goal (DC review 02, `services/solver/co2_cap.py`): t CO₂ per
  // year, one cap row per investment period. null = off; 0 = no emissions.
  co2_limit_t_per_yr?: number | null
  voll: number                       // €/MWh — when > 0, slack gens per bus
  // Reliability target (adequacy spec §5.1): unserved electrical energy cap
  // in parts per ten thousand (‱) of period demand; null = off.
  ens_cap_permyriad?: number | null
  // Per-zone ceiling as a multiple of the target (zone = bus country).
  ens_zone_cap_multiple?: number | null
  // The reliability goal (W3b-R, `GET /projects/{name}/flow/reliability_goal`
  // resolves it): allowed shortfall in h/yr, MC draws (integer 1–2000) and
  // the site type. null = not set (the template's or the study's default).
  target_lole_h?: number | null
  mc_draws?: number | null
  site_archetype?: 'strong_grid' | 'weak_flexible' | 'off_grid' | null
  // Firm-capacity (planning reserve margin) standard, Phase 8 §1: a FRACTION
  // (0.15 = 15%) of each active period's peak that derated firm capacity must
  // cover; null = off. Schema bounds are ge=0, le=5.
  reserve_margin?: number | null
  /** homer-parity 01a: share of the electricity used on site (load plus converter draw) from renewables, 0–1; null = off. */
  /** Island limits in the optimisation (the hub solve reads island_config.json); off when absent. */
  island_constraints?: boolean
  min_renewable_fraction?: number | null
  /** Minimum hourly-matched carbon-free energy share (DC chain 24), a fraction; null/0 = off. */
  min_cfe_share?: number | null
  /** homer-parity 01b operating reserve shares (0–1), null or 0 off. */
  reserve_share_load?: number | null
  reserve_share_pv?: number | null
  reserve_share_wind?: number | null
  /** Reserve products (DC chain 23): the fast product's share of the operating reserve; null/0 = off. */
  reserve_fast_share?: number | null
  /** Fast reserve response time in seconds; null = 10. */
  reserve_fast_response_s?: number | null
  /** Minutes a battery sustains its fast reserve; null = 10. */
  reserve_fast_duration_min?: number | null
  /** Spinning reserve response time in minutes (caps a unit at its ramp); null = 10. */
  reserve_spinning_response_min?: number | null
  /** Minutes a battery sustains its spinning reserve; null = 60. */
  reserve_spinning_duration_min?: number | null
  /** Cover the loss of a unit (DC chain 22, `services/solver/scuc.py`): off by default. */
  scuc?: boolean
  /** Generator, StorageUnit or Link names whose loss is covered; empty = every on/off unit, battery and grid import. */
  scuc_contingencies?: string[]
  /** Minutes the rest of the fleet has to make up the loss; null = 10. */
  scuc_response_min?: number | null
  /** Normal and emergency events (DC chain 26, `services/solver/contingency_dispatch.py`); empty = normal operation only. */
  contingency_scenarios?: ContingencyScenario[]
  // Demand-response tier (spec §4.4): voluntary, volume-capped, opt-in.
  dsr_price_eur_per_mwh?: number
  dsr_share_of_load?: number
  dsr_buses?: string[]
  // BACKEND-ONLY: no frontend reader writes or reads this field any more
  // (the Model Horizon page's period list is authoritative and lives on the
  // network via GET/POST /api/network/investment_periods instead). Still
  // consumed transiently by `solver/assumptions.py`'s
  // `_apply_modelling_assumptions`, block "4) Investment periods", as a
  // cfg-only, solve-time-only override that is snapshotted and restored on
  // exit. Do not wire a control back to it — route new UI through the network
  // endpoints.
  //
  // Named by FUNCTION, not by line. This used to read `solver_service.py
  // (~:4329)`; the backend decomposition moved the block out and left
  // solver_service.py 1,490 lines long, so the citation pointed at nothing
  // for as long as it took someone to check.
  investment_periods: number[]       // list of years; honoured iff multi_investment_periods
  // Per-investment-period load multiplier, keyed by period year (string).
  // 1.0 = unchanged; 1.05 = +5% load growth. Applied transiently at solve
  // time (multi-period only). Absent/missing key ⇒ treated as 1.0.
  load_scalers?: Record<string, number>
  // Per-carrier per-period load multiplier. Outer key = canonical carrier
  // bucket ('electrical' / 'hydrogen' / 'heat' / passthrough), inner key =
  // period year (str), value = multiplier. Overrides `load_scalers` (which
  // remains as a legacy all-carriers fallback) for the same period.
  load_scalers_by_carrier?: Record<string, Record<string, number>>
  // Load growth, % per year per carrier (homer-parity 04a), compounded from
  // `load_growth_base_year`. The server derives the `load_scalers_by_carrier`
  // entries the user did not type and names them in `load_scalers_derived`.
  load_growth_pct_per_year?: Record<string, number>
  load_growth_base_year?: number | null
  load_scalers_derived?: Record<string, string[]>
  // When true, the LP overwrites ipw.objective per period with
  // (1 + discount_rate)^-(P - ref_year) × years[P] at solve time. Stops
  // the LP from front-loading every CAPEX dollar into the first period.
  auto_discount_periods?: boolean
  // Per-investment-period upper bound on overnight CAPEX in EUR.
  // Constraint: Σ overnight_cost × Δp_nom ≤ budget[P] for assets with
  // build_year=P. Missing/zero entries are unconstrained.
  capex_budget_per_period?: Record<string, number>
  // N-1 SCLOPF. When sclopf=true and mode=='lopf', backend routes the solve
  // through PyPSA's optimize_security_constrained. The branch_outages list
  // is composed from include-all flags + voltage threshold + explicit picks.
  sclopf: boolean
  sclopf_include_all_lines: boolean
  sclopf_include_all_transformers: boolean
  sclopf_voltage_threshold_kv: number
  sclopf_extra_lines: string[]
  sclopf_extra_transformers: string[]
  // Contingency scope when SCLOPF runs under the myopic-foresight strategy.
  //  • "horizon"        — every snapshot in each myopic iteration (current
  //                       hourly + future-period representative when limited
  //                       foresight is on) is contingency-constrained.
  //  • "current_period" — only current-period hourly snapshots get the
  //                       contingency constraints. Future-period tail is
  //                       dropped from each iteration's LP. Cheaper, but
  //                       limited foresight becomes a no-op for SCLOPF iters.
  // Ignored when solve_strategy != "myopic" (the full-horizon SCLOPF path
  // has only one snapshot window anyway).
  sclopf_scope?: 'horizon' | 'current_period'
  // Stage 2 — post-solve AC Power Flow. When run_ac_pf_after_lopf is true,
  // the solver auto-chains an AC PF run with dispatch fixed from the LP
  // solution. Standalone trigger lives at POST /api/simulation/run_ac_pf.
  // ac_pf_slack_bus="" ⇒ the generator marked Slack, or else the first in service.
  run_ac_pf_after_lopf: boolean
  ac_pf_slack_bus: string
  ac_pf_x_tol: number
  // Solver presolve toggle. Default ON for all solvers — disable only when
  // debugging infeasibility (presolve typically masks the originating row).
  presolve_enabled: boolean
  // Numerical-conditioning multiplier on the LP objective.
  // The optimal solution is invariant to this scaling (linear-program
  // invariant: scaling the objective by a positive constant doesn't move
  // the argmin). The solver sees coefficients × scale; reported n.objective
  // and LP duals are divided back by scale post-solve so user-facing €
  // stays unchanged. Useful when cost coefficients span many orders of
  // magnitude (e.g. annualised CAPEX vs marginal_cost) and the solver
  // reports numerical-conditioning warnings. Default 1.0 = identity.
  user_objective_scale: number
  // When true, the solver auto-picks the objective scale from the model's
  // cost-coefficient spread, overriding user_objective_scale. Engages only for
  // ill-conditioned models; a no-op otherwise. Default false.
  auto_objective_scale: boolean
  // Solve strategy. 'full' = single LP over all snapshots (default).
  // 'rolling' = PyPSA optimize_with_rolling_horizon, splitting into
  // `rolling_horizon`-sized chunks with `rolling_overlap` SoC carry —
  // operational only, validation forbids combining with multi-period.
  // 'myopic' = solve each investment period sequentially. Pure myopic
  // (Phase 1) when lf_aggregate_future=false; limited-foresight (Phase 2)
  // when lf_aggregate_future=true — each iteration also sees aggregated
  // representative weeks for every future period.
  solve_strategy: 'full' | 'rolling' | 'myopic'
  // Limited-foresight (Phase 2). Off by default — pure myopic is the safe
  // baseline. When on, every iteration of the myopic loop also sees k
  // representative blocks (each lf_period_length_h hours long) per future
  // period, clustered via tsam.
  lf_aggregate_future: boolean
  lf_k_periods: number
  lf_period_length_h: number
  lf_cluster_method: string
  lf_include_extreme: boolean
  rolling_horizon: number
  rolling_overlap: number
  // MIP knobs. Only consumed when committable=True on at least one
  // generator (the LP becomes a MILP). mip_gap = 0.01 = 1 % rel. tolerance,
  // a sensible default for UC. mip_time_limit_s = 0 disables the cap.
  mip_gap: number
  /** Somebody set the gap: an untouched one is 0.01 % for a plan with process units. */
  mip_gap_chosen?: boolean
  /** How process units are planned: 'auto' = with real starts and stops, and without them only where no such plan is
   *  found in time; 'relaxed' = without them, by the method that suits the horizon; 'linearised' = always by that
   *  one, slow on a long horizon. */
  process_uc?: 'auto' | 'relaxed' | 'linearised' | 'binary'
  mip_time_limit_s: number
  // Edge Investment Case commercial layer (P1 WP1.3). Mirrors
  // backend/models/commercial.py `CommercialConfig`; null = no commercial layer.
  commercial?: CommercialConfig | null
}
/** A pinned Library item (backend `PriceSeriesRef`). */
export interface LibraryRef {
  id: string; version: number; hash: string; source: string
  vintage_year?: number | null; provider?: string | null
  /** LG-03: the semantic record bound to these numbers; keep it on round-trips. */
  semantics?: { version: number; hash: string } | null
}
export interface TariffPeriod {
  name: string; rate: number
  months?: number[]; weekdays?: number[]
  start_hour?: number | null; end_hour?: number | null
  /** Per-period tier rates on the item's thresholds (IC P2 WP2.1a-ii). */
  tier_rates?: number[] | null
}
export interface TariffTier { threshold: number; rate: number }
/** Range mode (`lookback_months`, optionally `cyclic_year`) or designated months
 *  (`months`, year-wide) — exactly one of the two (IC P2 WP2.1a-iii). */
export interface TariffRatchet {
  lookback_months?: number | null; share: number
  months?: number[] | null; cyclic_year?: boolean
}
export interface TariffItem {
  id: string
  kind: 'energy' | 'demand' | 'capacity' | 'fixed' | 'certificate' | 'tax_levy'
  unit: 'per_kwh' | 'per_kw_month' | 'per_kw_year' | 'per_month' | 'per_kva_year' | 'per_day'
  periods: TariffPeriod[]
  tiers?: TariffTier[] | null
  ratchet?: TariffRatchet | null
  settlement?: '15min' | '30min' | 'h'
  measured_on?: 'import' | 'export' | 'net' | 'peak_import'
  direction?: 'cost' | 'revenue'
}
export interface Tariff {
  id: string; name: string; jurisdiction: string
  /** ISO 4217; absent: the jurisdiction's (stated only when it differs or none is implied). */
  currency?: string | null
  dso_or_retailer?: string | null
  valid_from: string; valid_to?: string | null
  items: TariffItem[]
  pack_hash?: string | null
  // URDB fields a partial import could not map (P2 WP2.4b-i)
  unsupported_fields?: string[]
}
/** A pinned Library item version (IC P2 WP2.4a); `hash` is the item's canonical-JSON sha256. */
export interface LibraryItemRef {
  kind: 'tariff' | 'contract' | 'connection_agreement'
  id: string
  version: number
  hash: string
}

/** One field of a pinned Library item that differs in its latest version (SCU 05 L3). */
export interface UpdateChange {
  key: string; old: unknown; new: unknown; present_old: boolean; present_new: boolean
}
/** A pinned Library item with a later version, and what differs
 *  (`GET /simulation/commercial/library_updates`). */
export interface UpdateEntry {
  slot: 'tariff' | 'connection' | 'contract'
  contract_id: string | null
  pinned: LibraryItemRef
  latest: LibraryItemRef
  changes: UpdateChange[]
}
export interface ConnectionAgreement {
  kind: 'firm' | 'non_firm_static' | 'non_firm_dynamic' | 'fca'
  import_cap_mw: number
  export_cap_mw?: number | null
  envelope?: LibraryRef | null
  curtailment_hours_per_year?: number | null
  curtailment_compensation_eur_per_mwh?: number | null
  capacity_fee?: TariffItem | null
  /** The Library template this agreement was copied from (provenance only). */
  library_ref?: LibraryItemRef | null
  available_from: string
  group?: string | null
}
/** Fields every settled contract carries (IC P2 WP2.2). */
interface ContractBase {
  id: string
  base_year?: number | null
  library_ref?: LibraryItemRef | null
}
/** Mirrors backend `PpaContract` (IC P2 WP2.2a/b, WP2.2d `changes_dispatch`, IPP 01 share/settlement). */
export interface PpaContract extends ContractBase {
  type: 'ppa'
  kind: 'pay_as_produced' | 'baseload' | 'as_consumed_btm' | 'sleeved'
  price: number
  indexation_pct_per_year?: number
  volume_cap_mwh_per_year?: number | null
  floor?: number | null
  cap?: number | null
  tenor_years: number
  start_year?: number | null
  seller: string
  buyer: string
  asset_ids: string[]
  reference_price?: LibraryRef | null
  changes_dispatch?: boolean
  pricing?: 'fixed' | 'market_plus_premium'
  premium_eur_per_mwh?: number | null
  baseload_mw?: number | null
  sleeving_fee_eur_per_mwh?: number | null
  sleeving_party?: string | null
  /** IPP ticket 01: the share of the output the PPA covers, (0, 1]; baseload refuses ≠ 1. */
  share?: number
  /** `financial`: (price − ref) × share × gen, a fixed-price pay-as-produced PPA only. */
  settlement?: 'physical' | 'financial'
  /** The financial form's negative-price clause; null = the form's default (true). */
  suspend_on_negative_price?: boolean | null
}
export interface CfdContract extends ContractBase {
  type: 'cfd'
  strike: number
  reference_price?: LibraryRef | null
  tenor_years: number
  start_year?: number | null
  asset_ids: string[]
  generator_owner?: string | null
  counterparty?: string | null
  indexation_pct_per_year?: number
  reference?: 'interval' | 'monthly_capture'
  suspend_on_negative_price?: boolean
  /** IPP ticket 01: the share of the output the CfD covers, (0, 1]. */
  share?: number
}
export interface DrContract extends ContractBase {
  type: 'dr'
  availability_eur_per_mw_year: number
  activation_eur_per_mwh: number
  max_events?: number | null
  max_duration_h?: number | null
  notice_h?: number | null
  asset_ids?: string[]
  load_ids?: string[]
  counterparty?: string | null
  contracted_mw?: number | null
}
export interface LeaseContract extends ContractBase {
  type: 'lease'
  lessor: string
  lessee: string
  annual_payment: number
  tenor_years: number
  start_year?: number | null
  asset_ids: string[]
}
export interface EaasContract extends ContractBase {
  type: 'eaas'
  provider: string
  customer: string
  fee_eur_per_mwh?: number | null
  fee_eur_per_year?: number | null
  tenor_years: number
  start_year?: number | null
  asset_ids: string[]
}
export interface RetailContract extends ContractBase {
  type: 'retail'
  retailer: string
  customer: string
  tariff_id: string
  tenor_years: number
}
/** A settled contract (IC P2 WP2.2), discriminated by `type` (IC P3 WP3.0 types each variant). */
export type CommercialContract =
  | PpaContract | CfdContract | DrContract | LeaseContract | EaasContract | RetailContract

// ── Participants and value flows (IC P3 WP3.0; spec §7) ─────────────────────
export type ParticipantRole =
  | 'site_owner' | 'developer' | 'investor' | 'lender' | 'tax_equity' | 'dso' | 'tso'
  | 'retailer' | 'tenant' | 'landlord' | 'hub_member' | 'offtaker' | 'other'
export type ValueStreamKind =
  | 'energy_import' | 'energy_export' | 'network_capacity' | 'network_energy'
  | 'demand_charge' | 'retail_fixed' | 'ancillary' | 'dr_availability' | 'dr_activation'
  | 'ppa_settlement' | 'cfd_settlement' | 'certificates' | 'lease' | 'eaas_fee' | 'fuel'
  | 'fom' | 'vom' | 'capex' | 'incentive' | 'tax' | 'debt_service' | 'energy_wholesale'
  | 'lost_production' | 'other'
export interface Participant {
  id: string; name: string; role: ParticipantRole; currency?: string
}
export interface AllocationKey {
  basis: 'contracted_capacity' | 'peak_contribution' | 'energy' | 'fixed_shares'
  /** participant id → share, for fixed_shares (sum 1) */
  shares?: Record<string, number> | null
}
/** Item id wins over kind; one of the two is set. */
export interface TariffPayeeRule {
  kind?: TariffItem['kind'] | null; item_id?: string | null; payee: string
}
export interface AssetOwnership {
  asset_id: string
  component: 'Generator' | 'StorageUnit' | 'Store' | 'Link' | 'Line' | 'Transformer'
  /** Must be a participant. */
  owner: string
}
export interface HubMember { link: string; participant: string; contracted_mw?: number | null }
/** One stream's split across parties (the party board, K4): `bill`,
 *  `bill:<item_id>`, `connection` or `export_price`; shares sum to 1. */
export interface StreamSplit { stream: string; shares: Record<string, number> }
export interface ValueFlowConfig {
  template?: 'single_owner' | 'btm_ppa' | 'landlord_tenant' | 'dso_developer' | 'energy_hub'
    | 'data_centre' | 'c_and_i' | 'ipp' | 'e_mobility' | 'custom'
  template_version?: string | null
  built_digest?: string | null
  /** What the builder read (site assets, contracts, PoC); `template_stale` when they differ. */
  built_inputs_digest?: string | null
  participants?: Participant[]
  /** Default: retailer, dso, tso, market, tax_authority, capex_supplier, om_contractor. */
  externals?: string[]
  tariff_payees?: TariffPayeeRule[]
  asset_owners?: AssetOwnership[]
  hub_members?: HubMember[]
  allocation?: AllocationKey | null
  export_revenue_to?: 'site_party' | 'asset_owner'
  /** Who is paid the connection agreement's fees; null = "dso". */
  connection_fee_payee?: string | null
  splits?: StreamSplit[]
}
/**
 * GET/PUT /api/simulation/commercial/value_flows (IC P3 WP3.0). Send `digest` back as
 * If-Match (always). The stored value is raw: trust `value_flows`' shape only when
 * `status === 'ok'` (a hand-edited file can hold any JSON; the status is then
 * `value_flows_invalid`).
 */
export interface ValueFlowsState {
  value_flows: ValueFlowConfig | null
  digest: string
  status: 'ok' | 'not_set' | 'no_commercial_config' | 'value_flows_invalid'
  message?: string
}

export interface CommercialConfig {
  poc_link: string
  import_tariff_id?: string | null
  /** A Library tariff; PUT /solver_config resolves it into the inline import_tariff. */
  import_tariff_ref?: LibraryItemRef | null
  /** Contracts settled on the solved dispatch (IC P2 WP2.2). */
  contracts?: CommercialContract[]
  /** The grid's carbon-free share per snapshot, a Library series (IC P2 WP2.2-0). */
  grid_cfe_share_ref?: LibraryRef | null
  /** Who the site is in contract parties (IC P2 WP2.2c); default "site". */
  site_party?: string
  import_tariff?: Tariff | null
  export_price_ref?: LibraryRef | null
  /** IPP ticket 07: the wholesale import price, a Library series on the import Link(s). */
  import_price_ref?: LibraryRef | null
  export_link?: string | null
  timezone?: string | null
  connection?: ConnectionAgreement | null
  group_contract?: string | null
  /** Energy-hub group contract: member PoC Links, combined import ≤ group_cap_mw. */
  group_members?: string[]
  group_cap_mw?: number | null
  demand_items?: string[]
  /** Metered monthly import peaks before the horizon, {"YYYY-MM": kW} (ratchet seed). */
  meter_history_peaks_kw?: Record<string, number>
  /** Metered import energy per month, {"YYYY-MM": kWh}: prices a non-convex tier in the LP (P2 WP2.1c-ii). */
  meter_history_energy_kwh?: Record<string, number>
  /** P6 hook: a floor on a month's modelled peak, {"YYYY-MM": MW}. */
  initial_peak_lower_bound?: Record<string, number>
  /** Site power factor for per-kVA tariff items (IC P2 WP2.1a-i). */
  power_factor?: number | null
  /**
   * Participants and value-flow assignment (IC P3 WP3.0). Stored raw and
   * validated by the server on write (PUT /api/simulation/commercial/value_flows
   * only — PUT /solver_config refuses a change to it); a stored value that no
   * longer validates makes the ledger answer `value_flows_invalid`.
   */
  value_flows?: ValueFlowConfig | null
  /** What the site buys without the investment for a non-electric load (H2e: grey H2). */
  reference_purchases?: ReferencePurchase[]
  /** A CO2 price by year on that purchase and, opt-in, on grid imports (H2e). */
  co2_price?: Co2Price | null
  /** Reserve products the storage may commit headroom to (DC-06, SCU06 K8); a null price is "no price". */
  reserve_products?: ReserveProduct[]
  /** Storages the user confirms carry no backup obligation (SCU06 K8b); refused at save on a backup storage. */
  reserve_no_backup_storages?: string[]
}

/** One reserve product as the commercial config stores it (the backend's `ReserveProduct`). */
export interface ReserveProduct {
  id: string
  kind: ReserveKind
  direction: ReserveDirection
  sustain_h: number
  capacity_price: LibraryRef | null
  max_commit_mw: number | null
  storages: string[]
  counterparty: string
}

/** models/commercial.py::ReferencePurchase (H2e). */
export interface ReferencePurchase {
  load: string
  price_eur_per_kg: number
  lhv_kwh_per_kg?: number
  co2_t_per_kg: number
  source: string
}

/** models/commercial.py::Co2Price (H2e): real prices in money_year money. */
export interface Co2Price {
  eur_per_t_by_year: Record<string, number>
  money_year: number
  source: string
  grid_t_per_mwh?: number | null
  grid_source?: string | null
}
/**
 * Actionable failure card for a finished solve. Produced by the backend's
 * failure taxonomy (services/failure_taxonomy.py); null on success/abort.
 * `category` is a stable machine token; `title`/`hint` are user-facing.
 */
export interface FailureInfo {
  category: string
  title: string
  hint: string
  detail: string
  /** Named constraints the infeasibility diagnosis blamed (homer-parity 05);
   *  `setting` names the Solver-settings block that edits the row. */
  constraint_hints?: ConstraintHint[]
}
export interface ConstraintHint {
  constraint: string
  text: string
  setting: 'offgrid' | string
}
export interface SimulationStatus {
  running: boolean; status: string; condition: string | null
  objective: number | null; solve_time: number | null
  failure?: FailureInfo | null
  /** Whose results are shown after a run that was stopped or failed, in one sentence; null otherwise. */
  last_run_note?: string | null
  /** Set when the load peak was averaged onto longer time steps. */
  loads_note?: string | null
  // Dispatch freshness: 'fresh' (results match topology), 'stale' (results
  // exist but columns diverge), 'none' (no/cleared results). A topology edit on
  // a solved network clears it → the UI flags "results invalidated, re-run".
  dispatch?: 'fresh' | 'stale' | 'none'
  /** When the solve behind the dispatch was recorded (ISO-8601 UTC), saved with the project; null when the
   *  dispatch is gone or the project predates the stamp (control-strategy 06). */
  solved_at?: string | null
  /** False when the dispatch came with an import or an undone import, so no record says which standards
   *  its solve had. */
  solve_settings_kept?: boolean
  /** What `objective` is, from the solve's own record (template-e2e 18): the LP objective, or under myopic
   *  foresight and rolling horizon the horizon system cost (undiscounted, as the Summary's total); "unknown"
   *  for a result solved before the record. Null without an objective. */
  objective_basis?: 'lp_objective' | 'system_cost' | 'unknown' | null
  /** The year an LP objective is discounted to (auto period discount), null when it is not discounted. */
  objective_discounted_to?: number | null
}
export interface ValidationIssue {
  severity: 'error' | 'warning'
  code: string
  component_class: string
  name: string
  message: string
  /** The server's plain title for `code` (`services/issue_titles.py`). */
  title: string
}
export interface PreflightResult {
  ok: boolean
  errors: number
  warnings: number
  issues: ValidationIssue[]
  // Set by the backend when a solver worker is still alive after the user
  // clicked Abort. The LP transforms (vintage rows, slack generators,
  // dispatch fix) are still in place and validation would report bogus
  // issues, so the backend returns an empty issues[] and this flag instead.
  // The IssuesPanel renders `deferred_reason` as a banner so the user
  // knows to wait, rather than seeing "All clear" or a wall of fake errors.
  deferred?: boolean
  deferred_reason?: string
  // True when the deferred state is the "stuck abort" case: the user has
  // already clicked Abort but HiGHS/Gurobi is still iterating in native
  // code. Only a backend restart will recover; the UI surfaces this with
  // a stronger banner + restart-instructions instead of the regular
  // "wait for the lock to release" message.
  deferred_stuck?: boolean
}
export interface ImportSummary {
  buses: number; generators: number; lines: number; links: number
  storage_units: number; stores: number; loads: number; transformers: number; snapshots: number
  /** A MATPOWER case: what the reader had to assume, in sentences. */
  notes?: string[]
}
export interface ProjectInfo {
  id?: string | null
  // The caller's access and who owns it (viewer role): 'edit' | 'view'.
  my_access?: string | null
  can_manage_members?: boolean | null
  owner_email?: string | null
  name: string; created_at: string; has_solver_config: boolean
  bus_count: number; snapshot_count: number; objective: number | null
  // A finished Guided (Energy Hub) study was saved with the project (issue 23).
  study_finished?: boolean
  // True when an interrupted save left a `*.tmp` sibling next to the
  // main bundle file. The main file is still the previous good version
  // (atomic rename only commits at the end), but the partial write hasn't
  // been explicitly committed or discarded. Surfaced in the crash-recovery
  // banner on App startup.
  has_orphan_tmp?: boolean
  // The registry row exists but its files do not — a local user deleted the
  // folder in Finder, which D13's human-navigable layout invites. Without
  // this the card is indistinguishable from a real empty project and Open
  // project 404s. Never true in the web deployment; nobody has the disk.
  missing?: boolean
  // Its files gave no usable details: the counts and the date are not the project's.
  details_unreadable?: boolean
  // Phase 8 scenario-tree fields. `parent_project` is non-null when this
  // project is a scenario branched off another; the scenario tree is the
  // graph reconstructed by walking these pointers across the list.
  parent_project?: string | null
  scenario_description?: string | null
  // Scenario category — 'baseline' | 'scenario' | 'stress' | 'sensitivity', or null/absent
  // when uncategorised. A real column since backend migration 0004; before
  // that it was a `[type]` prefix on the description, which every surface but
  // one rendered as prose. Typed as a bare string because the set is
  // presentational and can grow server-side without a frontend release: an
  // unrecognised value must show no badge, not break the row.
  scenario_type?: string | null
  // Project kind — 'planning_dynamics' for a gridspine study, null/absent for
  // an ordinary capacity-expansion project (backend migration 0006 leaves the
  // column NULL for every pre-existing row). Bare string for the same reason
  // as `scenario_type`: an unknown kind shows no badge, it does not break.
  project_kind?: string | null
  // A decision study's option or tornado fork (plan F1-F, F3): the backend
  // verifies the owner keys AND the database parent (forks.is_study_owned).
  // `owner_study_name` is null when the study record is gone. Optional: an
  // older backend does not send them.
  study_owned?: boolean
  owner_study_id?: string | null
  owner_study_name?: string | null
  // A scenario-bundle future ("Three futures", DC chain 31): the backend
  // verifies `owner_bundle_base` AND the database parent. Such a row is
  // shown only under its base's bundle, never as an ordinary project.
  bundle_owned?: boolean
  owner_bundle_id?: string | null
  // Per-project settings from metadata.json (plan M2). Absent on an older
  // backend; every field defaults off, so read through `projectSetting`.
  settings?: ProjectSettings
}

export interface ProjectSettings {
  /**
   * When on, a bus drag, a route edit or an import rewrites the length of
   * the affected lines and links from the map geometry and offers the
   * impedance rescale, as a bus drag does for lines today.
   */
  derive_lengths_from_geometry?: boolean
  /**
   * AS-10 intent A's default backup autonomy in hours, 0 < h <= 720 (server
   * default 4). Only the default a comparison run starts from: each run
   * records the value it used.
   */
  backup_autonomy_h?: number
  /**
   * The grid-readiness RVC and flicker rows' source X/R at the point of
   * connection, 0 < x <= 100. null/absent = none entered (the default 4
   * applies); PATCH null clears it.
   */
  poc_xr?: number | null
}

// Compact summary returned by GET /api/projects/{name}/compare-state.
// Loaded into a transient pypsa.Network on the backend — never touches the
// active singleton — so the compare view can A/B inspect scenarios without
// disturbing whatever the user is editing.
export interface CompareState {
  name: string
  bus_count: number
  generator_count: number
  line_count: number
  load_count: number
  link_count: number
  storage_unit_count: number
  store_count: number
  snapshot_count: number
  snapshot_start: string | null
  snapshot_end: string | null
  installed_capacity_by_carrier: Record<string, number>
  optimised_capacity_by_carrier: Record<string, number> | null
  storage_capacity_by_carrier: Record<string, number>
  store_capacity_by_carrier: Record<string, number>
  peak_demand_mw: number
  total_energy_mwh: number
  objective: number | null
  solve_time: number | null
  dispatch_status: 'none' | 'fresh' | 'stale'
  /** Why a saved project reads as not solved although it has results on disk. */
  unsolved_reason?: string | null
  parent_project: string | null
  scenario_description: string | null
  created_at: string | null
  last_saved: string | null
  // The saved Guided study's headline; null without a finished one (issue 23).
  eh_study?: CompareStudy | null
}

// The headline of a saved Guided (Energy Hub) study (backend `CompareStudy`).
export interface CompareStudy {
  // `out_of_date`: the network was edited after the study ran.
  state: 'current' | 'out_of_date'
  // EUR, excluding shed load; per year when period_basis is single_period.
  cost_at_target_eur: number | null
  // Why the study has no cost, in words; null when it has one.
  cost_reason?: string | null
  // The cost is withheld: an older rule worked it out.
  cost_out_of_date?: boolean
  period_basis: string | null
  // Unserved energy reached and allowed, ‱ of demand.
  achieved_ens_permyriad: number | null
  ens_cap_permyriad: number | null
  // Expected loss of load, h per year; the worst period's on a staged plan.
  mc_lole_h: number | null
  // How the study counts the batteries, in its own words; empty without one.
  battery_notes?: string[]
  // True on a pass, false on any other verdict, null when no goal was set.
  certified: boolean | null
  // Why a pass is not shown (certified false, not a fail): the critical bus carries less than the IT load.
  critical_load_note?: string | null
  // 'pass', 'fail' or 'inconclusive' (not decided); null when no goal was set.
  verdict?: string | null
  worst_period?: string | null
  // A period of the stored study cannot be read: no hours, no verdict.
  periods_unreadable?: boolean
}

// ── Results-Summary types (Compare Scenarios v2) ─────────────────────────────
// One per-tab payload per project. Each metric carries both an aggregated
// `total` and an optional `by_period` breakdown (period year stringified).
// For multi-period networks the per-period values cover INVESTMENT periods
// (build_year for capacity, snapshot period for dispatch).

export interface CarrierPeriodValue {
  total: number
  by_period: Record<string, number>
}

export interface CapacityComparison {
  // False means this block resolved nothing and every figure below is a
  // default zero, not a measurement — see ADR-0001. True guarantees the
  // figures were computed from a solved network. Mirrors the backend's
  // `available` flag (backend/models/schemas.py: CapacityComparison).
  available: boolean
  capacity_mw_by_carrier: Record<string, CarrierPeriodValue>
  // Total annuitised CAPEX (existing + new) per carrier — matches the
  // live /results/cost_breakdown numbers.
  capex_meur_by_carrier: Record<string, CarrierPeriodValue>
  // Increment-only CAPEX (max(0, p_nom_opt − p_nom) × annuitised cc).
  // Useful as a secondary "what's new in this scenario" metric.
  new_capex_meur_by_carrier: Record<string, CarrierPeriodValue>
  // Increment-only CAPACITY in MW per carrier — GENERATORS ONLY. Storage and
  // link builds have their own maps below; mixing them here produced
  // impossible rows (battery total=0 / built=427 MW) because the generator
  // table's total column is generators-only. Optional so older payloads
  // (pre-2026-05) don't crash.
  new_capacity_mw_by_carrier?: Record<string, CarrierPeriodValue>
  storage_mw_by_carrier: Record<string, CarrierPeriodValue>
  storage_mwh_by_carrier: Record<string, CarrierPeriodValue>
  // New (built) storage increments — MW and MWh (storage_units + stores).
  new_storage_mw_by_carrier?: Record<string, CarrierPeriodValue>
  new_storage_mwh_by_carrier?: Record<string, CarrierPeriodValue>
  // Link power capacity (MW) per carrier — total (brownfield + built) and
  // built-only. Heat-pumps / electrolyzers / datacenters / P2X converters.
  link_capacity_mw_by_carrier?: Record<string, CarrierPeriodValue>
  new_link_capacity_mw_by_carrier?: Record<string, CarrierPeriodValue>
}

export interface DispatchComparison {
  // See CapacityComparison.available — same ADR-0001 contract.
  available: boolean
  dispatch_gwh_by_carrier: Record<string, CarrierPeriodValue>
  opex_meur: CarrierPeriodValue
  total_load_gwh: CarrierPeriodValue
  storage_cycles_by_carrier: Record<string, CarrierPeriodValue>
}

export interface LineLoadingEntry {
  name: string
  s_nom_opt: number
  is_transformer: boolean
  // Multi-port Links use a separate flag + carrier so the Compare View can
  // render them in a dedicated section (Loading-of-Links) and tooltip the
  // carrier alongside loading %. Backend sets is_link=true and carrier
  // alongside s_nom_opt (which holds p_nom_opt for Links).
  is_link?: boolean
  carrier?: string | null
  peak_loading: CarrierPeriodValue       // fraction (0..1)
  mean_loading: CarrierPeriodValue
  // null: not evaluated, the importer assumed this rating (rating_assumed). Never read it as 0.
  binding_hours: CarrierPeriodValue | null
  rating_assumed?: boolean
}

export interface LoadingComparison {
  // See CapacityComparison.available — same ADR-0001 contract. Was missing
  // from this interface even though the backend has carried it since Phase
  // 2 (backend/models/schemas.py: LoadingComparison) — CompareView's bespoke
  // LoadingTable had no way to read it until Task 6 wired it through.
  available: boolean
  lines: LineLoadingEntry[]              // sorted by peak loading desc
  assumed_rating_count?: number          // branches whose rating is assumed; no binding hours for them
}

export interface CarrierPriceStats {
  bus_count: number
  mean_price: CarrierPeriodValue
  median_price: CarrierPeriodValue
  p90_price: CarrierPeriodValue
}

export interface PricesComparison {
  // See CapacityComparison.available — same ADR-0001 contract. Was missing
  // from this interface even though the backend has carried it since Phase
  // 2 (backend/models/schemas.py: PricesComparison) — see LoadingComparison's
  // matching note above.
  available: boolean
  duration_curve: number[]               // 101 samples, index 0 = peak price
  mean_price: CarrierPeriodValue         // €/MWh
  median_price: CarrierPeriodValue
  p90_price: CarrierPeriodValue
  // Extreme tail markers. The duration_curve's first sample can be a single
  // bus-snapshot scarcity spike (LP dual at a binding constraint). Used by
  // the Compare View Prices tab to annotate the curve with the absolute
  // max/min separately so users know the spike vs the bulk distribution.
  max_price?: number                     // absolute max €/MWh (unfiltered)
  min_price?: number                     // absolute min €/MWh
  bus_count: number
  // Per-bus-carrier price stats (electricity / H2 / heat / ...). Sector-
  // coupled networks have very different price regimes by carrier, so
  // the Compare View surfaces these alongside the system-wide stats.
  by_carrier_stats?: Record<string, CarrierPriceStats>
}

export interface EmissionsComparison {
  // See CapacityComparison.available — same ADR-0001 contract.
  available: boolean
  total_kt: CarrierPeriodValue
  by_carrier_kt: Record<string, CarrierPeriodValue>
  intensity_kg_per_mwh: CarrierPeriodValue
  /** Set while a fuel unit states no efficiency, so the figures are too low (E5-34). */
  efficiency_note?: string | null
}

export interface CarrierEconomics {
  // null (never 0) when priced at bus prices that are not prices: an integer
  // (MIP) solve, flagged by EconomicsComparison.unavailable_reason.
  revenue_meur: CarrierPeriodValue | null
  // Headline TOTAL OPEX — sum of the four split fields below. The split
  // lets the Compare View show users WHAT they paid for per carrier
  // (gas: mostly gen cost; battery: gen + charge cost; solar: curtailment
  // cost; etc.). Storage_charge_cost can be NEGATIVE when bus prices go
  // negative during charging hours (solar curtailment).
  // null on a MIP when it holds a storage charge cost (e.g. battery).
  opex_meur: CarrierPeriodValue | null
  gen_cost_meur?: CarrierPeriodValue
  storage_charge_cost_meur?: CarrierPeriodValue | null
  // Battery cells' wear the sizing charged by use: in the LCOE, in neither opex nor capex.
  wear_cost_meur?: CarrierPeriodValue
  curtailment_cost_meur?: CarrierPeriodValue
  lost_load_cost_meur?: CarrierPeriodValue
  capex_meur: CarrierPeriodValue
  dispatch_gwh: CarrierPeriodValue
  // null without output (a cost per MWh does not exist, so never 0) and when
  // opex_meur is null; a period without output has no entry in by_period.
  lcoe_eur_per_mwh: CarrierPeriodValue | null
  // Grid-to-process shortfall at its lost-production value: lost revenue, not
  // part of opex_meur. null when the carrier has none, or (flagged
  // lost_production_value_missing) when it has no value (ADR-0001).
  lost_production_meur?: CarrierPeriodValue | null
  lost_production_flag?: string | null
}

export interface AssetLCOHEntry {
  name: string
  carrier: string | null
  p_nom_opt: number
  capex_meur: CarrierPeriodValue
  opex_meur: CarrierPeriodValue
  input_cost_meur: CarrierPeriodValue
  output_gwh: CarrierPeriodValue
  lcoh_eur_per_mwh: CarrierPeriodValue
  // Every output port at its product value; never part of the LCOH. null,
  // flagged product_value_missing, when an output has no value (ADR-0001).
  output_value_meur?: CarrierPeriodValue | null
  output_value_flag?: string | null
}

export interface EconomicsComparison {
  // See CapacityComparison.available — same ADR-0001 contract.
  available: boolean
  by_carrier: Record<string, CarrierEconomics>
  // "mip_duals_not_marginal" on an integer solve: the price-based figures
  // above are null and per_asset_lcoh is empty. Absent on an LP.
  unavailable_reason?: string
  // Per-Link LCOH rows (electrolysers, heat pumps, P2X, ...). Empty when
  // no extendable Link in either project has non-trivial dispatch.
  per_asset_lcoh?: AssetLCOHEntry[]
}

export interface CurtailmentComparison {
  // True even for a genuine structural zero (a solved network with no
  // curtailing generators) — only False means unresolved. See
  // CapacityComparison.available and the backend docstring for the nuance.
  available: boolean
  // True means some generators' figures could not be computed while others
  // succeeded — the numbers below are real but UNDERSTATE the truth. Distinct
  // from `available: false`, which means nothing resolved at all. Optional so
  // a response from an older backend reads as "not partial" rather than
  // undefined-y truthy.
  partial?: boolean
  total_gwh: CarrierPeriodValue
  by_carrier_gwh: Record<string, CarrierPeriodValue>
  rate_pct_by_carrier: Record<string, CarrierPeriodValue>
  system_rate_pct: CarrierPeriodValue
}

export interface LostLoadBus {
  bus: string
  energy_mwh: CarrierPeriodValue
  cost_meur: CarrierPeriodValue
}

export interface LostLoadByCarrier {
  carrier: string
  bus_count: number
  energy_mwh: CarrierPeriodValue
  cost_meur: CarrierPeriodValue
}

export interface LostLoadComparison {
  // Weighted loss-of-load hours over electrical buses (spec §5.1's reported
  // reliability number). Optional: absent on payloads from older backends.
  shed_hours?: CarrierPeriodValue | null
  available: boolean
  // Whether the lost-load capture was READ AT ALL, independent of what it
  // said. `available=false, captured=true` is a real measured zero — the
  // solver ran with voll > 0 and the LP shed nothing; render `0.0 MWh`, not
  // the unavailable marker. `captured=false` means the capture could not be
  // read (no results_state.pkl, an unpickle error, a mid-solve state) —
  // render the marker, never 0.0. See ADR-0001 and LostLoadComparison in
  // backend/models/schemas.py.
  captured: boolean
  voll_eur_per_mwh: number
  total_mwh: CarrierPeriodValue
  total_cost_meur: CarrierPeriodValue
  by_bus: LostLoadBus[]
  // Per-bus-carrier shedding roll-up — answers "is the load-shedding
  // concentrated on the electrical side or on heat/H2?" without scanning
  // every bus. Empty when lost-load isn't available.
  by_carrier?: LostLoadByCarrier[]
}

export interface StorageUnitCycles {
  name: string
  carrier: string
  p_nom_mw: number
  energy_mwh: number
  throughput_mwh: CarrierPeriodValue
  cycles: CarrierPeriodValue
}

export interface StorageCyclingComparison {
  // True even for a genuine structural zero (a solved network with no
  // StorageUnits) — only False means unresolved. See
  // CapacityComparison.available and the backend docstring for the nuance.
  available: boolean
  cycles_by_carrier: Record<string, CarrierPeriodValue>
  by_unit: StorageUnitCycles[]
}

export interface ResultsSummary {
  project: string
  is_multi_period: boolean
  periods: number[]
  has_solve: boolean
  /** Why a saved project reads as not solved although it has results on disk. */
  unsolved_reason?: string | null
  /** The stored solve is from before a corrected solve rule that reaches this project. */
  solve_outdated?: boolean
  /** What the stored solve says about the frequency cuts it rests on; null when they are this site's. */
  frequency_cuts_note?: string | null
  capacity: CapacityComparison | null
  dispatch: DispatchComparison | null
  loading: LoadingComparison | null
  prices: PricesComparison | null
  emissions: EmissionsComparison | null
  economics: EconomicsComparison | null
  curtailment: CurtailmentComparison | null
  lost_load: LostLoadComparison | null
  storage_cycling: StorageCyclingComparison | null
}
export interface SaveResult {
  saved: string; path: string
  ts_columns_saved: number; bus_count: number; snapshot_count: number
  /** Set when the save could not copy the source project's side files. */
  side_files_warning?: string
  /** Save As / Save a Copy only: why the copy has no grid study, a sentence for the user. */
  grid_study_warning?: string
}
export interface BundleImportResult {
  imported: string; summary: ImportSummary
  /** from_template only (slice D4): a shipped `commercial` or `finance` block
   *  that did not bind on the new project, dropped from its settings. */
  solver_config_issues?: { field: 'commercial' | 'finance'; code: string; message: string }[]
}
export interface TimeseriesData {
  index: string[]; columns: string[]; data: number[][]
}
export interface TimeseriesInfo {
  component: string; attribute: string; column_count: number; columns: string[]
}
export type LoadSection = 'electricity' | 'hydrogen' | 'heat' | 'other'

// `sum` = Σ of the profile values — energy (MWh) for a load p_set profile,
// full-load-equivalent hours for a p_max_pu profile. The GUI labels it
// per attribute.
export type LoadProfileMeta =
  | { has_profile: false; section: LoadSection; bus: string }
  | { has_profile: true; section: LoadSection; bus: string
      rows: number; start: string | null; end: string | null
      mean: number; peak: number; sum: number }

export interface LoadAggregate {
  index: string[]
  values: (number | null)[]
  total_loads: number
  loads_with_profile: number
  unknown_names: string[]
  loads_without_profile: string[]
  /** False when any target is unknown, has no profile or has a bad step. */
  complete: boolean
  gaps: string[]
  /** Null unless `complete`. */
  peak: number | null
  mean: number | null
}

// Per-attribute metadata block. Used both for the top-level p_max_pu fields
// (kept flat for back-compat) and for the nested p_min_pu sub-record.
// `sum` = Σ of the profile values (full-load-equivalent hours for p_max_pu).
export type GeneratorProfileAttrMeta =
  | { has_profile: false }
  | { has_profile: true; rows: number; start: string | null; end: string | null
      mean: number; peak: number; sum: number }

export type GeneratorProfileMeta =
  & ({ has_profile: false } | { has_profile: true; rows: number; start: string | null; end: string | null; mean: number; peak: number; sum: number })
  & {
      carrier: string;
      category: string;
      p_min_pu?: GeneratorProfileAttrMeta;
      // Time-varying €/MWh dispatch cost for conventional plants (fuel-price
      // traces, market scenarios). Surfaced on the Conventional tab's third
      // sub-toggle when has_profile=true.
      marginal_cost?: GeneratorProfileAttrMeta;
    }

export type LinkProfileMeta =
  & ({ has_profile: false } | { has_profile: true; rows: number; start: string | null; end: string | null; mean: number; peak: number; sum: number })
  & {
      category: string
      // Per-attribute sub-blocks. Top-level fields above describe p_max_pu
      // for back-compat with the Links tab's default rendering.
      p_min_pu?: GeneratorProfileAttrMeta
      marginal_cost?: GeneratorProfileAttrMeta
    }

/**
 * One row of PyPSA's attribute catalog (spec D24). Class-level metadata,
 * identical across projects — see hooks/useCatalog.ts for why the query key is
 * deliberately unscoped.
 */
export interface CatalogAttribute {
  name: string
  /** 'Input (required)' | 'Input (optional)' | 'Output' — D13's default. */
  status: string
  /** True when a time series may shadow the static value — D14. */
  varying: boolean
  /** numpy dtype name: 'float64', 'bool', 'object', … — D4's editor pick. */
  dtype: string
  unit: string | null
  description: string | null
  type: string
  /** Non-finite defaults are scrubbed to null by clean_scalar. */
  default: unknown
  /** The text PyPSA's default reads as — 'inf' where `default` is null. */
  default_text: string
}

export interface CatalogPayload {
  component: string
  attributes: CatalogAttribute[]
}

// ── Edge Investment Case finance (IC P4 WP4.0; models/finance.py) ──────────
// Mirrors the pydantic contracts field for field; `tests/test_finance_types_ts_parity.py`
// (backend) checks names and optionality. `null` = not stated (ADR-0001), never 0.

export type EscalationClass = 'opex' | 'fuel' | 'tariff' | 'ppa' | 'export' | 'capex'

export interface DebtTranche {
  kind: 'term_loan' | 'mini_perm' | 'construction' | 'mezzanine'
  amount?: number | null
  gearing?: number | null
  gearing_base?: 'capex' | 'total_uses'
  rate: number | number[]
  tenor_years: number
  sculpting?: 'annuity' | 'dscr_target' | 'level'
  dscr_target?: number | null
  max_gearing?: number | null
  dsra_months?: number | null
  upfront_fee?: number | null
  commitment_fee?: number | null
  grace_years?: number | null
}

export interface EligibilityRule {
  begin_construction_by?: string | null
  placed_in_service_by?: string | null
  asset_classes?: string[]
}

export interface Incentive {
  kind: 'itc' | 'ptc' | 'grant' | 'accelerated_depreciation' | 'cfd' | 'capacity_payment'
  rate?: number | null
  amount?: number | null
  eligibility?: EligibilityRule
  phase_out?: Array<[string, number]>
  feoc_flag?: boolean | null
  // A grant's tax treatment (no default): reduces the basis, or taxable when received.
  grant_tax_treatment?: 'reduces_basis' | 'taxable' | null
}

export interface SolvePpa {
  contract_id?: string | null
  target_irr: number
  target_year: number
}

/** The island-capability break-even's outage hours, as the user states them with their source. */
export interface IslandOutage {
  hours_per_year: number | null
  source: string | null
}

export interface TerminalValueRule {
  /** `remaining_life_annuity`: each part's remaining life on the LP's annuity (IC S0b S6); no value. */
  method?: 'none' | 'book_value' | 'multiple_of_ebitda' | 'fixed' | 'remaining_life_annuity'
  value?: number | null
}

export interface FinanceInputs {
  currency?: string
  /** The money year of the typed costs and rates; null = not stated (GS Q6). */
  currency_year?: number | null
  /** Nominal (escalated, the default) or real (constant money of `currency_year`). */
  price_basis?: 'nominal' | 'real'
  financial_close: string
  cod_by_asset?: Record<string, string>
  construction_months_by_asset?: Record<string, number>
  capex_phasing?: number[]
  contingency_share?: number | null
  escalation?: Partial<Record<EscalationClass, number>>
  degradation_by_asset?: Record<string, number | number[]>
  analysis_years?: number | null
  acquisition_date?: string | null
  construction_start?: string | null
  annualise?: boolean
  tax_losses?: 'offset_other_income' | 'carryforward' | null
  financing_fee_tax?: 'amortised' | 'not_deducted' | null
  hebesatz_pct?: number | null
  state_rate?: number | null
  pwa_met?: boolean | null
  small_business_163j?: boolean | null
  reserves_rate?: number | null
  solve_ppa?: SolvePpa | null
  island_outage?: IslandOutage | null
  depreciation_class_by_asset?: Record<string, string>
  replacement_capex?: Array<[number, string, number]>
  /** `part_lifetimes`: each part re-bought at the end of its lifetime at its upfront cost (IC S0b S5). */
  replacement_rule?: 'fixed' | 'part_lifetimes'
  /** Years before a staged asset's COD that its capex is paid (equity-funded; P5, default 1). */
  stage_capex_lead_years?: number
  terminal_value?: TerminalValueRule
  wacc_nominal?: number | null
  cost_of_equity?: number | null
  inflation?: number | null
  debt?: DebtTranche[]
  tax_pack_id?: string | null
  incentives?: Incentive[]
  /** P7 (tax equity) — kept opaque here. */
  tax_equity?: Record<string, unknown> | null
  participants?: Participant[]
}

export type CashflowStream = ValueStreamKind
  | 'corporate_tax' | 'terminal_value' | 'financing_fee' | 'reserve' | 'interest' | 'principal'

export interface CashflowProvenance {
  source: string
  mode: 'pf' | 'realistic'
  pack_hash?: string | null
  seed?: number | null
  source_id?: string | null
  contract_id?: string | null
  period?: string | null
}

export interface CashflowLine {
  year: number
  participant: string
  counterparty: string
  value_stream: CashflowStream
  tariff_item?: string | null
  asset?: string | null
  amount: number
  provenance: CashflowProvenance
}

// ── Investment case report (IC P4 WP4.6b/4.7b; models/finance.py) ─────────
// `InvestmentCaseReport` mirrors the pydantic model field for field (same
// optionality and nullability as the finance parity test checks). The HTTP
// report route serves `export_investment_case(report)` — the IC_EXPORT_KEYS
// with the gate flattened — possibly with `gates` / `sections` /
// `cashflow_lines` beside it: `InvestmentCaseReportPayload` is that view, every
// field optional and read defensively. A `null` headline is "not established"
// (ADR-0001), never 0.

export const IC_REPORT_SECTIONS = [
  'design', 'commercial', 'dispatch_modes', 'participants', 'project',
  'debt', 'tax', 'tax_equity', 'uncertainty', 'gates',
] as const
export type IcReportSection = typeof IC_REPORT_SECTIONS[number]

export type IcSectionStatus = 'ok' | 'not_established' | 'skipped'

export interface IcSectionState {
  status: IcSectionStatus
  payload?: Record<string, unknown> | null
  note?: string | null
}

export interface GatesBlock {
  wacc_vs_discount_rate_consistent?: boolean | null
  billing_vs_lp_gap_pct?: Record<string, number> | null
  conservation_ok?: boolean | null
}

export interface IcPipelineStageRecord {
  stage: string
  status?: 'run' | 'skipped' | 'aborted' | 'pending'
  solves_charged?: number
  note?: string | null
}

export interface IcStudyPipeline {
  stages?: IcPipelineStageRecord[]
  budget_solves?: number
  solves_consumed?: number
  aborted?: boolean
}

export interface InvestmentCaseReport {
  case_id: string
  reference_design_id?: string | null
  assumptions_hash: string
  /** When the run stored this report (epoch seconds); absent on one stored before the field. */
  created_at?: number | null
  packs?: Record<string, string>
  cost_at_target_eur?: number | null
  battery_wear_eur?: number | null
  excludes_shed_cost?: true
  haircut_pct?: number | null
  project_irr_pre_tax?: number | null
  project_irr_post_tax?: number | null
  npv_at_wacc?: number | null
  lcoe_finance_consistent_eur_per_mwh?: number | null
  ppa_price_for_target_irr_eur_per_mwh?: number | null
  min_dscr?: number | null
  avg_dscr?: number | null
  llcr?: number | null
  plcr?: number | null
  flip_year?: number | null
  gates?: GatesBlock
  sections?: Partial<Record<IcReportSection, IcSectionState>>
  completeness: Record<IcReportSection, IcSectionStatus>
  pipeline?: IcStudyPipeline
  cashflow_lines?: CashflowLine[]
}

/** One row of the project section's `revenue_streams` (IPP ticket 05): per
 *  axis year, owner-signed (income +, costs −); null where not established. */
export interface RevenueStreamRow {
  id: string
  label: string
  values: Array<number | null>
}

/** The owner's operating cash by stream per year (`sections.project.payload.
 *  revenue_streams`); null when the operating cash is not established. Row
 *  ids in order: ppa, merchant, cfd, grid_imports, om, other. */
export interface RevenueStreams {
  years: number[]
  rows: RevenueStreamRow[]
  total: RevenueStreamRow
  replacements: RevenueStreamRow
  /** The streams folded into `other`. */
  other_keys: string[]
}

/** GET /results/investment_case/report: `export_investment_case(report)` and
 *  whatever of the full report rides beside it. */
export type InvestmentCaseReportPayload =
  Partial<Omit<InvestmentCaseReport, 'completeness' | 'sections'>> & {
    completeness?: Partial<Record<string, IcSectionStatus | (string & {})>>
    sections?: Partial<Record<string, IcSectionState>>
    /** The export view's flattened gate (`gates.*` in the model). */
    wacc_vs_discount_rate_consistent?: boolean | null
    conservation_ok?: boolean | null
    stale?: boolean
  }

/** GET /simulation/finance (IC P4 WP4.6b). */
export interface FinanceState {
  finance: FinanceInputs | null
  digest: string
  status: string
  message?: string
  /** The template's assumed inputs; `current` while the stored value is still the shipped one. */
  assumed?: Record<string, { value: unknown; source: string; source_year?: number | null; note?: string | null; current: boolean }>
}

/** One broken edge of a report's or the investment case's verdict (`provenance_graph.studies.verdict_wire`, PG-05):
 *  `edge` is the input the edge pins; `needs_run` is true when only running the study again clears it. */
export interface BrokenEdge {
  edge: string
  field: string | null
  recorded: unknown
  current_field: string | null
  current: unknown
  reason: string
  needs_run: boolean
}

/** The provenance graph's verdict on a report or the investment case (PG-05): one state, with the edges that broke. */
export interface GraphVerdict {
  state: 'fresh' | 'stale' | 'uncompared' | 'from_memory' | (string & {})
  broken: BrokenEdge[]
}

/** GET /results/investment_case: the study record (IC P4 WP4.6b); 204 when
 *  neither a run nor a report exists. Read defensively: the progress is a
 *  fraction / record (`progress`) or the runner's stages; the staleness is
 *  the stored report's block (`report`), whose `verdict` is the one source (PG-05). */
/** A battery the sizing gave a longer cell life than the finance step (`finance_case.short_lived_cells`). */
export interface ShortLivedCells { asset: string; part: string; sizing_years: number; finance_years: number
  /** A new solve would count this battery's wear; false when it cannot (`battery_wear.not_charged`). */
  sizing_can_count?: boolean }

export interface InvestmentCaseStudy {
  /** Only with a report that is up to date. */
  short_lived_cells?: ShortLivedCells[]
  status: 'idle' | 'running' | 'done' | 'aborted' | 'error' | 'refused' | 'failed' | (string & {})
  study?: string
  /** A fraction in [0, 1], or a stage record. */
  progress?: number | Record<string, unknown> | null
  stage?: string | null
  stages?: string[]
  stages_done?: string[]
  /** The stored report's assumptions changed since it was computed. */
  stale?: boolean | null
  report?: { present?: boolean; stale?: boolean | null; changed?: string[]; reason?: string | null;
             verdict?: GraphVerdict } | null
  code?: string | null
  message?: string | null
  error?: string | null
  error_code?: string | null
  flags?: string[]
}

// `GET /results/process_view` (grid-to-process ticket 04, services/results/process_view.py). Only the
// fields the Guided Production tiles read.
export interface ProcessAmount {
  value: number | null
  unit: string
  /** Tonnes (value × t_per_unit); null with `t_flag` when the bus has no tonne factor. */
  t: number | null
  t_flag?: string | null
  /** The weighting the figure is on (`generators` energy weighting × period years) and its per-period split. */
  weighting?: string
  by_period?: Record<string, number>
  /** The amount in MWh, null with `mwh_flag` when the bus is a material one. */
  mwh?: number | null
  mwh_flag?: string | null
  flag: string | null
  /** Set on `lost` (the shortfall priced) and `buy_in` (at its marginal cost); null with `eur_flag` when unknown. */
  eur?: number | null
  eur_flag?: string | null
  /** Set on `buy_in` and `lost`: the carriers of the buy-in / shortfall generators (empty: none on the bus). */
  carriers?: string[]
  /** Set on `buy_in`: `role_from_name` when a generator's buy-in role was guessed from its name. */
  role_flag?: string | null
}
export interface ProcessInventory { name: string; unit: string; e: (number | null)[]; flag: string | null }
export interface ProcessProduct {
  bus: string
  carrier: string
  unit: string
  t_per_unit: number | null
  production: ProcessAmount
  delivery: ProcessAmount
  buy_in: ProcessAmount
  lost: ProcessAmount
  inventory: ProcessInventory[]
}
export interface ProcessUnit {
  name: string
  product_bus?: string
  /** Hours the unit ran over the modelled snapshots, and the hours modelled (null when not finite). */
  running_hours?: number | null
  modelled_hours?: number | null
  /** The horizon in the energy weighting running_hours and the product amounts use (years-weighted on a multi-period solve). */
  weighted_hours?: number | null
  flag?: string | null
}
export interface ProcessView { products: ProcessProduct[]; process_units: ProcessUnit[] }

// Grid-to-process ticket 13: "Grid risk to production" (GET /results/grid_risk_production).
export interface GridRiskTarget {
  section: string; panel: string | null; component: string | null; entity: string | null; field: string | null
}
/** One figure of one period: t/yr and EUR/yr; null is unknown, never 0. */
export interface GridRiskCell { t_per_year: number | null; eur_per_year: number | null; eur_flag: string | null }
export interface GridRiskRow {
  key: string; label: string; units?: string[]; flags: string[]; by_period: Record<string, Partial<GridRiskCell> & Record<string, unknown>>
}
export type GridRiskLineKey = 'ride_through' | 'island' | 'n_1' | 'connection'
export interface GridRiskLine {
  key: GridRiskLineKey; label: string; status: 'ok' | 'partial' | 'missing'
  missing: string[]; missing_inputs: { word: string | null; target: GridRiskTarget | null }[]
  flags: string[]; basis: string; source_files: string[]; stamp: Record<string, string>; stale: boolean
  rows: GridRiskRow[]; by_period: Record<string, GridRiskCell>
}
export interface GridRiskProduction {
  available: boolean; project_id?: string; omitted: 'no_process_unit' | null
  periods?: string[]; unit?: string; currency?: string
  eur_inputs?: { product: string; word: string; set: boolean; target: GridRiskTarget }[]
  overlap_rule?: string; overlap_label?: string; lines?: GridRiskLine[]
  total?: { label: string; overlap_rule: string; incomplete: boolean; lower_bound_lines: string[];
            by_period: Record<string, GridRiskCell> }
}

/** What counts for a load while its field "Power factor of this load" is empty (LOAD-PF-3). */
export interface LoadReactiveBasis {
  load: string
  source: 'project' | 'campus file' | 'assumed'
  pf: number | null
  /** Its reactive demand comes hour by hour. */
  series: boolean
  /** Its 0 Mvar come from a grid file. */
  file_zero: boolean
}

/** A load whose power factor no study reads. */
export interface LoadPfUnused {
  load: string
  unused: 'switched off' | 'not on an AC bus'
}
