// The campus electrical study of a hub project, `/api/campus-electrical/*`.
//
// Each thunk maps to ONE handler in `backend/routers/campus_electrical.py`,
// which wraps one function in `services/campus_electrical_service.py`. The
// copilot's tools call those same functions. The panel derives nothing the
// backend does not already report.
//
// The state GET answers 409 for a project of another kind. The panel renders
// that inline, so every call passes `skipErrorToast`: a toast is the wrong
// surface for an expected answer.
import client, { formatApiDetail } from './client'
import type { EditCard, EditCardRow, EditReceipt } from '../components/EditCard'

/** `unknown`: the profile sets no limit for the check (or its base is unknown), never pass or fail. */
export type CheckStatus = 'pass' | 'fail' | 'not_rated' | 'not_rechecked' | 'unknown'

export interface CampusSettings {
  k: number
  pf: number | null
  profile: string
  margin: number
  n_minus_1: boolean
  /** Buy the electrical assets from the library after sizing (plan C9). */
  invest: boolean
  /** The grid operator pays the bay of the grid connection: it is not bought or costed; the site's own bays are. */
  pcc_switchgear_by_operator: boolean
  /** Who moves the PCC transformer's on-load taps (plan C15); absent in a run
   *  saved before it existed, which means the campus. */
  pcc_tap_control: PccTapControl
  /** Share of its rated current a library cable may carry as laid; absent in a run saved before it existed. */
  cable_derating?: number
}

export type PccTapControl = 'campus' | 'grid_operator'

export interface ComplianceRow {
  /** Why the check is not judged although it ran: two links may be one connection. */
  not_judged?: string
  /** On a check that rests on two links that may be one connection: what that means for its two verdicts, and
   *  the row's own figures. The whole reason is `CampusResults.links_reason`. */
  links_note?: string
  as_drawn?: string
  /** A switchgear verdict that rests on an assumed highest fault level: what it rests on, per side (E6-24). */
  on_assumed?: string | null
  on_assumed_with_measures?: string | null
  check: 'pcc_reactive' | 'pcc_voltage' | 'campus_voltage' | 'transformer_loading' | 'switchgear' | 'cable_loading'
    | 'pcc_q_band' | 'pcc_power_factor'
    // a campus with switches only
    | 'switch_loading' | 'switch_fault_level' | 'switch_over'
  status_as_is: CheckStatus
  status_with_measures: CheckStatus
  value: number | null
  limit: number | null
  unit: string
  worst_period: number | null
  worst_hour: number | null
  /** The case of the worst reading (`intact`, `N-1:<unit>`); null for the
   *  reactive exchange and the fault level, absent in an older run. */
  worst_case?: string | null
  /** The band a voltage row's limit is an edge of; null for the other checks,
   *  absent in an older run. */
  limit_min?: number | null
  limit_max?: number | null
  /** How many hours the check judged, in how many of them it fails as is, and in how many a case it reads has no
   *  load-flow solution; null for a check of no hour, absent in a run from before every hour was judged. */
  hours_judged?: number | null
  hours_failing?: number | null
  hours_unsolved?: number | null
  clause: string
  source: 'code' | 'assumed'
  detail: string
  /** Why studied hours have no result, at the start of `detail` and the same in every row; campus with switches only. */
  no_result?: string | null
  /** Its first sentence. */
  no_result_short?: string
}

export interface TransformerSizing {
  group: string
  units: number
  /** The smallest unit's. */
  unit_rating_mva: number
  /** "63 + 5" when the group's units differ in size; absent or empty when they are equal. */
  unit_ratings_mva?: string | null
  max_s_intact_mva: number
  max_s_n1_mva: number
  required_unit_mva: number
  recommended_unit_mva: number | null
  /** Empty while the group's transformers may be parts of one connection; `not_judged` says why. */
  adequate: boolean | null
  /** Why switches leave the group without a verdict, or which two links to settle. */
  not_judged?: string | null
  /** The reason of the switches in one sentence. */
  not_judged_short?: string
  note?: string
  /** The largest load over the rating with the margin, 1 = just adequate; absent in an older run. */
  utilisation?: number
  worst_period: number | null
  worst_hour: number | null
  unconverged_hours: number
  margin: number
  n_minus_1: boolean
}

export interface CompensationSizing {
  direction: 'capacitive' | 'inductive'
  required_mvar: number
  recommended_mvar: number
  worst_period: number | null
  worst_hour: number | null
  margin: number
  /** Why the size stands for some hours only; absent when every hour has a result. */
  not_judged?: string | null
}

export interface FaultLevel {
  period: number
  bus: string
  vn_kv: number
  ikss_max_ka: number
  ip_max_ka: number
  ikss_min_ka: number
  /** With the cables as hot as the fault leaves them (E2-07); absent on an older run, null for a campus with switches. */
  ikss_min_end_ka?: number | null
  rated_ka: number | null
  rating_source: string | null
  adequate: boolean | null
  detail: string
  /** The pass rests on an assumed highest fault level: the condition in words (E6-24). */
  on_assumed?: string | null
  /** Campus with switches only: the switch position of the highest current in words, "" for the normal one. */
  position?: string
}

/** What a study that does not support switches yet says in the place of its result (gridspine `NOT_CALCULATED`). */
export const NOT_CALCULATED = 'Not calculated: this study does not support switches yet.'

export interface SelectedHour { period: number; hour: number; reasons: string[] }

export interface Requirement {
  q_limit_mvar: number
  clause: string
  source: 'code' | 'assumed'
  profile: string
  pf: number | null
  p_ref_mw: number
  p_ref_from: string
  /** Set when the highest grid fault level was assumed (E6-24). */
  assumed_fault_rule?: string
  /** The sentence naming that level and the field to fill in. */
  assumed_fault_said?: string
}

// ── the investment step (plan C9) ───────────────────────────────────────────

export type InvestStatus = 'chosen' | 'kept' | 'not_needed' | 'unresolved' | 'not_costed'

/** What a row does (plan C13): a new asset, units added next to existing ones,
 *  existing units kept, or a group or cable bought where existing ones stood;
 *  plan C14: `renew`, an asset bought again at the end of its life.
 *  Absent in a run from before it, and empty for a need that needs nothing. */
export type InvestAction = 'buy' | 'add' | 'keep' | 'replace' | 'renew'

/** One need and the asset bought for it (`campus_investment.csv`). `library_id`
 *  and `invest_period` are null for a need that needs nothing. */
export interface InvestmentRow {
  need: string
  library_id: string | null
  kind: string
  units: number
  length_km: number | null
  invest_period: number | null
  /** The costs are null for an item without a price: not known, never 0. */
  capex_eur: number | null
  opex_eur_per_a: number | null
  annualised_eur_per_a: number | null
  existing: boolean
  status: InvestStatus
  reason: string | null
  /** Why nothing is bought for the need: two links may be one connection. */
  not_judged?: string
  /** Switchgear with a bay for each link as drawn: the short note, shown in place of `reason`. */
  bays_as_drawn?: string
  action?: InvestAction | '' | null
  // Plan C14, one row per purchase; absent in a run from before it.
  /** 0 for a kept existing asset, 1 for the first buy, k for later ones. */
  purchase?: number | null
  /** The year bought (an existing asset's: its commissioning year). */
  build_year?: number | null
  /** The year its successor starts, or the horizon's end. */
  service_to?: number | null
  /** The row it replaces, as `lineage|purchase`. */
  replaces?: string | null
  lineage?: string | null
  commissioned?: number | null
  /** How the commissioning year is known: a source tag, or `assumed: ...`. */
  commissioned_source?: string | null
}

/** The electrical cost of one investment period (`campus_cost.csv`);
 *  `capex_replacement_eur` (plan C14) is the part bought again. */
export interface CostRow { period: number; capex_eur: number; annualised_eur_per_a: number; capex_replacement_eur?: number }

/** The study horizon (plan C14): each period's span in years and where it came
 *  from (`project`, or `assumed: ...`), the horizon's end and the run's notes. */
export interface HorizonScope {
  period_years: Record<string, number>
  source: Record<string, string>
  horizon_end: number
  notes: string[]
}

/** The compliance table re-solved with the assets: `status_with_measures` and
 *  `value_with_measures` are an AC result, not a recommendation. */
export interface InvestedComplianceRow extends ComplianceRow {
  value_with_measures: number | null
  detail_with_measures: string
  /** Where the re-solved value was read, which need not be the as-is worst
   *  hour; absent in a run from before they were kept. */
  worst_period_with_measures?: number | null
  worst_hour_with_measures?: number | null
  worst_case_with_measures?: string | null
  /** The limit the "with the assets" verdict used (the bought switchgear's kA);
   *  absent in a run from before it was kept. */
  limit_with_measures?: number | null
  limit_min_with_measures?: number | null
  limit_max_with_measures?: number | null
  hours_judged_with_measures?: number | null
  hours_failing_with_measures?: number | null
  hours_unsolved_with_measures?: number | null
}

/** What the sizing judged and what the run's per-hour tables keep of it. */
export interface CampusHours {
  hours_total: number
  /** Those with a load-flow solution. */
  hours_judged: number
  hours_per_period: Record<string, number>
  ranked: number
  studied_further: number
  rows_kept_of_hours: number
  /** Failing hours whose rows are not kept, per check; the counts above include them. */
  failing_hours_left_out: Record<string, number>
}

/** One row of a case's `model_assignment.csv` (DC 48). `status` is gridspine's word as written:
 *  modelled, placeholder, pending or missing today; a newer one arrives unchanged. */
export interface ModelAssignmentRow {
  unit_id: string
  kind: string
  records: string
  status: string
  note: string
  /** A load only, from the case's manifest: its kind (gridspine `LOAD_KINDS`; null: not stated) and who said so
   *  (`user` or `template`: the campus file; `site_facts`: the project; null: nobody was asked; `not_recorded`: an
   *  older case, which has no `load_kind` field when it does not hold the kind either). */
  load_kind?: string | null
  kind_source?: string | null
  /** The template's kind in the campus file and the project's kind today, when they differ: neither was used. */
  contradicts?: { campus_file: string; site_facts: string }
  /** An IT load: the assumed electronic share of its load model (`Fel`). */
  assumed_fel?: number
}

export interface PsseBundle {
  name: string
  period: number | null
  hour: number | null
  files: { name: string; size: number }[]
  size: number
  /** PSS/E cases only: the per-unit model assignment; null when the case has none (an older run). */
  assignment?: ModelAssignmentRow[] | null
  /** PSS/E cases only: false when the case was written before load kinds, so every load in it has data-centre
   *  load parameters; null when it has no load to say it of. */
  load_kinds_known?: boolean | null
  /** PSS/E cases only: the gensets that lack a governor or any dynamic model; null when none does. */
  incomplete?: PackIncomplete | null
  /** PSS/E cases only: whether the case holds the campus's capacitor banks and shunt reactors. `left_out`: written
   *  before it could; `none`: the campus has none; `unknown`: the case or its campus cannot be read. */
  shunts?: 'written' | 'left_out' | 'none' | 'unknown'
  /** PSS/E cases only: whether the case is its hour before or after the study's reactive correction, and why, in the
   *  README's words; null for a case written before this was recorded, which is the hour before it. `why`: whole
   *  sentences, before the correction only. `not_installed_mvar`: what the installed equipment is short of the
   *  required range (+ capacitive, - inductive), after it only. `filters`: the harmonic filter branches in the
   *  file, which the reactive check does not count. */
  reactive?: { state: 'before' | 'after'; text: string; why?: string | null; not_installed_mvar?: number | null
    filters?: { name: string; bus: string; q_mvar: number }[] | null } | null
}

/** Why a PSS/E pack gives no frequency result: gensets written without a governor, and without any dynamic model. */
export interface PackIncomplete { no_governor?: string[]; no_dynamics?: string[]; why?: string }

/** `GET /psse`: the latest campus run's PSS/E bundles. `skipped` and `error` say why a run wrote none. */
export interface PsseBundles {
  has_run: boolean
  stale: boolean
  run_at: string | null
  bundles: PsseBundle[]
  skipped: string | null
  error: string | null
  /** How many failing hours have no case (cases exist at the critical hours only); null when none. */
  hours_note?: string | null
  /** The control-settings sheet of the picked intent-comparison row, beside the packs (DC 10a). */
  control_settings: ControlSettingsSheet
}

/** A row status of the control-settings sheet (`control_settings.FORMAT`). */
export type SheetRowStatus = 'set' | 'ok' | 'flagged' | 'not checked' | 'needs EMT'
export const SHEET_ROW_STATUSES: SheetRowStatus[] = ['set', 'ok', 'flagged', 'not checked', 'needs EMT']
export type SheetFile = 'control_settings.csv' | 'control_settings.json'

/** `GET /control-settings`: the picked sheet. `state` is against the latest campus run; `unknown` when either
 *  side does not say (never to be shown as fresh). `error`: a pick that cannot be read (pick the row again). */
export interface ControlSettingsSheet {
  chosen: boolean
  error: string | null
  state: 'fresh' | 'stale' | 'unknown'
  /** Why it is stale or unknown: the run's network or grid code differs, or the compared costs left out the
   *  transformer (`unknown`: cannot be told). */
  state_reason?: 'inputs' | 'transformer_cost' | 'load_power_factor' | null
  intent: string | null
  outcome: string | null
  sheet_ok: boolean | null
  sheet_flag_count: number | null
  chosen_at: number | null
  /** The comparison run the pick came from (`IntentJob.job_id`). */
  job_id: string | null
  status_counts: Partial<Record<SheetRowStatus, number>>
  files: { name: SheetFile; size: number }[]
}

/** One case of the pack read-back judgment; `status` is pass, fail or unknown (not judged). */
export interface EmtJudgmentCase {
  case_id: number | string
  kind: string
  status: string
  detail?: string | null
  /** One row per check; empty when no check could be read, for instance without a result file. */
  rows?: { status: string }[]
}

/** `GET /judgment` and the answer of an EMT results upload: the latest run's stored pack judgment. */
export interface EmtJudgment {
  has_judgment: boolean
  bundle?: string | null
  judged_at?: string | null
  stale?: boolean
  run_stale?: boolean
  cases?: EmtJudgmentCase[]
  status_counts?: Record<string, number>
  /** The read-back header; `plant_ratings` (GC-28) is set only for a pack written with plant ratings, `incomplete`
   *  only for a pack in which a genset has no governor or no dynamic model. */
  header?: { plant_ratings?: string | null; incomplete?: PackIncomplete | null } | null
}

/** One value a PowerFactory (DGS) case could not carry, from the case's manifest. */
export interface PowerFactoryNotWritten {
  element: string
  attribute: string
  reason: string
}

/** A PowerFactory case. The counts are null when its manifest cannot be read. */
export interface PowerFactoryBundle extends PsseBundle {
  not_written: number | null
  pending_verification: number | null
  not_written_items: PowerFactoryNotWritten[]
  pending_items: string[]
}

/** `GET /powerfactory`: as `PsseBundles`; `has_powerfactory` is false for a run made before the export. */
export interface PowerFactoryBundles extends Omit<PsseBundles, 'bundles' | 'control_settings'> {
  has_powerfactory: boolean
  bundles: PowerFactoryBundle[]
}

export interface HistoryRow { iteration: number; need: string; from: string; to: string; check: string; detail: string }
/** `not_judged`: open because two links may be one connection, not because the library has no answer. */
export interface UnresolvedNeed { need: string; reason: string; not_judged?: string }

/** A tolerance of the parallel rules, tagged as every engine figure is. */
export interface TaggedRule { value: number; source: string; note?: string }

/** The rules a unit added next to existing transformers had to meet (plan C13),
 *  written with the run; the panel shows them and does not edit them. */
export interface ParallelScope {
  ratio_tol: TaggedRule
  uk_tol: TaggedRule
  step_tol_pct: TaggedRule
  unknown_vector_group: 'assume_compatible' | 'refuse'
  rating_ratio: string
}

/** One direction's smallest distance to the reactive limit; below 0 the connection is outside it. `import`: the
 *  grid supplies reactive power. With everything in service; the outages are not judged. */
export interface BandDistance {
  direction: 'import' | 'export'
  mvar: number
  period: number
  hour: number
  band_mvar: number
}

/** Who pays the bay of the grid connection, and (plan C13; absent in older runs) the rules
 *  for adding units in parallel, (plan C15; absent in older runs) who moves
 *  the PCC transformer's taps, and (plan C14; absent in older runs) the study
 *  horizon. */
export interface InvestScope {
  /** Smallest distance to the operator's reactive limits (CAP-RESERVE-1), each hour against its own limit. */
  band_distance?: BandDistance[]
  /** Leading reactive demands the campus file leaves out; absent when there are none. `band_distance` lacks them. */
  leading_left_out?: { load: string; mvar: number }[]
  /** Hours at a power the operator's curve does not cover: they have no limit and no distance. */
  band_hours_outside?: number
  pcc_switchgear: 'campus' | 'grid_operator'
  parallel?: ParallelScope
  pcc_tap_control?: PccTapControl
  horizon?: HorizonScope
  /** How many hours the purchases were checked at: every hour of the project (E9-01). */
  hours_total?: number
  /** Fewer than `hours_total` where an hour has no load flow solution. */
  hours_judged?: number
}

/** One transformer's tap in one hour and case of the re-check (plan C15,
 *  `campus_invest_taps.csv`): `moved_by` is the change from the campus file's
 *  position, `ratio_pct` the ratio against the rated one. */
export interface TapRow {
  period: number
  hour: number
  case: string
  transformer: string
  group: string
  tap_pos: number
  ratio_pct: number
  moved_by: number
}

/** The solved hub's own system cost. `per_period` is EUR per year for a
 *  multi-period project; a single-period project has only `total`, as solved. */
export interface HubCost {
  basis: 'per_period' | 'single_period'
  per_period: Record<string, number> | null
  total: number
}

/** What the electrical costs were annualised on (part three, D1a). The rate is
 *  the project's solver config when it has one, else the library's; the price
 *  year is the project's finance inputs' `currency_year` when stated. A year
 *  that differs from the library's is flagged, never converted: the library's
 *  costs stay in `library_price_year` money. */
export interface CostBasis {
  discount_rate: number
  discount_rate_from: 'project solver config' | 'asset library'
  /** The inflation taken out of the project's rate to give `discount_rate`; absent when none was. */
  inflation_rate?: number
  price_year: number
  price_year_from: 'project finance inputs' | 'asset library'
  library_price_year: number
  price_year_mismatch: boolean
  /** The investment case can convert them: a nominal case with a capex escalation (MONEY-YEAR-2).
   *  Absent from a study stored before it. */
  case_converts?: boolean
  currency: string
}

/** The detail of an `unknown` row whose limit the profile does not set (gridspine `NO_LIMIT`). Any other
 *  `unknown` row lacks an input (P_ref, the PCC P, an hour on a side with a limit). */
export const NO_LIMIT_DETAIL = 'The grid code sets no limit for this.'

/** What the grid code requires that no steady-state check can show (status `reported`, never a verdict). */
export interface ReportedRequirement {
  id: string
  requirement: string
  value: string
  status: 'reported'
  detail: string
  clause: string
  source: GridLimit['source']
}

/** One IBR unit at one checked active power against the grid code's per-unit reactive capability curve
 *  (DC 15, gridspine `campus_reactive.IBR_CURVE_COLUMNS`). Generator convention: + the unit delivers.
 *  `reported` is not checked (no rating, or a point the curve does not state), never a pass. */
export interface IbrQCurveRow {
  unit: string
  kind: string
  /** Null on a unit's single no-rating row. */
  p_pu: number | null
  p_mw: number | null
  s_mva: number | null
  q_min_req_mvar: number | null
  q_max_req_mvar: number | null
  available_mvar: number | null
  shortfall_mvar: number | null
  status: 'pass' | 'fail' | 'reported'
  detail: string
  clause: string
  source: GridLimit['source']
  basis: string
}

/** One check at another load power factor: `lower`, or `unity` for the hours where the loads feed in or draw least. */
export interface LoadPfCaseRow {
  case: 'lower' | 'unity'
  check: string
  side: string | null
  status: CheckStatus
  value: number | null
  limit: number | null
  unit: string | null
  worst_period: number | null
  worst_hour: number | null
  worst_case: string | null
  source: string | null
  detail: string | null
  /** The cases of this check without a load-flow solution, and the first of them. */
  unsolved: number
  unsolved_period: number | null
  unsolved_hour: number | null
  unsolved_case: string | null
  /** What a pass takes from the site's own units: Mvar, "inverters" or "generators", and their rating with its source. */
  own_mvar: number | null
  own_units: string | null
  own_rating: string | null
}
/** A load the case moved: its power factor in the study (`pf`) and in the case (`pf_case`). */
export interface LoadPfLoadRow {
  case: 'lower' | 'unity'
  unit: string
  load_kind: string | null
  project_kind: string | null
  pf: number
  pf_case: number
  basis: 'assumed' | 'simulated' | 'stated'
}
/** A load whose reactive demand the project states: the file's power factor and the project's (negative: leading). */
export interface LoadPfDemandRow { unit: string; load: string; pf: number; source: string; pf_project: number; q_leading_mvar: number }
export interface LoadPfResults {
  error?: string
  equipment?: 'bought' | 'as described'
  rows?: LoadPfCaseRow[]
  loads?: LoadPfLoadRow[]
  demands?: LoadPfDemandRow[]
}

export interface CampusResults {
  /** Why some checks are not judged: two links may be one connection. Absent in every other run. */
  links_reason?: string
  selection: SelectedHour[]
  transformers: TransformerSizing[]
  compensation: CompensationSizing[]
  short_circuit: FaultLevel[]
  compliance: ComplianceRow[]
  /** Cases without a load flow solution, null when there is nothing to say. `out`: the shown table names one with
   *  equipment out. `older`: the study had such a case and is from before its table said so. */
  unsolved?: { out: boolean; older: boolean } | null
  /** Names the studies that do not support the campus's switches yet; null when there are none. */
  not_calculated?: string | null
  /** Why a run that was asked to buy bought nothing; null otherwise. */
  purchases?: { error: string } | null
  /** Absent in a run from before every hour was judged. */
  hours?: CampusHours | null
  requirement: Requirement
  /** Needs an RMS study; empty for a run from before it was kept. */
  reported_requirements?: ReportedRequirement[]
  /** Where the campus file and the project have a transformer or cable in different periods, one sentence each. */
  branch_years?: string[]
  /** The checks again at other load power factors (LOAD-PF-1); null for a run from before they were a stage. */
  load_pf?: LoadPfResults | null
  /** The harmonic impedance scan from the PCC (DC-SURFACE-1); null for a run from before it was a stage. */
  harmonic_scan?: HarmonicScan | null
  harmonic_emission?: HarmonicEmission | null
  /** DC review 08: the harmonic filter design after the scan; null for a run from before it was a stage. */
  harmonic_filter?: HarmonicFilterResults | null
  /** Grid-to-process 12b: dips to trips to lost tonnes, and the restart sequence; null for a run from before. */
  dips_restart?: DipsRestart | null
  /** Each IBR unit against the per-unit Q curve (DC 15); null when the grid code has no curve. */
  ibr_q_curve?: IbrQCurveRow[] | null
  /** A run from before the table was kept, held to a grid code with the curve: rerun to add it. */
  ibr_q_curve_not_computed?: boolean
  /** Null throughout when the run did not invest. */
  investment: InvestmentRow[] | null
  /** The purchases are from before every hour was checked (E9-01). */
  investment_out_of_date?: boolean
  cost: CostRow[] | null
  compliance_invested: InvestedComplianceRow[] | null
  history: HistoryRow[] | null
  unresolved: UnresolvedNeed[] | null
  scope: InvestScope | null
  /** How many items the costs leave out; null (absent) when the run did not record it. */
  not_costed?: number | null
  /** Null when the run did not invest. */
  cost_basis?: CostBasis | null
  /** The on-load taps of the re-check and how many hours moved one
   *  (plan C15); null when the run did not invest, absent in older runs. */
  taps?: TapRow[] | null
  /** How many tap positions the run has; `taps` holds the ones that moved furthest. */
  tap_positions?: number | null
  tap_hours_moved?: number | null
}

// ── the joint optimisation (MILP) as a background job (plan C12) ────────────
// `POST /{name}/milp` starts it (202 with the record), `GET /{name}/milp` is the
// record (null when no job has run since the backend started), `POST
// /{name}/milp/cancel` asks it to stop, keeping the least-cost choice.

export type MilpJobState = 'running' | 'done' | 'cancelled' | 'failed'
/** Why the loop ended (`summary.stop`). */
export type MilpStop = 'converged' | 'stalled' | 'delta_floor' | 'max_iter' | 'cancelled' | 'limit' | 'not_held' | 'fallback'

/** The job's record (`campus_electrical_service.start_milp_job`). `iteration`,
 *  `max_iter` and `best_cost` are null until the loop's warm start is solved;
 *  `best_cost` is the cheapest AC-feasible point so far, `c8_cost` the least-cost pick's. */
export interface MilpJobRecord {
  state: MilpJobState
  project: string
  started_at: number
  finished_at: number | null
  iteration: number | null
  max_iter: number | null
  best_cost: number | null
  c8_cost: number | null
  stop: MilpStop | null
  error: string | null
  message: string
}

/** One iteration of the loop (`campus_milp_history.csv`). Iteration 0 is the warm start. */
export interface MilpHistoryRow {
  iteration: number
  cost: number
  feasible: boolean
  accepted: boolean
  worst_violation?: number | null
  worst_lin_error?: number | null
  delta?: number | null
  rho?: number | null
  choice: string
  note?: string | null
  /** The round (E9-01) and how many hours it chose for; absent in an older run. */
  round?: number | null
  hours?: number | null
}

/** Per need, the least-cost choice against the joint one (`campus_milp_comparison.csv`). */
export interface MilpComparisonRow {
  need: string
  c8_choice: string
  milp_choice: string
  c8_annualised_eur_per_a: number
  milp_annualised_eur_per_a: number
}

export interface MilpSummary {
  method: 'milp'
  fallback: boolean
  reason: string
  stop: MilpStop
  c8_cost: number
  milp_cost: number
  c8_feasible: boolean
  iterations: number
  /** Every hour of the project, all of them checked; absent in a run from before E9-01. */
  hours_total?: number
  /** Fewer than `hours_total` where an hour has no load flow solution. */
  hours_judged?: number
  /** The hours the joint choice was made for. */
  hours_in_set?: number
  rounds?: number
  seconds?: number
  limit_rounds?: number
  limit_seconds?: number
  /** The search ended by itself and no need is open, so it confirms the cost (MILP-FRESH-2). */
  finished?: boolean
  /** Why it does not, when a cheaper purchase breaks a limit the search does not know. */
  set_aside?: string
  /** Which method the purchase shown comes from. */
  plant_from?: 'joint' | 'least_cost'
}

/** What the last finished job chose (`run_milp/`). `fallback` is the reason the
 *  least-cost choice was kept, or null. */
export interface MilpResults {
  investment: InvestmentRow[] | null
  cost: CostRow[] | null
  compliance_invested: InvestedComplianceRow[] | null
  history: MilpHistoryRow[] | null
  comparison: MilpComparisonRow[] | null
  /** As in `CampusResults`. */
  not_costed?: number | null
  summary: MilpSummary
  fallback: string | null
  stop: MilpStop
  scope?: InvestScope | null
}

/** One resonance of the scan (`gridspine.static.harmonic_scan.RESONANCE_COLUMNS`). */
export interface HarmonicResonance {
  /** `parallel`: a |Z| peak; `series`: a |Z| minimum (a series capacitor in the PCC's network), its value in `z_peak_ohm`. */
  kind: 'parallel' | 'series'
  /** Only on a campus with switches: the switch position the row was scanned in, `normal` or in words.
   *  `not scanned` is the one row that stands for positions the scan left out: it has a verdict and a
   *  note and no figures (`h_r` is null). */
  position?: string
  case: string
  cap_state: string
  h_r: number
  f_hz: number
  z_peak_ohm: number
  prominence: number
  nearest_order: number
  /** Which orders `nearest_order` is from: "6k±1", "unit spectrum" or "demo unit spectrum". */
  order_set: string
  margin_h: number
  limit_h: number
  /** gridspine `harmonic_scan.judge`: `flag` when closer than the clearance to an order that counts;
   *  `not evaluated` in place of `clear` while two links may be one connection, or while the study has a branch in a
   *  period the project has not (`note` says so). */
  verdict: 'clear' | 'flag' | 'not evaluated'
  assumed: boolean
  note: string | null
}

export interface HarmonicEnvelopePoint {
  h: number
  z_max_ohm: number
  x_min_ohm: number
  x_max_ohm: number
}

/** The scan's result, or `{error}` when it could not run (the run itself still stands). */
export type HarmonicScan =
  | { error: string }
  | { error?: undefined; limit_h: number; limit_source: LimitSource | null; clause: string | null; notes: string[]
      basis: string[]; label: string; resonance: HarmonicResonance[]; envelope: HarmonicEnvelopePoint[]
      /** Over all rows of the run, of which `resonance` holds at most 200: with figures, flagged, not judged,
       *  and how many rows are not sent. Absent on a state from before the rows were limited. */
      resonance_counts?: { found: number; inside: number; open: number; more: number } }

export type HarmonicFilterState =
  'chosen' | 'indicative' | 'no filter needed' | 'not evaluated' | 'no passing set' | 'error'

/** One candidate filter set (`gridspine.static.harmonic_filter.COLUMNS`); a status row (no filter needed, not
 *  evaluated) carries only `verdict`, `note`, `tdd_before_pct`. `verdict`: `chosen`, `pass` (passes, a smaller
 *  set was chosen), `reject`, `unknown` (IEEE 519 unknown or a limit not judged: indicative, never chosen). */
export interface HarmonicFilterRow {
  candidate?: number | null
  kind?: string | null
  bus?: string | null
  vn_kv?: number | null
  q_mvar?: number | null
  branches?: number | null
  tdd_before_pct?: number | null
  tdd_pct?: number | null
  tdd_limit_pct?: number | null
  worst_order?: number | null
  tdd_verdict?: string | null
  /** The harmonic voltage at the connection point with the set in place, against the grid code's limits. */
  voltage_verdict?: string | null
  /** The range of fault levels it is judged over; an end is null when nobody stated it. */
  sk_min_mva?: number | null
  sk_max_mva?: number | null
  not_judged?: string | null
  h_p?: number | null
  resonance_verdict?: string | null
  duty_verdict?: string | null
  verdict: string
  assumed?: boolean | null
  spectrum?: string | null
  note?: string | null
  /** On the chosen set only, and only when sized hours are missing from its reactive balance. */
  hours_left_out?: number | null
  hours_sized?: number | null
  label?: string | null
}

/** One branch of a candidate (`harmonic_filter.BRANCH_COLUMNS`), at nominal C and the worst corner's duty. */
export interface HarmonicFilterBranch {
  candidate: number
  branch: number
  kind: string
  target_order: number
  h_n: number
  quality: number
  q_mvar: number
  c_uf?: number | null
  l_mh?: number | null
  v_rms_ratio?: number | null
  v_peak_ratio?: number | null
  i_rms_ratio?: number | null
  kvar_ratio?: number | null
  c2_v_rated_kv?: number | null
  c2_q_rated_mvar?: number | null
  duty_verdict?: string | null
}

/** One re-scan resonance of a candidate (`harmonic_filter.SCAN_COLUMNS`). */
export interface HarmonicFilterScanRow {
  candidate: number
  corner?: string | null
  case: string
  cap_state?: string | null
  kind: 'parallel' | 'series' | string
  h_r: number
  f_hz: number
  z_peak_ohm: number
  nearest_order: number
  margin_h: number
  limit_h: number
  verdict: string
}

export type HarmonicFilterFreshness = 'fresh' | 'stale' | 'unknown'

/** `results.harmonic_filter`: the design, its freshness against today's inputs, and the record it was read with. */
export interface HarmonicFilterResults {
  /** The pairs of links that may be one connection, when no filter is designed because of them. */
  open_links?: [string, string][]
  state: HarmonicFilterState
  label?: string | null
  /** The stored reason of a design that could not run (`state: error`). */
  error?: string
  rows: HarmonicFilterRow[]
  branches: HarmonicFilterBranch[]
  scan: HarmonicFilterScanRow[]
  /** The chosen set's |Z| envelope, nominal C: empty without a chosen set. */
  envelope: HarmonicEnvelopePoint[]
  record_sha256?: string
  freshness?: HarmonicFilterFreshness
  changed?: string[]
  /** With `freshness: unknown`. */
  reason?: string
}

/** One row of `campus_harmonics.csv` (gridspine `campus_study.harmonics_campus`): `poc` rows (the campus PCC,
 *  and a "with background" one when a measurement was used) and `unit` rows per harmonic source. */
export interface HarmonicEmissionRow {
  level: 'poc' | 'unit'
  poc?: string | null
  /** The element's class (Load, Link, ...); absent in runs from before E6-03. */
  component?: string | null
  unit?: string | null
  label?: string | null
  /** The sources without inputs at a connection point, as the run's table holds them: "[]" for none. */
  no_input_units?: string | string[] | null
  /** Where a source's spectrum comes from: "declared linear" for one that emits nothing. */
  spectrum_source?: string | null
  u_h_pct?: Record<string, number> | string | null
  thd_pct?: number | null
  thd_limit_pct?: number | null
  worst_order?: number | null
  worst_u_h_pct?: number | null
  worst_limit_pct?: number | null
  failing_orders?: string | number | null
  verdict?: 'pass' | 'fail' | 'unknown' | null
  note?: string | null
  assumed?: boolean | null
}

/** What the run took for the background harmonics at the PCC. */
export type HarmonicBackground =
  | { status: 'none' }
  | { status: 'used'; citation: string }
  | { status: 'unusable'; reason: string }

/** The emission screen, or `{error}` when it could not run. */
export type HarmonicEmission =
  | { error: string }
  | { error?: undefined; background: HarmonicBackground; label: string; rows: HarmonicEmissionRow[] }

/** One element of the TSO list the upload could not screen: its line in the file and why, in words. */
export interface ContingencyUnmatched { contingency_id: string; line: number; element: string; reason: string; reason_text: string }

/** The upload report of a TSO contingency list (GC-26): cases matched to the campus, and what was left out. */
export interface ContingencyReport { matched: number; excluded: unknown; unmatched: ContingencyUnmatched[] }

/** GET/PUT `.../contingency-list`: the stored list's record, or `{has_list: false}`. */
export type ContingencyList =
  | ({ has_list: false } & ContingencyOutOfDate)
  | ({ has_list: true; filename: string; format: 'con' | 'csv'; uploaded_at: string; report: ContingencyReport } & ContingencyOutOfDate)

/** Set by GET only, with the planning row's own sentence, when the latest run screened another list than the stored one. */
export interface ContingencyOutOfDate { out_of_date_note?: string }

/** GET `.../background-harmonics`: the stored field measurement at the PCC. */
export type BackgroundHarmonics =
  | { has_background: false }
  | { has_background: true; source: string; measured_on: string; filename: string | null; orders: number
      poc: string; uploaded_at: string; in_latest_run: boolean }

/** The restart, ride-through and motor fields of a process unit, as the run read them. */
export type DipsRestartField = 'ride_through_curve' | 'restart_time_h' | 'motor_kw' | 'start_method' | 'i_start_pu'
export type DipsRestartInputs = Record<DipsRestartField, string | number | null>

/** One row of `campus_dip_trips.csv` (gridspine `campus_study.restart_campus`): `class` rows per unit and dip
 *  class, `unit` rows with the expected lost tonnes a year, one `total` row. */
export interface DipTripRow {
  level: 'class' | 'unit' | 'total'
  unit?: string | null
  depth_pct?: number | null
  duration_s?: number | null
  count_per_year?: number | null
  trips_per_year?: number | null
  restart_time_h?: number | null
  rate_tph?: number | null
  mass_pull?: number | null
  lost_t_per_trip?: number | null
  lost_t_per_year?: number | null
  /** class rows: trips | rides | unknown; unit rows: known | unknown. */
  verdict?: string | null
  dip_stats_source?: string | null
  rate_basis?: string | null
  mass_pull_basis?: string | null
  incomplete?: boolean | null
  unknown_count?: number | null
  known_count?: number | null
  note?: string | null
}

/** One row of `campus_restart.csv`: per `transition` (trip, island), `unit` rows, timeline `event` rows and one
 *  `total` row. */
export interface RestartRow {
  level: 'unit' | 'event' | 'total'
  transition: 'trip' | 'island'
  unit?: string | null
  tier?: string | null
  block?: number | null
  pickup_s?: number | null
  full_rate_s?: number | null
  t_s?: number | null
  event?: string | null
  du_pct?: number | null
  start_verdict?: string | null
  lost_wait_t?: number | null
  lost_restart_t?: number | null
  lost_t?: number | null
  /** unit/event rows: ok | fail | unknown. */
  verdict?: string | null
  fail_count?: number | null
  unknown_count?: number | null
  lower_bound?: boolean | null
  limit_pct?: number | null
  limit_clause?: string | null
  sk_mva_source?: string | null
  assumed?: boolean | null
  note?: string | null
}

/** The dip and restart screens, or `{error}` when they could not run (the run itself still stands). */
export type DipsRestart =
  | { error: string }
  | { error?: undefined; inputs: Record<string, DipsRestartInputs>; dip_label: string; restart_label: string
      basis: string[]; dip_trips: DipTripRow[]; restart: RestartRow[]
      /** Units whose restart, ride-through or motor field changed since the run. */
      out_of_date: string[] }

export interface CampusMilp {
  status: MilpJobRecord | null
  results: MilpResults | null
  /** The least-cost run it was made from has changed since, or `only_rules_changed`. */
  stale: boolean
  /** Out of date although that run has not changed: the app now solves it more accurately. */
  only_rules_changed?: boolean
}

/** What the campus file holds differently from the island settings, or why an edit did not reach it. */
export interface IslandNote {
  /** The unit's name, or "requirements". */
  unit: string | null
  /** The setting; null for a unit's whole control block. */
  field?: string | null
  settings?: number | string | boolean | (number | string)[] | null
  campus?: number | string | boolean | (number | string)[] | null
  /** Instead of a setting: why nothing was carried over. */
  reason?: string
}

/** A value that the project states as infinite, so that the campus page leaves it out. */
export interface InfiniteValue {
  what: 'reactive_demand' | 'demand' | 'size' | 'hours' | 'length' | 'resistance' | 'reactance' | 'susceptance'
    | 'efficiency' | 'lowest_limit' | 'voltage' | 'fault_level'
  name: string
}

export interface CampusState {
  campus_yaml: string | null
  /** `{element name: load kind}`: what the project knows of a load whose campus file does not state its kind. */
  site_load_kinds?: Record<string, string>
  /** The reactive demand the project states on a load now, by element name; `pf` is at its peak MW, negative when leading. */
  site_load_demands?: Record<string, SiteLoadDemand>
  /** The loads of which the project gives no reactive demand and no power factor now. */
  site_loads_open?: string[]
  /** What a draft made now would take from the project and its solve, by section, element name and field. */
  site_values?: SiteValues
  /** The file's units that the project no longer has, or that its last solve no longer builds, by element name. */
  site_missing?: SiteMissing
  /** The values of the project that are infinite and so left out here. */
  site_infinite?: InfiniteValue[]
  skipped: string[]
  island_notes?: IslandNote[]
  /** Why the run does not describe the island settings of now; null when it does. */
  island_out_of_date?: string | null
  profiles: Record<string, string>
  settings: CampusSettings | null
  results: CampusResults | null
  stale: boolean
  /** The run is from before the sizing judged every hour; it reads stale too. */
  chosen_hours_only?: boolean
  /** The run's grid-code profile was published again with other content since (SCORECARD-STALE-1). */
  grid_code_changed?: boolean
  /** Null, with `hub_cost_reason`, when the hub's cost cannot be computed. */
  hub_cost: HubCost | null
  hub_cost_reason: string | null
  /** How many purchased items the last investment run offers as extra owner assets. */
  owner_assets_count?: number | null
  /** The campus has switches, which the purchases do not support yet: the counts are no zero need. */
  owner_assets_not_calculated?: boolean
  /** Which result those owner assets come from (owner decision 2026-10-12): the joint
   *  optimisation when it is fresh and found its own choice, else the least-cost run;
   *  null when there are none. */
  owner_assets_method?: 'milp' | 'least_cost' | null
  /** Why the investment case refuses that run's table; null when it reads. Absent from an older backend. */
  owner_assets_error?: string | null
  /** How many needs that same run could not meet; they are passed to the investment case,
   *  which flags the case (owner decision 2026-10-13). */
  owner_assets_unresolved?: number
  /** No joint optimisation confirms their cost (MILP-FRESH-2); null when there are none. */
  owner_assets_preliminary?: boolean | null
  /** Those of them that are not judged: two links may be one connection, or no reactive limit is known. */
  owner_assets_not_judged?: number
  /** The joint optimisation's job and results (plan C12). */
  milp?: CampusMilp
  /** A study run is going on in the backend now (its own request, another
   *  tab's, the copilot's, or the joint optimisation's least-cost run): the
   *  results are the previous run's until it ends. Absent from an older backend. */
  run_in_progress?: boolean
  /** The project's latest campus run job (E2E demo plan 2026-10-14, D1): null
   *  when none has run since the backend started. */
  run_job?: CampusRunJob | null
}

export type SiteMissing = Record<string, 'removed' | 'unbuilt'>
export type SiteValues = Record<string, Record<string, Record<string, { value: number; source: 'result' | 'project' | 'calculated' }>>>
export interface SiteLoadDemand { pf: number; p_mw: number; q_mvar: number; q_leading_mvar: number; /** Typed as a power factor on the load. */ typed?: boolean }

/** The run's stages, as the backend names them (`RUN_STAGES`), then `done`. */
export type CampusRunStage = 'prepare' | 'rank' | 'island_checks' | 'cuts' | 'size' | 'harmonic_scan' | 'voltage_stability' | 'dips_restart' | 'ssti_screens' | 'planning' | 'strength' | 'invest'
  | 'gfm_settings' | 'done'

/** The campus run's solve-queue job, with the stage it reached. */
export interface CampusRunJob {
  id: string
  kind: 'campus'
  status: 'queued' | 'running' | 'completed' | 'failed' | 'aborted' | 'interrupted'
  position: number | null
  error: string | null
  enqueued_at: number
  started_at: number | null
  finished_at: number | null
  stage?: CampusRunStage | null
  stage_done?: number | null
  stage_total?: number | null
  /** The hours done and to do of a stage that runs hour by hour; in the cuts and the settings search, the events. */
  hours_done?: number | null
  hours_total?: number | null
}

export const isActiveRun = (j: CampusRunJob | null | undefined): boolean =>
  j != null && (j.status === 'queued' || j.status === 'running')

/** The asset library: the project's copy, else the shipped default. */
export interface AssetLibrary { yaml: string; is_default: boolean }

/** A switchgear bay of the library at one voltage level (`services/campus_bay_ratings.py`). */
export interface BayLevel {
  vn_kv: number
  /** Null: not set, or not the same in every entry of this voltage (`differs`). */
  i_rated_a: number | null
  source: string | null
  differs: boolean
  /** One per short-circuit rating the library has at this voltage. */
  prices: BayPrice[]
}
export interface BayPrice {
  /** The library's entry. */
  id: string
  ik_rated_ka: number
  price_eur: number
  source: string
  /** This price is still the shipped one, for a rated current that is now higher or lower; null otherwise. */
  still_library: 'higher' | 'lower' | null
}
export interface SwitchgearBays { levels: BayLevel[]; not_priced_kv: number[]; price_year: number; currency: string }
/** Only what changes; null is an empty or unreadable field, which the backend refuses in words. */
export interface BayChanges {
  levels: { vn_kv: number; i_rated_a: number | null }[]
  prices: { id: string; price_eur: number | null }[]
}

// ── the project's own grid codes (plan C10) ─────────────────────────────────
// `/api/campus-electrical/{name}/grid-codes/*`, wrapping
// `services/campus_grid_code_service.py`. A document is uploaded and kept in
// the project; the copilot drafts a profile from it; a person confirms each
// limit against its quote; the draft is then published for the study.

export type LimitSource = 'code' | 'assumed' | 'extracted'

/** One limit of a profile. A band carries kv_min/kv_max and v_min/v_max, the
 *  reactive range and the rapid voltage change a `value`, the campus band
 *  v_min/v_max. `page` and `quote` come with an extracted limit. */
export interface GridLimit {
  value?: number
  kv_min?: number
  kv_max?: number
  kv_max_inclusive?: boolean
  v_min?: number
  v_max?: number
  clause: string
  source: LimitSource
  page?: number
  quote?: string
}

export interface GridCodeProfile {
  title: string
  voltage_bands: GridLimit[]
  q_range_demand: GridLimit
  rvc_limit_pct: GridLimit
  campus_voltage?: GridLimit
  /** The infrequent tier of a two-tier rapid-voltage-change limit, %. */
  rvc_limit_infrequent_pct?: GridLimit
  /** A P-dependent Q band at the PCC: `points` [p_pu, q_min_pu, q_max_pu], per unit of P_ref. */
  q_capability_pq?: GridLimit & { points: [number, number, number][] }
  pf_min_lagging?: GridLimit
  pf_min_leading?: GridLimit
  /** Total harmonic voltage distortion at the PCC, % of the fundamental. */
  thd_limit_pct?: GridLimit
  /** Harmonic voltage limits per order at the PCC: `orders` {h: % of the fundamental}. */
  harmonic_limits_pct?: GridLimit & { orders: Record<string, number> }
  /** Short-term and long-term flicker severity limits at the PCC. */
  /** Resonance clearance, in harmonic orders, the scan needs from each order that counts. */
  harmonic_resonance_clearance_h?: GridLimit
  pst_limit?: GridLimit
  plt_limit?: GridLimit
  /** Negative-sequence voltage unbalance at the PCC, % of the positive sequence. */
  unbalance_limit_pct?: GridLimit
  /** The current-distortion standard whose tables give the TDD limits (`ieee519-2014`). */
  current_tdd_standard?: Omit<GridLimit, 'value'> & { value: string }
  /** Each generating unit's reactive capability: `points` [p_pu, q_min_pu, q_max_pu], per unit of the unit's
   * rated P, + = the unit delivers (over-excited). Not the PCC band above. */
  q_capability_unit?: GridLimit & { points: [number, number, number][] }
  /** Voltage-control deadband, % of nominal voltage either side. Reported, never checked. */
  voltage_deadband_pct?: GridLimit
  angle_limit_deg?: GridLimit
  /** Least P–V real-power margin at the PCC, % of the planned import (screening). */
  pv_margin_min_pct?: GridLimit
  /** Least Q–V reactive margin at the PCC, Mvar (screening). */
  qv_margin_min_mvar?: GridLimit
  document?: { sha256: string; filename: string; title: string }
}

export interface GridCodeSummary {
  id: string
  title: string
  /** Limit paths still tagged `extracted`. */
  unconfirmed: string[]
  /** The uploaded document's sha256, or null. */
  document: string | null
  error?: string
}

export interface GridCodeDocument {
  id: string
  sha256?: string
  filename: string
  size: number
  uploaded_at: string
  pages: number
  /** The pages the upload selected (`1-40,120-180`); absent when the whole file is read. */
  page_ranges?: string
}

/** `GET /grid-code-setting`. An unreadable setting reads `source: 'set'`, `missing: true`, `id: null` and
 *  names the problem in `unreadable`. */
export interface GridCodeSetting {
  id: string | null
  title: string | null
  source: 'set' | 'last_run' | 'default'
  missing: boolean
  unreadable: string | null
  process: string | null
  trgc: boolean
}

export const GRID_CODE_SETTING_KEY = (project: string) => ['campus-grid-code-setting', project] as const

export interface GridCodeList {
  shipped: Record<string, string>
  published: GridCodeSummary[]
  drafts: GridCodeSummary[]
  documents: GridCodeDocument[]
  extraction_available: boolean
}

/** `quote_found` is null when the document has been deleted. */
export interface QuoteCheck { quote_found: boolean | null; found_on_page: number | null }

export interface GridCodeReview {
  document: string
  model: string
  extracted_at: string
  /** Top-level keys the document did not state, such as `voltage_bands`. */
  filled_from_template: string[]
  limits: Record<string, QuoteCheck>
}

export interface GridCodeDraft {
  id: string
  yaml: string
  profile: GridCodeProfile
  review: GridCodeReview | null
  unconfirmed: string[]
  document: GridCodeDocument | null
}

// ── the island study (campus island plan, I9a) ──────────────────────────────

export type IslandScenario = 'ups_bridged' | 'seamless' | 'planned'
export const ISLAND_SCENARIOS: IslandScenario[] = ['ups_bridged', 'seamless', 'planned']
export type IslandSource = 'measured' | 'datasheet' | 'assumed' | 'user'
/** Every number in the sidecar is `{value, source}`. */
export interface Tagged<T = number> { value: T; source: IslandSource }

/** The island sidecar as written (`island_config.json`), validated by the
 *  backend's schema on save. Only the fields the form edits are typed. */
export interface IslandConfig {
  units: Record<string, { kind: string; control?: string; governor?: string; [k: string]: unknown }>
  requirements: {
    scenarios: IslandScenario[]
    linearised_uc?: boolean
    fuel_pipeline_holds?: boolean
    [k: string]: unknown
  }
}

/** The report's groups, in the plan's order (I9). */
export type IslandGroup = 'inputs' | 'study' | 'hours' | 'static' | 'frequency'

export interface IslandTable {
  id: string
  group: IslandGroup
  title: string
  /** The model behind the table's verdicts. */
  model: string
  /** "Screening, not a certificate: ..." on every table (plan I9). */
  caveat: string
  columns: string[]
  rows: unknown[][]
  /** Indexes into `rows` of the rows resting on an assumed value. */
  assumed_rows: number[]
  /** The sentence naming the cable resistance basis of an island load flow,
   *  shown as the whole line; present only when a cable has `r_basis`
   *  (LG-05, GK A R3). */
  cable_r_basis?: string
  /** That the verdicts rest on chosen hours only; on the group's "what fails" table. */
  hours_note?: string
  /** A sentence on how to read the table, shown above it (below a summary). */
  note?: string
}

export interface IslandReport { caveat: string; tables: IslandTable[]; missing: string[] }
export interface IslandState {
  config: IslandConfig | null
  study: Record<string, unknown> | null
  /** When the study was written (UTC, ISO 8601); null without one. Absent from a server that predates it. */
  study_at?: string | null
  /** Why the island study does not run on this project (it is staged); null when it does. */
  study_refusal?: { error_kind: string; message: string; years: number[] } | null
  /** That the stored settings hold nothing the app can read; `config` is then null. */
  config_unreadable?: string | null
  /** Which gensets the site's fuel tank serves, in words, where that is not all of them; null otherwise. */
  fuel_tank_use?: string | null
  /** The sidecar's revision, sent back as `base` on a PATCH; null without one. */
  revision?: string | null
}

/** A partial island edit: plain values (the server sets each number's source). */
export interface IslandPatch {
  requirements?: Record<string, unknown>
  units?: Record<string, Record<string, unknown>>
}

// ── the frequency cuts (campus island plan, I7; owner Q6: manual) ───────────

export type CutKind = 'inertia' | 'headroom_up' | 'headroom_down' | 'droop_gain'

/** One cut the last campus run proposes (gridspine `campus_freq_cuts.csv`),
 * with whether the hub LP can take it and, when it can, its primal estimate. */
export interface ProposedCut {
  period: number
  hour: number
  scenario: string
  event: string
  kind: CutKind
  required: number | 'inf'
  current: number | null
  delta: number | 'inf' | null
  unit: string
  binding: string | null
  derivation: string | null
  heuristic: boolean
  feasible: boolean
  note: string | null
  applicable: boolean
  reason: string
  candidate: string | null
  added_mw: number | null
  /** Per year: investment and fixed O&M. */
  estimate: number | null
  label: string
  /** What the figure alone does not say (no cost entered, beyond the unit's limit, why there is none). */
  estimate_note?: string
}

/** A cut the hub solve reads (`island_cuts.json`). */
export interface AppliedCut { period: number; hour: number; scenario: string; kind: CutKind; required: number }

/** What a trial brought up to the re-solved hub in the campus file. */
export type RefreshedRating =
  | { unit: string; field: 'p_mw' | 's_mva' | 'e_mwh'; from: number | null; to: number }
  | { unit: string; added: true }
  | { unit: string; added: false; reason: string }
  | { unit: string; built: false; reason: string }

export interface CutTrial {
  trial: number
  added: AppliedCut[]
  /** The round a new search starts with: solved without the cuts of before. */
  without_cuts?: boolean
  objective: number | null
  refreshed?: RefreshedRating[]
  verdict: string
  /** What the verdict was read from; absent on an older trial, whose stored "pass" only meant that no cut was proposed. */
  judged?: { passes?: boolean; results: number; not_judged: string[] }
}

/** One GFM converter's settings (gridspine `gfm_tuning._settings_of`). */
/** A null value: the engine's was not finite (an unrated unit's i_max pu, say). */
export interface GfmUnitSettings {
  droop_pct: number | null
  i_max_pu: number | null
  H_equivalent_s: number | null
  tau_f_s?: number | null
  H_v_s?: number | null
}

export type GfmStatus = 'unchanged' | 'recommended' | 'not_achievable' | 'incomplete' | 'nothing_checked'

/** gridspine's `campus_gfm_settings.json` (GFM-b), as written, plus `applied` once applied. */
export interface GfmRecommendation {
  label: string
  ledger: string[]
  status: GfmStatus
  /** Where a pass holds when not every hour could be checked, in words that follow "pass with margin"; '' or absent: every hour. */
  hours_limit?: string
  /** Events that fail and that the search does not cover, as a sentence; absent: none. */
  left_out?: string
  achievable: boolean | null
  changed: boolean
  settings: Record<string, { model: string; current: GfmUnitSettings; recommended?: GfmUnitSettings }>
  cases: { key: string; ok_before: boolean; binding_before: string; ok_after: boolean | null; binding_after: string }[]
  /** `delta` null: no finite amount helps (a collapse: the island needs a former). */
  capacity: { case: string; kind: string; delta: number | null; unit: string; binding: string; derivation: string;
              feasible: boolean; note: string }[]
  /** Not rendered. A null worst with `ok` false is a collapse; with `ok` null, the model was skipped (`note`). */
  comparison: { unit: string; model: string; worst_rocof0_hz_per_s: number | null; worst_rocof_hz_per_s: number | null;
                worst_nadir_hz: number | null; ok: boolean | null; note: string | null }[]
  simulations: number
  max_simulations: number
  margin: number
  allow_i_max: boolean
  notes: string[]
  excluded: string[]
  /** Before #310's review the record sat here; it is now `GfmSettingsState.applied`. */
  applied?: GfmApplied
}

/** The last apply's record while the hub has not been re-solved since. */
export interface GfmApplied { at: number; changes: GfmChange[]; hub_resolve_needed: boolean }

export interface GfmChange { unit: string; pypsa_name: string; field: string; from: number | null; to: number }

/** `GET …/island/gfm-settings`: the UX ResultState names. */
export interface GfmSettingsState {
  state: 'not_run' | 'ready' | 'stale'
  reason: string
  recommendation: GfmRecommendation | null
  /** Outlives the recommendation (a campus run removes it); null once the hub is re-solved and saved. */
  applied?: GfmApplied | null
  /** Whether the solver settings have island constraints on now; absent from a server that predates it. */
  island_rows_now?: boolean
  /** When the recommendation was made (UTC, ISO 8601); null without one. Absent from a server that predates it. */
  recommended_at?: string | null
}

/** One converter's proposed grid-connected control (gridspine `control_strategy.COLUMNS`).
 *  `unit` is the campus unit id. Nulls are the engine's non-finite values. */
export interface ControlStrategyRow {
  unit: string
  bus: string
  escr_worst: number | null
  band: 'very_weak' | 'weak' | 'moderate' | 'strong'
  near_edge: boolean
  /** gfm_vsm, gfm_droop, gfl_fw, gfl_qu or load. */
  mode: string
  q_mode: string | null
  q_droop_pct: number | null
  gfm_droop_pct_range: [number, number] | null
  h_s_range: [number, number] | null
  i_max_pu: number | null
  rules: string[]
  sources: string[]
  note: string
  /** The project element the unit is (null when the network has no single class for it); the unit name links only when both are set. */
  pypsa_name?: string | null
  component?: string | null
}

/** The PoC summary: its effective strength before any grid-forming unit and with the proposal
 *  (null: no grid-following source left to divide by). */
export interface ControlStrategyPoc {
  bus: string
  escr_eff_before: number | null
  escr_eff_after: number | null
  gfm_units: string[]
  note: string
}

export interface LossVerdict {
  verdict: 'passes' | 'fails' | 'not_judged'
  /** A key of the server's WORDS (services/control_strategy_loss.py). */
  cause: 'passes' | 'fails' | 'fails_part' | 'no_check' | 'settings' | 'part' | 'earthing' | 'planned_only' | 'always_open' | 'gaps' | 'out_of_date'
  reason: string
}

/** `GET …/island/control-strategy` (DC 12 slice 12b): the proposal from the last campus run's grid strength. */
export interface ControlStrategyState {
  state: 'not_run' | 'stale' | 'unknown' | 'not_evaluated' | 'incomplete' | 'ready'
  reason: string
  /** Why the last run has no grid-strength result (state `not_evaluated`), else null. */
  cause: 'no_connection' | 'unmarked_connection' | 'open_connection' | 'no_converter' | 'failed' | 'no_results' | null
  label: string
  rows: ControlStrategyRow[]
  poc: ControlStrategyPoc | null
  /** The effective strength per grid-following bus with the proposal (worst single grid-forming unit out). */
  escr_eff: Record<string, number | null>
  reachable: boolean | null
  ledger: string[]
  /** The buses with no worst-case fault level (state `incomplete`). */
  missing: string[]
  /** Why the grid strength was not judged at all: links that may be one connection (state `incomplete`). */
  not_judged?: string
  k_gfm_assumed: string[]
  /** The buses that an outage cuts off from the grid. */
  cut_off: { bus: string; outages: string[] }[]
  /** What the last run's island check found for those outages; null without one. */
  loss: (LossVerdict & { outages: string[]; current: LossVerdict }) | null
  /** The values from before the last apply, when the study after it fails this loss; else null. */
  applied: { at: number | null; before: Pick<LossVerdict, 'verdict' | 'cause'> | null; rows: EditCardRow[] } | null
  basis?: unknown
}

export interface ControlStrategyChange {
  unit: string; pypsa_name: string; field: string; from: unknown; to: unknown; source?: string
}

export interface IslandCuts {
  limit: string
  max_trials: number
  proposed: ProposedCut[]
  applied: AppliedCut[]
  trials: CutTrial[]
  /** Which site the applied cuts were found for; null without cuts. `note` is the server's sentence. */
  origin?: { state: 'this_site' | 'earlier_site' | 'unknown', changed: string[], note: string | null } | null
  /** Applying starts a new search: the site is first solved without the applied cuts. */
  new_search?: boolean
  /** Why a campus with switches gets no proposed cuts. */
  not_calculated?: string | null
}

export type CutJobState = 'running' | 'done' | 'cancelled' | 'failed'

export interface CutJobRecord {
  state: CutJobState
  /** A new search is in its first round, which solves without the earlier cuts. */
  without_cuts?: boolean
  started_at: number
  finished_at: number | null
  trials: number
  max_trials: number
  stopped: string | null
  error: string | null
  message: string
}

/** The island study solves the project several times: give it the run's time. */
export const ISLAND_STUDY_TIMEOUT_MS = 900_000

const quiet = { skipErrorToast: true } as const

/** A study run is one synchronous request: seconds to minutes of AC load flows
 *  (18 to 31 s on a realistic campus at 3 hours per criterion, growing with the
 *  hours), and starting the joint optimisation makes that run first unless a
 *  fresh one exists. The client's 30 s default would abandon the request while
 *  the backend finishes and saves the run, so these calls override it, as the
 *  bundle download and import do (`projects.ts`). */
// ── The grid-readiness scorecard (DC grid readiness 02) ─────────────────────

export type GridReadinessVerdict = 'pass' | 'warn' | 'fail' | 'unknown'

/** Where a row's input is edited: the project flow's target shape. */
export interface GridReadinessTarget {
  section: string
  panel: string | null
  component: string | null
  entity: string | null
  field: string | null
}

export interface GridReadinessRow {
  id: string
  requirement: string
  limit: number | string | null
  unit: string | null
  source: string
  project_value: number | string | Record<string, unknown> | null
  /** frequency_support under a set architecture (DC 03): each service's units, rendered folded, then `value_rest`. */
  sources?: GridReadinessServiceSource[]
  value_rest?: string | null
  verdict: GridReadinessVerdict
  assumed: boolean
  /** The rapid-voltage-change and flicker rows only (AS-18): the point-of-connection X/R is the assumed default. */
  xr_assumed?: boolean
  note: string | null
  section: string
  target: GridReadinessTarget
  /** DC 03: the value at the PoC once the battery/UPS has smoothed, judged by
   *  the row's own limit; present only with an AI-training load and a
   *  committed battery/UPS. The row's `verdict` stays before mitigation. */
  after_battery?: GridReadinessAfter
  /** The ramp, oscillation and SCR rows only (DC 03 slice 6): the user's own
   *  limit (null when not set) and what a reset returns to. */
  setting?: GridLimitSetting
  /** The harmonic row only (grid-to-process issue 17): the screen's figures at the PoC. */
  harmonics?: GridReadinessHarmonics
  /** The flicker row only (grid-to-process issue 17): the screen's figures at the PoC. */
  flicker?: GridReadinessFlicker
  /** The P–V/Q–V rows only (study harness 18): the value is a lower bound (the sweep did not reach the
   *  nose or the Q–V minimum), shown as "≥ x". */
  project_value_is_lower_bound?: boolean
}

/** A row the scorecard leaves out for this project, with why (study harness 18: P–V/Q–V off-grid). */
export interface GridReadinessExcluded { id: string; requirement: string; reason: string }

export interface GridReadinessFlicker {
  sk_mva: number
  pst: number | null
  plt: number | null
  pst_limit: number | null
  plt_limit: number | null
  no_input_units: string[]
  outside_range_units: string[]
}

export interface GridReadinessHarmonics {
  sk_mva: number
  thd_pct: number | null
  worst_order: number | null
  worst_u_h_pct: number | null
  failing_orders: number[]
  /** The first five names; the count is of all. */
  no_input_units: string[]
  no_input_count?: number
  demo_spectrum_units: string[]
  demo_spectrum_count?: number
}

export type GridLimitItem = 'connection_ramp' | 'oscillation' | 'fault_level'
export type GridLimitSource = 'code' | 'datasheet' | 'measured' | 'assumed'

export interface GridLimitSetting {
  item: GridLimitItem
  user: { value: number | null; source: GridLimitSource; note: string; set_at?: string } | null
  default: { value: number | null; source: string; origin: 'template' | 'placeholder' | 'pq_profile'; title?: string }
}

export interface GridReadinessAfter {
  value: number | null
  verdict: GridReadinessVerdict
  rule: Record<string, unknown>
  units: string[]
  /** Each unit's kind and assumed response latency from its control preset,
   *  and where the unit is (DC 03 slice 5). */
  unit_detail?: GridReadinessAfterUnit[]
  note: string
}

export interface GridReadinessAfterUnit {
  unit: string
  kind: string | null
  latency_s: number | null
  /** A UPS's walk-in (its share reaches the grid over it); null for a battery. */
  walk_in_s?: number | null
  basis: string
  target: GridReadinessTarget
}

/** This profile against the last campus run's (SCORECARD-STALE-1); null without a run that kept it. */
export interface GridCodeSinceRun {
  run_profile: string
  run_profile_title: string | null
  status: 'same' | 'changed' | 'other_profile'
}

export interface GridReadiness {
  schema: number
  profile: { id: string; title: string | null; error: string | null; since_run?: GridCodeSinceRun | null }
  template_id: string | null
  envelope: boolean
  rows: GridReadinessRow[]
  /** Rows that do not apply to this project, outside the summary counts. */
  excluded?: GridReadinessExcluded[]
  /** Walkthrough 04: "live" reads the loaded network (unsaved edits included); "out_of_date" read the
   *  saved file because a run held the network; "saved" when the project is not loaded. Absent from an older server. */
  network?: 'live' | 'saved' | 'out_of_date'
  summary: Record<GridReadinessVerdict, number> & { assumed: number; red_flags: number
    /** Rows that fail or warn before mitigation and pass after the battery/UPS (DC 03). */
    pass_after_mitigation?: number }
  basis: string
  /** The one grid-readiness count (coherence 07), built once by the backend: the scorecard's own rows
   *  before the run, the campus run's PCC grid checks after it, and the sentences every reader shows. */
  count: GridReadinessCount
}

export interface GridReadinessCount {
  before_run: { red_flags: number; unknown: number; assumed: number; pass: number
    pass_after_mitigation: number; total: number }
  /** Figures are null until a run is read: not judged is never 0. */
  after_run: { state: 'not_run' | 'ready' | 'stale' | 'unreadable'; pass: number | null; judged: number | null
    without_limit: number | null; not_checked: number | null }
  text: { guided: string; expert: string; headline: string }
}

/** The data-centre backup setting (DC 03): `eh_template.json` `dc_load.spec.backup`. */
export type DcBackupMode = 'genset' | 'bess' | 'hybrid'
export interface DcBackupSetting { mode: DcBackupMode; autonomy_h?: number; [k: string]: unknown }

/** One leg's outage proof: the islanded re-dispatch over the window. */
export interface DcBackupProof {
  verdict: 'pass' | 'fail' | 'not_shown'
  reason?: string | null
  strings_in_service: number
  window_unserved_mwh: number | null
  on_grid_unserved_mwh: number | null
  /** The genset MW this proof dispatched (the fleet its cost leg prices). */
  genset_fleet_mw?: number
  /** The spare gensets this proof took out, and the MW left running (E4-20). */
  gensets_out?: { name: string; mw: number; units: number }[]
  genset_in_service_mw?: number
  gensets_out_notes?: string[]
  /** The window this verdict is for: the worst of those tried. */
  window?: DcBackupWindow
  /** Names the investment periods too short for the outage, in which nothing was tried. */
  not_tried_note?: string
  /** The other windows tried, one or two in each investment period. */
  other_windows?: {
    period: number | 'ALL'
    window_first: string
    verdict: DcBackupProof['verdict']
    window_unserved_mwh: number | null
    /** The period has no critical load, so this window tested nothing. */
    no_critical_load?: boolean
  }[]
}

export interface DcBackupWindow { period?: number | 'ALL'; first: string; hours: number; snapshots: number; energy_mwh: number }

/** POST /campus-electrical/{name}/dc-backup/assess: sizing, window, both proofs, cost delta. */
export interface DcBackupAssessment {
  mode: DcBackupMode
  verdict: DcBackupProof['verdict']
  /** The chosen mode's proof window (hybrid: the shortfall window). */
  window: DcBackupWindow
  /** Both windows: the critical load's, and in hybrid the (critical − firm gensets)⁺ one. */
  windows?: { critical: DcBackupWindow; shortfall?: DcBackupWindow }
  sizing: {
    strings_n: number; strings: number; string_mw: number; redundancy: string
    /** Nameplate MWh (up-sized for fade); usable is per string after the depth-of-discharge window. */
    e_mwh: number; e_usable_mwh_per_string: number
    shortfall_mw: number; critical_peak_mw: number; firm_genset_mw: number
  }
  proofs: Partial<Record<DcBackupMode, DcBackupProof>>
  cost: {
    years: number; discount_rate: number; currency?: string | null; money_year?: number | null
    delta: number | null; npv_genset: number | null; npv_chosen: number | null
    lines: { leg: string; line: string; unit: string; npv: number }[]
    inputs: { key: string; value: unknown; unit?: string; assumed?: boolean }[]
  }
  notes: string[]
  /** The mode the saved network was built in. A Batteries or Hybrid build is
   *  assessed in genset form; the notes say what that means (DC walkthrough 01). */
  built: { mode: DcBackupMode; notes: string[] }
  /** The saved network the assessment read, and what its re-dispatch does not reproduce. */
  basis?: { network_saved_at: string; network_sha256: string; not_reproduced: string[] }
}

/** The assessment re-dispatches the campus twice over the outage window. */
export const DC_BACKUP_ASSESS_TIMEOUT_MS = 300_000

/** The data-centre power architecture (DC 05): editable after creation (te 04). */
export type DcArchitecture = 'ac' | 'mv_ups' | 'dc_800v' | 'sst'
export interface DcArchitectureStage {
  stage: string; label: string; efficiency: number; range: [number, number] | null; source: string
}
/** A credited grid service and the units it comes from (DC 03), under a set architecture. */
export interface GridReadinessServiceSource { service: string; label: string; units: string[] }
export interface DcArchitectureServiceVerdict {
  verdict: GridReadinessVerdict; project_value: string | null
  assumed_from_architecture: string[]; conditional?: string[]
  sources?: GridReadinessServiceSource[]; value_rest?: string | null
}
export interface DcArchitectureNpv { capex: number; fom: number; energy: number; total: number }
export interface DcArchitectureVariant {
  architecture: DcArchitecture; label: string; own: boolean
  eta_to_rack: number; eta_rack: number; stages: DcArchitectureStage[]
  effective_pue: number | null; facility_mwh: number; it_mwh: number; loss_mwh: number
  peak_mw: number | null
  peak: { verdict: GridReadinessVerdict; min_headroom_mw?: number | null; note?: string | null }
  capex: { overnight_per_mw: number; range_per_mw: [number, number]; total: number
           lifetime: number; fom_share: number }
  npv: { value: DcArchitectureNpv; low: DcArchitectureNpv; high: DcArchitectureNpv }
  npv_delta: { central: number; low: number; high: number
               verdict: 'cheaper' | 'dearer' | 'not_distinguishable' }
  services: { counted: string[]; conditional: string[] }
  services_why: string
  verdicts: { frequency_support: DcArchitectureServiceVerdict; voltage_control: DcArchitectureServiceVerdict }
}
/** POST /campus-electrical/{name}/dc-architecture/compare: the four architectures, no solve. */
export interface DcArchitectureCompare {
  own: DcArchitecture; own_set: boolean; pack_version: string
  boundary: string; second_order: string; weighting: string; rms_caveat: string
  /** Which year the energy figures are: the modelled year, or a multi-period network's final period. */
  energy_basis: string
  dc_bus_storage: boolean
  price: { source: string; assumed: boolean; currency: string; weighted_mean_per_mwh: number | null
           /** Set for a tariff price ("flat" for a request price). */
           weighting?: string; weighted_mean_basis: string
           time_mean_per_mwh: number | null; real: string; not_valued: string; currency_note?: string | null }
  currency: string; money_year: number; years: number; discount_rate: number
  discount_rate_source: string; it_mw: number; capex_note: string
  /** Which inputs the cost ends range; lifetime and fixed O&M stay central. */
  range_note: string
  /** Set when the cooling plant is on (DC 13); null otherwise. */
  cooling_plant_note?: string | null
  variants: DcArchitectureVariant[]
  summary: { cheapest: DcArchitecture | null; cheapest_text: string
             most_services: DcArchitecture[]; most_services_text: string }
}

/** One row of the equipment schedule (GET /campus-electrical/{name}/equipment-schedule). */
export type EquipmentFlag = 'declared_below_chosen' | 'beyond_ladder' | 'not_evaluated' | 'not_rated'
  | 'no_library_cable' | 'withstand_not_evaluated' | 'partly_evaluated' | 'fault_level_assumed' | 'not_judged'
  | 'positions_not_calculated' | 'hours_without_supply'
export interface EquipmentScheduleRow {
  kind: string; kind_label: string; asset: string; location: string | null
  rating: number | null; unit: string | null; quantity: number | null
  /** The criterion that set the rating, in plain words with units. */
  governing: string | null
  source: 'computed' | 'declared' | 'assumed' | 'not sized'
  declared_rating: number | null; declared_unit: string | null
  /** One flag, or several joined by "; ", most severe first (see `flagsOf`). */
  flag: string | null; library_id: string | null
  /** Library price of the chosen rating times the quantity; null when unpriced. */
  capex_eur: number | null
  /** Switchgear only: the rated peak (ip) of the chosen rating, kA. */
  rated_peak_ka?: number | null
  /** Switchgear only: the quantity counts two links that may be one connection. */
  bays_as_drawn?: boolean
  /** Two links may be one connection: the row's short text in place of `governing`, and the reason, shown once. */
  links_note?: string
  links_reason?: string
}
export interface EquipmentScheduleAssumption {
  applies_to: string; name: string; label: string; value: unknown; unit: string; source: string
}
export interface EquipmentSchedule {
  rows: EquipmentScheduleRow[]; assumptions: EquipmentScheduleAssumption[]
  /** What is missing, and what to run to get it. */
  missing: string[]
  stale: boolean
}

export const CAMPUS_RUN_TIMEOUT_MS = 900_000
/** Drafting loads the whole saved network, as a bundle download does: its 180 s. */
export const CAMPUS_DRAFT_TIMEOUT_MS = 180_000
const base = (project: string) => `/campus-electrical/${encodeURIComponent(project)}`
const codes = (project: string) => `${base(project)}/grid-codes`

export interface DcLoadPatch {
  /** Each phase's IT load, in the stored order (te 20); the COD dates stay. */
  phases?: { it_mw: number }[]
  pue_at_design?: number
  /** Null follows the IT load with its losses (E6-04). */
  critical_share?: number | null
  /** DC COH 05a: the workload kind, its mix (the chosen kind's shares) and the three ambient fields. */
  utilisation?: string
  workload_mix?: Record<string, number> | null
  ambient_annual_mean_c?: number
  ambient_seasonal_amplitude_k?: number
  ambient_diurnal_amplitude_k?: number
  backup?: { mode: DcBackupMode }
  architecture?: DcArchitecture
  /** Re-derive the ambient fields not entered from this latitude's climate zone
   *  and rebuild the facility load (04b); an undo step. */
  site_latitude?: number
  /** The cooling plant (DC 13): an object replaces the stored block whole (a field left out takes
   *  its default, marked assumed); null turns the plant off and drops every phase's override. */
  cooling?: CoolingPlantSpec | null
  /** DC 14: the deployment-unit layout, spec fields only, replaced whole; null removes it.
   *  The campus electrical net reads it; the network and the undo stack stay as they are. */
  layout?: Record<string, unknown> | null
  /** DC COH 12b: the gas and fuel-cell candidates; false or null leaves the unit out. Each change moves its
   *  generators, assumed ledger rows and finance settings together (one undo step). */
  ccgt_candidate?: boolean | null
  scgt_candidate?: boolean | null
  fuel_cell_candidate?: DcFuelCellKind | null
  overwrite_series?: boolean
}
export type DcFuelCellKind = 'sofc' | 'pem'
export type DcCandidateUnit = 'ccgt' | 'scgt' | 'fuel_cell'
/** One candidate of GET .../dc-load (DC COH 12b): on (true, or the fuel cell's kind) or false, and where its
 *  assumed cost comes from, in words ("·" between the parts). */
export interface DcCandidate {
  value: boolean | DcFuelCellKind
  /** Off as the template left it, never stated. */
  assumed: boolean
  cost_source: { text: string; illustrative: boolean }
}
/** The project's defaults pack and whether a candidate can be added under it (`reason` says why not). */
export interface DcCandidatePack { project: string | null; current: string; usable: boolean; reason: string | null }

/** An edit moved the template's former fixed critical share to the IT load: the bus's peak before and after,
 *  and the most it was below the IT load in one hour, MW (E6-04). */
export interface CriticalBusMove { before_mw: number; after_mw: number; short_mw: number }

/** One input of GET .../dc-load (DC COH 05a): its value, unit and where it comes from. */
export interface DcLoadInput {
  key: string
  label: string
  value: unknown
  unit: string | null
  source: 'template default' | 'user' | 'cooling plant (derived)'
  /** Critical share only: the value as a percentage; with value null, the IT load's own share at the design PUE. */
  display_value?: number
  /** Critical share only: the stored share leaves part of the IT load off the critical bus (E6-04). */
  notice?: string
  /** Critical share: false when clearing it cannot correct what `notice` says (a curtailable share leaves no room). */
  notice_fix?: boolean
  /** An ambient field not entered: it follows the site location. */
  derived_from?: string
  /** PUE with the plant on: the stated value the plant replaces. */
  stated_value_unused?: number
  value_note?: string
}
export interface DcLoadInputs { template: string; inputs: DcLoadInput[]; candidates?: Record<DcCandidateUnit, DcCandidate>; candidate_pack?: DcCandidatePack }

/** The data-centre cooling plant's inputs (DC 13, `models.flex_archetypes.CoolingPlantSpec`).
 *  Only the fields stated are stored; the rest take their assumed defaults. */
export interface CoolingPlantSpec {
  type?: 'dry' | 'evaporative'
  /** MW thermal; null = sized to the peak IT heat. */
  chiller_mw_th?: number | null
  cop_design?: number
  cop_design_temp_c?: number
  cop_slope_per_k?: number
  cop_min?: number
  free_cooling_below_c?: number
  free_cooling_fan_mw_e_per_mw_th?: number
  storage_mwh_th?: number
  storage_loss_per_h?: number
  water_l_per_mwh_th?: number
  wet_bulb_depression_k?: number
  water_price_eur_per_m3?: number
}

/** One period of the plant's outputs. `water_cost_eur` is not shown until 13b prices it. */
export interface CoolingPlantPeriod {
  pue: number | null
  water_m3: number
  water_cost_eur: number
  wue_l_per_kwh: number | null
  chiller_mw_th: number
  assumed: string[]
  type: 'dry' | 'evaporative' | null
  water_modelled: boolean
}

/** One row of the smoothing run's requirement table (BESS MW, MWh, C-rate, SOC band, cycles, ramp). */
export interface SmoothingRequirement {
  id: string; quantity: string; value: number | null; unit: string; source: string; note: string
}

/** GET .../dc-load/smoothing (study-chain 09). Only `current` carries figures; `stale` names its reason
 *  (`inputs_changed` | `ramp_unknown`) and the ramp the run was made for. */
export type DcLoadSmoothing =
  | { state: 'none'; message: string }
  | { state: 'stale'; reason: 'inputs_changed' | 'ramp_unknown'; message: string; ramp_as_run: number | null;
      /** DC 40c R3: why the ramp limit cannot be read, when that is why there is none. */
      ramp_problem?: string }
  | {
    state: 'current'; digest: string; ramp_as_run: number; cutoff_hz: number; soc_band: [number, number]
    soc_source: string; settings: Record<string, number | string | null>
    requirements: SmoothingRequirement[]; reconciliation: Record<string, unknown>[]
    load_settings: Record<string, number | string | null> | null
    schedule_note: string; notes: string[]; source: string
    windows: { index: number; snapshot: string; event: string; resolution_s: number; focus_s: number[] | null }[]
    /** DC 08: only a run made on the grid study's torsional bands. `torsional` has one row per band. */
    bands?: Record<string, unknown>[]
    torsional?: TorsionalRow[]
  }

/** One torsional band's verdict (`load_smoothing.torsional_rows`): worst amplitude at the load and the PoC (MW)
 *  against the band's limit. `machine` and `mode_hz` are null on a series-resonance band. */
export interface TorsionalRow {
  machine: string | null; mode_hz: number | null; f_lo_hz: number; f_hi_hz: number; limit_mw: number | null
  before_mw: number | null; after_mw: number | null
  state: 'pass' | 'pass_shaped' | 'fail' | 'emt' | 'not_evaluated'
  reason: string; assumed: string[] | null
}

/** GET .../dc-load/smoothing/windows/{i}: one window, thinned to at most 2000 points. */
export interface SmoothingWindow {
  index: number; snapshot: string; event: string; resolution_s: number; points_total: number; points: number
  bess_sign: string; units: Record<string, string>
  series: Record<'time_s' | 'load_mw' | 'poc_mw' | 'bess_mw' | 'energy_mwh' | 'soc_pu', number[]>
}

/** One field's bounds, as the backend model's JSON schema states them. */
export interface SettingBounds {
  minimum?: number; exclusiveMinimum?: number; maximum?: number; exclusiveMaximum?: number
  enum?: string[]; nullable: boolean
  /** A true/false setting (DC 08 `torsional_shaping`): the form shows a toggle. */
  boolean?: boolean
}

/** GET/PUT .../dc-load/hires-settings (study-chain 06b): the sub-second load (`load`) and smoothing settings
 *  the project stores, null while unset. `revision` is what a save names as `base`; `assumed` while the stored
 *  block is the seed-1 defaults a Generate wrote. `workload` is the spec's, read only here. */
export interface DcHiresSettings {
  revision: string
  load: Record<string, number> | null
  smoothing: Record<string, number | string | boolean | null> | null
  assumed: boolean
  /** The grid study gives torsional bands: only then has the shaping toggle an effect (DC 08). */
  torsional_bands: boolean
  /** True while the stored block no longer validates: `load`/`smoothing` are then null and `stored` holds the
   *  block as stored, for the editor to repair (never the defaults). */
  stored_invalid: boolean
  stored: { load: Record<string, number | string | null> | null; smoothing: Record<string, number | string | boolean | null> | null } | null
  defaults: { load: Record<string, number>; smoothing: Record<string, number | string | boolean | null> }
  bounds: { load: Record<string, SettingBounds>; smoothing: Record<string, SettingBounds> }
  workload: { utilisation: string; workload_mix: Record<string, number> | null } | null
}

/** GET .../dc-cooling-plant: `plant` null with the plant off. `basis` is `solved` or an unsolved
 *  estimate (never screen text); `run_state` is null before a solve and `not_compared` when no solve
 *  recorded the inputs of the results on the network. */
export type DcCoolingPlantView = { plant: null } | {
  plant: {
    pue_hourly: (number | null)[]
    snapshots: string[]
    periods: Record<string, CoolingPlantPeriod>
    notes: string[]
  }
  basis: string
  run_state: 'fresh' | 'out_of_date' | 'not_compared' | null
  cooling_plant_note: string
}

export const campusApi = {
  state: (project: string) =>
    client.get<CampusState>(base(project), quiet).then(r => r.data),

  /** Draft the campus file from the project's solved network. Refused (409)
   *  rather than overwrite an existing file unless `overwrite`. */
  draft: (project: string, overwrite = false) =>
    client.post<{ campus_yaml: string; skipped: string[] }>(`${base(project)}/draft`, { overwrite },
      { ...quiet, timeout: CAMPUS_DRAFT_TIMEOUT_MS })
      .then(r => r.data),

  /** Save the user's campus file; the backend builds it and answers 422 naming
   *  the field when it cannot. */
  save: (project: string, yaml: string) =>
    client.put<{ campus_yaml: string }>(`${base(project)}/campus`, { yaml }, quiet).then(r => r.data),

  /** Queue the study (prepare, rank, island checks, size, invest): a
   *  solve-queue job of kind `campus` that runs for minutes. Answers the job
   *  (202); its stage is read from the state's `run_job`. 409 while the
   *  project has a queued or running job. */
  run: (project: string, settings: CampusSettings) => {
    // GRID-04: the grid code is a project setting (`gridCodeSetting`); the run takes it, so the body names none.
    const { profile: _profile, ...body } = settings
    return client.post<CampusRunJob>(`${base(project)}/run`, body, quiet).then(r => r.data)
  },

  /** Start the joint optimisation (MILP, minutes) in the background. The
   *  least-cost run is made first unless a fresh one with these settings exists.
   *  409 while a job runs for any project. */
  startMilp: (project: string, settings: CampusSettings) =>
    client.post<MilpJobRecord>(`${base(project)}/milp`, settings, { ...quiet, timeout: CAMPUS_RUN_TIMEOUT_MS })
      .then(r => r.data),

  /** The job's record; null when no job has run since the backend started. */
  milpStatus: (project: string) =>
    client.get<MilpJobRecord | null>(`${base(project)}/milp`, quiet).then(r => r.data ?? null),

  /** Ask the running job to stop; it keeps the least-cost choice. */
  cancelMilp: (project: string) =>
    client.post<{ state: MilpJobState; cancelling: boolean }>(`${base(project)}/milp/cancel`, undefined, quiet)
      .then(r => r.data),

  /** The advisory grid-readiness scorecard (DC 02) against `profile`
   *  (default: the campus study's last profile). Reads the saved network. */
  gridReadiness: (project: string, profile?: string) =>
    client.get<GridReadiness>(`${base(project)}/grid-readiness`,
      { ...quiet, params: profile ? { profile } : undefined }).then(r => r.data),

  /** Set the user's own limit (DC 03 slice 6); a fault level takes no value.
   *  422 carries `{error_kind, message}`. */
  setGridLimit: (project: string, item: GridLimitItem,
                 body: { value?: number | null; source: GridLimitSource; note: string }) =>
    client.put(`${base(project)}/grid-readiness/limits/${item}`, body, quiet).then(r => r.data),

  /** Reset the limit to the template's value or the generic placeholder. */
  resetGridLimit: (project: string, item: GridLimitItem) =>
    client.delete(`${base(project)}/grid-readiness/limits/${item}`, quiet).then(r => r.data),

  /** Store the backup setting (DC 03). 422 `{error_kind: dc_backup_invalid, message, field}`;
   *  409 `{error_kind: dc_backup_busy, message}` when another marker write or an undo holds the
   *  lock (retryable, nothing stored);
   *  the network and the investment case are untouched. */
  setDcBackup: (project: string, backup: DcBackupSetting) =>
    client.put<DcBackupSetting>(`${base(project)}/dc-backup`, backup, quiet).then(r => r.data),

  /** Change a data-centre project's PUE at design, critical share, backup mode or
   *  power architecture after creation (te 04). 422 `{error_kind: dc_load_invalid, message, field}`;
   *  409 `{error_kind}` `project_not_open` | `dc_series_edited` (resend with `overwrite_series`) |
   *  `dc_load_busy` (retry). A PUE or critical-share change rewrites the IT and cooling series
   *  on the open project as one undo step. */
  setDcLoad: (project: string, body: DcLoadPatch) =>
    client.put<{ spec: Record<string, unknown>; series_changed: boolean
      critical_bus?: CriticalBusMove }>(
      `${base(project)}/dc-load`, body, quiet).then(r => r.data),

  /** The DC load inputs with their source and unit (DC COH 05a). Read only; 422 `dc_load_invalid`. */
  getDcLoad: (project: string) =>
    client.get<DcLoadInputs>(`${base(project)}/dc-load`, quiet).then(r => r.data),

  /** The cooling plant's outputs on the open project (DC 13). Read only; 409 `project_not_open`. */
  getDcCoolingPlant: (project: string) =>
    client.get<DcCoolingPlantView>(`${base(project)}/dc-cooling-plant`, quiet).then(r => r.data),

  /** The stored smoothing run (study-chain 09). Read only; 409 `project_not_open`. */
  getDcLoadSmoothing: (project: string) =>
    client.get<DcLoadSmoothing>(`${base(project)}/dc-load/smoothing`, quiet).then(r => r.data),

  /** One window of a current run; 409 `smoothing_run_stale` | `smoothing_run_none` | `smoothing_run_changed`,
   *  404 `smoothing_window_not_found`. */
  getDcLoadSmoothingWindow: (project: string, index: number) =>
    client.get<SmoothingWindow>(`${base(project)}/dc-load/smoothing/windows/${index}`, quiet).then(r => r.data),

  /** The hourly BESS schedule of a current run as a CSV blob. */
  dcLoadSmoothingCsv: (project: string) =>
    client.get<Blob>(`${base(project)}/dc-load/smoothing/export.csv`, { responseType: 'blob', ...quiet })
      .then(r => r.data),

  /** The sub-second load and smoothing settings (study-chain 06b). Read only. */
  getDcHiresSettings: (project: string) =>
    client.get<DcHiresSettings>(`${base(project)}/dc-load/hires-settings`, quiet).then(r => r.data),

  /** Store the settings; the stored run then reads out of date. 422 `dc_hires_settings_invalid` names the
   *  field; 409 `dc_hires_settings_changed` when `base` is not the stored revision. */
  saveDcHiresSettings: (
    project: string,
    body: { base: string; load: Record<string, number>; smoothing: Record<string, number | string | boolean | null> },
  ) =>
    client.put<DcHiresSettings>(`${base(project)}/dc-load/hires-settings`, body, quiet).then(r => r.data),

  /** Generate the load profile (the 06 windows, then the smoothing run) from the stored settings; answers the
   *  run's digest and the smoothing state (`view` null when it cannot be read just now: read it again). */
  runDcHires: (project: string) =>
    client.post<{ digest: string; view: DcLoadSmoothing | null }>(`${base(project)}/dc-load/hires-run`, undefined, quiet).then(r => r.data),

  /** Size, prove and price the stored backup mode. Read only. */
  assessDcBackup: (project: string) =>
    client.post<DcBackupAssessment>(`${base(project)}/dc-backup/assess`, {},
      { ...quiet, timeout: DC_BACKUP_ASSESS_TIMEOUT_MS }).then(r => r.data),

  /** The power-architecture screen (DC 05): reads the saved network, writes nothing. */
  compareDcArchitecture: (project: string, energyPricePerMwh?: number | null) =>
    client.post<DcArchitectureCompare>(`${base(project)}/dc-architecture/compare`,
      energyPricePerMwh == null ? {} : { energy_price_per_mwh: energyPricePerMwh },
      { ...quiet, timeout: DC_BACKUP_ASSESS_TIMEOUT_MS }).then(r => r.data),

  /** The latest run's PSS/E handoff bundles (grid-compliance 23). */
  psse: (project: string) =>
    client.get<PsseBundles>(`${base(project)}/psse`, quiet).then(r => r.data),

  /** The latest run's stored pack judgment (grid-compliance 22). */
  judgment: (project: string) =>
    client.get<EmtJudgment>(`${base(project)}/judgment`, quiet).then(r => r.data),

  /** Replaces the bundle's EMT results with `files` (the whole set) and judges the pack. 413 too big or too many; 409 a study is running; 422 unreadable. */
  uploadEmtResults: (project: string, bundle: string, files: File[]) => {
    const fd = new FormData()
    files.forEach(f => fd.append('files', f))
    return client.post<EmtJudgment>(`${base(project)}/psse/${encodeURIComponent(bundle)}/emt/results`, fd, quiet).then(r => r.data)
  },

  /** Judges the bundle's pack again on the results it holds. */
  judgeEmtPack: (project: string, bundle: string) =>
    client.post<EmtJudgment>(`${base(project)}/psse/${encodeURIComponent(bundle)}/emt/judge`, undefined, quiet).then(r => r.data),

  /** One bundle as a zip blob. */
  psseZip: (project: string, bundle: string) =>
    client.get<Blob>(`${base(project)}/psse/${encodeURIComponent(bundle)}/download`, { responseType: 'blob', ...quiet })
      .then(r => ({ blob: r.data, stale: r.headers['x-run-stale'] === 'true' })),

  /** The picked control-settings sheet (DC 10a). */
  controlSettings: (project: string) =>
    client.get<ControlSettingsSheet>(`${base(project)}/control-settings`, quiet).then(r => r.data),

  /** One file of the picked control-settings sheet as a blob; 409 when the pick no longer reads. */
  controlSettingsFile: (project: string, file: SheetFile) =>
    client.get<Blob>(`${base(project)}/control-settings/${file}`, { responseType: 'blob', ...quiet })
      .then(r => ({ blob: r.data, state: String(r.headers['x-sheet-state'] ?? 'unknown') })),

  /** The latest campus run's PowerFactory (DGS) cases. */
  powerfactory: (project: string) =>
    client.get<PowerFactoryBundles>(`${base(project)}/powerfactory`, quiet).then(r => r.data),

  /** One PowerFactory case as a zip blob. */
  powerfactoryZip: (project: string, bundle: string) =>
    client.get<Blob>(`${base(project)}/powerfactory/${encodeURIComponent(bundle)}/download`, { responseType: 'blob', ...quiet })
      .then(r => ({ blob: r.data, stale: r.headers['x-run-stale'] === 'true' })),

  /** The island sidecar as written and the last island study (null each when absent). */
  island: (project: string) =>
    client.get<IslandState>(`${base(project)}/island`, quiet).then(r => r.data),

  /** Save the island sidecar; 422 names the field, 413 over 256 kB. Drops the old study.
   *  409 `{error_kind: island_config_changed}` when `base` is not the stored revision. */
  saveIsland: (project: string, config: IslandConfig, revision?: string | null) =>
    client.put<IslandState>(`${base(project)}/island`,
      revision == null ? { config } : { config, base: revision }, quiet).then(r => r.data),

  /** Change some island fields. 422 detail opens with the field path; 409
   *  `{error_kind: island_config_changed}` when `base` is not the stored revision. */
  patchIsland: (project: string, patch: IslandPatch, revision?: string | null) =>
    client.patch<IslandState>(`${base(project)}/island`,
      revision == null ? { patch } : { patch, base: revision }, quiet).then(r => r.data),

  /** Solve the islanding variants (minutes on a large project). */
  runIslandStudy: (project: string, scenarios?: IslandScenario[]) =>
    client.post<Record<string, unknown>>(`${base(project)}/island/study`,
      scenarios && scenarios.length ? { scenarios } : {},
      { ...quiet, timeout: ISLAND_STUDY_TIMEOUT_MS }).then(r => r.data),

  /** The proposed cuts with their estimates, the applied cuts and the trials. */
  islandCuts: (project: string) =>
    client.get<IslandCuts>(`${base(project)}/island/cuts`, quiet).then(r => r.data),

  /** Start the apply loop (a background job, 202 with its record). */
  applyIslandCuts: (project: string) =>
    client.post<CutJobRecord>(`${base(project)}/island/cuts/apply`, {}, quiet).then(r => r.data),

  islandCutsStatus: (project: string) =>
    client.get<CutJobRecord | null>(`${base(project)}/island/cuts/apply`, quiet).then(r => r.data ?? null),

  cancelIslandCuts: (project: string) =>
    client.post<CutJobRecord | null>(`${base(project)}/island/cuts/apply/cancel`, {}, quiet)
      .then(r => r.data),

  removeIslandCut: (project: string, cut: Pick<AppliedCut, 'period' | 'hour' | 'kind'>) =>
    client.delete<IslandCuts>(`${base(project)}/island/cuts/${cut.period}/${cut.hour}/${cut.kind}`, quiet)
      .then(r => r.data),

  clearIslandCuts: (project: string) =>
    client.delete<IslandCuts>(`${base(project)}/island/cuts`, quiet).then(r => r.data),

  /** The recommended GFM settings and whether they are still the campus run's. */
  gfmSettings: (project: string) =>
    client.get<GfmSettingsState>(`${base(project)}/island/gfm-settings`, quiet).then(r => r.data),

  /** Queue the recommender as a campus job (202 with the queue job); follow it on `state`'s run_job. */
  recommendGfmSettings: (project: string, allowIMax = false) =>
    client.post<CampusRunJob>(`${base(project)}/island/gfm-settings`, { allow_i_max: allowIMax }, quiet)
      .then(r => r.data),

  /** The edit card for applying the recommendation: old → new per unit, then what follows from it. */
  gfmApplyCard: (project: string) =>
    client.get<EditCard>(`${base(project)}/island/gfm-settings/card`, quiet).then(r => r.data),

  /** Write the recommended result into the island data and the campus file. With the digest
   *  of the card the user approved, the write is refused when the recommendation moved, and
   *  the response carries the receipt read back from both files. */
  applyGfmSettings: (project: string, digest: string) =>
    client.post<{ changes: GfmChange[]; hub_resolve_needed: boolean; receipt: EditReceipt }>(
      `${base(project)}/island/gfm-settings/apply`, { digest }, quiet).then(r => r.data),

  /** The proposed grid-connected control per converter, from the last campus run's grid strength. */
  controlStrategy: (project: string) =>
    client.get<ControlStrategyState>(`${base(project)}/island/control-strategy`, quiet).then(r => r.data),

  /** The edit card for applying the proposal: old → new per unit and field, the ledger as notes. */
  controlStrategyCard: (project: string) =>
    client.get<EditCard>(`${base(project)}/island/control-strategy/card`, quiet).then(r => r.data),

  /** Write the proposed controls into the island data and the campus file, with the digest of the
   *  card the user approved; the response carries the receipt read back from both files. */
  applyControlStrategy: (project: string, digest: string) =>
    client.post<{ changes: ControlStrategyChange[]; hub_resolve_needed: boolean; ledger: string[]; receipt: EditReceipt }>(
      `${base(project)}/island/control-strategy/apply`, { digest }, quiet).then(r => r.data),

  /** The island report: tables with their model, caveat and assumed rows. */
  islandReport: (project: string) =>
    client.get<IslandReport>(`${base(project)}/island/report`, quiet).then(r => r.data),

  /** The asset library a study buys from. */
  library: (project: string) =>
    client.get<AssetLibrary>(`${base(project)}/library`, quiet).then(r => r.data),

  /** Keep the text as the project's copy. 422 names the entry and field, 413 over 1 MB. */
  saveLibrary: (project: string, yaml: string) =>
    client.put<AssetLibrary>(`${base(project)}/library`, { yaml }, quiet).then(r => r.data),

  /** Delete the project's copy; the shipped default is used again. */
  resetLibrary: (project: string) =>
    client.post<AssetLibrary>(`${base(project)}/library/reset`, undefined, quiet).then(r => r.data),

  /** The rated current and price of a switchgear bay per voltage level. */
  switchgearBays: (project: string) =>
    client.get<SwitchgearBays>(`${base(project)}/switchgear-bays`, quiet).then(r => r.data),

  /** Keep the user's rated current per bay (A) in the project's library. 422 says which value is wrong. */
  saveSwitchgearBays: (project: string, changes: BayChanges) =>
    client.put<SwitchgearBays>(`${base(project)}/switchgear-bays`, changes, quiet).then(r => r.data),

  /** The stored measurement of the background harmonics at the PCC. */
  backgroundHarmonics: (project: string) =>
    client.get<BackgroundHarmonics>(`${base(project)}/background-harmonics`, quiet).then(r => r.data),

  /** Multipart `file`, `source`, `measured_on` (YYYY-MM-DD). 413 too large; 422 names the `field`. */
  putBackgroundHarmonics: (project: string, file: File, source: string, measuredOn: string) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('source', source)
    fd.append('measured_on', measuredOn)
    return client.put<BackgroundHarmonics>(`${base(project)}/background-harmonics`, fd, quiet).then(r => r.data)
  },

  deleteBackgroundHarmonics: (project: string) =>
    client.delete<BackgroundHarmonics>(`${base(project)}/background-harmonics`, quiet).then(r => r.data),

  /** The stored TSO contingency list and its upload report. 409 `campus_contingency_list_unreadable` when damaged. */
  contingencyList: (project: string) =>
    client.get<ContingencyList>(`${base(project)}/contingency-list`, quiet).then(r => r.data),

  /** Multipart `file` (.con or .csv) and, for a marked .con, `conmap`. 413 too large; 422 names the `field`. */
  putContingencyList: (project: string, file: File, conmap?: File | null) => {
    const fd = new FormData()
    fd.append('file', file)
    if (conmap) fd.append('conmap', conmap)
    return client.put<ContingencyList>(`${base(project)}/contingency-list`, fd, quiet).then(r => r.data)
  },

  deleteContingencyList: (project: string) =>
    client.delete<ContingencyList>(`${base(project)}/contingency-list`, quiet).then(r => r.data),

  /** The grid code the project is held to (GRID-04): set, else the last study run's, else the default. */
  gridCodeSetting: (project: string) =>
    client.get<GridCodeSetting>(`${base(project)}/grid-code-setting`, quiet).then(r => r.data),
  /** Set it; answers it resolved, as the GET does. 422 `unknown_grid_code_profile`. */
  setGridCodeSetting: (project: string, profile: string) =>
    client.put<GridCodeSetting>(`${base(project)}/grid-code-setting`, { profile }, quiet).then(r => r.data),

  // grid codes: one thunk per route
  gridCodes: (project: string) =>
    client.get<GridCodeList>(`${codes(project)}`, quiet).then(r => r.data),

  /** Multipart field `file`. 415 not a PDF, 413 too big, 422 unreadable. */
  /** `pageRanges` (`1-40,120-180`) selects the pages to read; the 100-page cap applies to them. */
  uploadGridCodeDocument: (project: string, file: File, pageRanges?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    if (pageRanges?.trim()) fd.append('page_ranges', pageRanges.trim())
    return client.post<GridCodeDocument>(`${codes(project)}/documents`, fd, quiet).then(r => r.data)
  },

  deleteGridCodeDocument: (project: string, documentId: string) =>
    client.delete<{ deleted: string }>(`${codes(project)}/documents/${encodeURIComponent(documentId)}`, quiet)
      .then(r => r.data),

  /** The copilot's draft. 503 no key, 502 the model failed, 409 a draft exists. */
  extractGridCode: (project: string, documentId: string, body: { profile_id?: string; overwrite: boolean }) =>
    client.post<GridCodeDraft>(`${codes(project)}/documents/${encodeURIComponent(documentId)}/extract`, body, quiet)
      .then(r => r.data),

  /** A blank draft to fill in by hand. */
  newGridCodeDraft: (project: string, body: { profile_id: string; title?: string; overwrite: boolean }) =>
    client.post<GridCodeDraft>(`${codes(project)}/drafts`, body, quiet).then(r => r.data),

  getGridCodeDraft: (project: string, profileId: string) =>
    client.get<GridCodeDraft>(`${codes(project)}/drafts/${encodeURIComponent(profileId)}`, quiet).then(r => r.data),

  /** 422 names the field. */
  saveGridCodeDraft: (project: string, profileId: string, yaml: string) =>
    client.put<GridCodeDraft>(`${codes(project)}/drafts/${encodeURIComponent(profileId)}`, { yaml }, quiet)
      .then(r => r.data),

  deleteGridCodeDraft: (project: string, profileId: string) =>
    client.delete<{ deleted: string }>(`${codes(project)}/drafts/${encodeURIComponent(profileId)}`, quiet)
      .then(r => r.data),

  /** `limit` is a path: `voltage_bands[0]`, `q_range_demand`, `rvc_limit_pct`, `campus_voltage`. */
  confirmGridCodeLimit: (project: string, profileId: string, limit: string) =>
    client.post<GridCodeDraft>(`${codes(project)}/drafts/${encodeURIComponent(profileId)}/confirm`, { limit }, quiet)
      .then(r => r.data),

  /** 409 lists the unconfirmed paths unless `allowUnconfirmed`. */
  publishGridCode: (project: string, profileId: string, allowUnconfirmed: boolean) =>
    client.post<{ id: string; unconfirmed: string[]; profiles: Record<string, string> }>(
      `${codes(project)}/drafts/${encodeURIComponent(profileId)}/publish`, { allow_unconfirmed: allowUnconfirmed }, quiet,
    ).then(r => r.data),

  getPublishedGridCode: (project: string, profileId: string) =>
    client.get<GridCodeDraft>(`${codes(project)}/published/${encodeURIComponent(profileId)}`, quiet).then(r => r.data),

  deletePublishedGridCode: (project: string, profileId: string) =>
    client.delete<{ deleted: string }>(`${codes(project)}/published/${encodeURIComponent(profileId)}`, quiet)
      .then(r => r.data),

  /** The equipment schedule of the last DC Grid study. */
  equipmentSchedule: (project: string) =>
    client.get<EquipmentSchedule>(`${base(project)}/equipment-schedule`, quiet).then(r => r.data),
  /** The same schedule as a workbook (Schedule and Assumptions sheets). */
  equipmentScheduleXlsx: (project: string) =>
    client.get(`${base(project)}/equipment-schedule.xlsx`, { ...quiet, responseType: 'blob' }).then(r => r.data as Blob),
}

/** The backend's refusal as one line: its `detail`, or the request's message. */
export function errorText(e: unknown): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return formatApiDetail(detail, (e as Error)?.message ?? 'Request failed')
}

/** The request got no answer: it timed out or the connection dropped. The
 *  backend may still be running it (a study run saves its results when it
 *  ends), unlike a refusal, which comes with a response. */
export function isNoAnswer(err: unknown): boolean {
  const e = err as { response?: unknown; code?: string } | null
  if (e == null || e.response != null) return false
  return e.code === 'ECONNABORTED' || e.code === 'ETIMEDOUT' || e.code === 'ERR_NETWORK'
}

export function isOtherKind(err: unknown): boolean {
  return (err as { response?: { status?: number } } | null)?.response?.status === 409
}

/** The campus routes refuse a project that is not a hub with this kind (409); any other refusal, a campus run
 *  that moved while a bound view was read among them, is said as it is (A5.2 S6c, S6d). */
export const isWrongProjectKind = (e: unknown) => isOtherKind(e)
  && (e as { response?: { data?: { detail?: { error_kind?: string } } } }).response?.data?.detail?.error_kind
    === 'campus_wrong_project_kind'

/** The island sidecar changed since it was read: a 409 whose
 *  `detail.error_kind` is `island_config_changed` (PATCH or PUT with a stale
 *  `base`). Any other 409 (a locked project, say) is not this. */
export function isIslandConfigChanged(err: unknown): boolean {
  const r = (err as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  const detail = r?.data?.detail as { error_kind?: unknown } | null | undefined
  return r?.status === 409 && detail?.error_kind === 'island_config_changed'
}
