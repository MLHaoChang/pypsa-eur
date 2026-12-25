// Decision studies (guided investment study MVP-1, plan S8): the client and
// the types, mirroring `backend/models/study.py` and the payloads of
// `backend/routers/studies.py`. Field names are the WIRE names (the model's
// `class_` is `class` on the wire).
//
// Two rules every payload obeys, and the UI must too:
// * ADR-0001 — a figure the engine could not resolve is `null` AND carries a
//   flag (`unavailable`). A `null` is never shown as `0`.
// * Sections carry `status: ok | not_established | skipped`.
//
// Every route lives under `/api/projects/{project}/studies`. In auth
// (multi-user) mode EVERY route answers 404 with `detail.code`
// `decision_studies_unavailable` (review v2 BC-6) — before the project is
// resolved, so `availability()` can probe with any project name. In the
// desktop app they are always on (U3 dropped the `PYPSAGUI_DECISION_STUDIES`
// flag).
import axios from 'axios'
import client from './client'
import type { StaleVerdict } from './assetSchema'
import type { GraphVerdict } from './types'

// ── enums and small shapes ────────────────────────────────────────────────

export type SectionStatus = 'ok' | 'not_established' | 'skipped'
export type VerdictClass = 'recommended' | 'marginal' | 'not_recommended'
export type Fidelity = 'quick_screen' | 'full_study'
export type MaturityClass = 'screening' | 'feasibility' | 'design'
export type LedgerStatus = 'default' | 'customised' | 'needs_attention'
export type Provenance = 'library' | 'user' | 'imported' | 'measured'
/** Every engine a figure may name (`models/study.py::Engine`), including the
 * S7 `method_constant` (the verdict's break-even tolerance) and, since U2 WP7,
 * the Investment Case engine's `tariff_engine` and `finance_engine` — what
 * the backend writes since U2 WP8 (plan §5.4). `bill_calculator` and
 * `cash_flow_expander` are the study's earlier engines: a figure a study
 * stored before U2 keeps the label of what made it. */
export type Engine =
  | 'lp' | 'lp_duals' | 'bill_calculator' | 'contract' | 'mc_resilience'
  | 'cash_flow_expander' | 'ledger' | 'method_constant' | 'tariff_engine' | 'finance_engine'
export type SolveStatus = 'not_run' | 'queued' | 'running' | 'ok' | 'infeasible' | 'failed' | 'aborted'
export type ValueStreamsBasis = 'baseline' | 'pv_only_reference'

export interface FinancialBasis {
  terms: 'real' | 'nominal'
  tax: 'pre' | 'post'
  subsidy: 'excl' | 'incl'
}

/** One reportable figure with its provenance (`models/study.py::Figure`). */
export interface Figure {
  key: string
  label: string
  value: number | null
  unit: string
  basis: FinancialBasis | null
  currency_year: number | null
  engine: Engine
  fidelity: Fidelity | null
  unavailable: string | null
}

export interface LedgerRange { low: number; high: number; source?: 'source' | 'assumed' | null }
export interface LedgerDomain { low: number | null; high: number | null; low_open: boolean; high_open: boolean }

export interface LedgerRow {
  key: string
  label: string
  technical_name: string | null
  help: string | null
  value: number | null
  unit: string
  basis: 'real' | 'nominal'
  currency_year: number | null
  source: string
  source_year: number | null
  source_url: string | null
  range: LedgerRange | null
  provenance: Provenance
  status: LedgerStatus
  sensitivity_flag: boolean
  changed_by: string | null
  changed_at: string | null
  domain: LedgerDomain | null
  unavailable: Record<string, string>
}

export interface AssumptionsLedger {
  ledger_version: string
  rows: LedgerRow[]
  honesty_notes: string[]
}

export interface AccuracyBand {
  low_pct: number
  high_pct: number
  low_pct_narrow: number | null
  high_pct_narrow: number | null
  reference: string | null
}

export interface StudyMaturity {
  status: SectionStatus
  class: MaturityClass | null
  accuracy_band: AccuracyBand | null
  reasons: string[]
  unavailable: Record<string, string>
}

// ── the tariff (`models/study.py::Tariff`) ────────────────────────────────

export interface TimeRule { months: number[]; weekdays: number[]; hours: number[] }
export interface EnergyBand { label: string; price_per_mwh: number; applies: TimeRule }
export interface Tariff {
  tariff_id: string
  name: string
  source: string
  source_year: number | null
  currency: string
  currency_year: number | null
  billing_period: 'month' | 'year'
  energy_bands: EnergyBand[]
  demand_charge: { price_per_mw_per_period: number; basis: string } | null
  capacity_charge: { price_per_mw_per_year: number; basis: string } | null
  fixed_charge_per_period: number
  network_charges: Array<{ label: string; price: number; basis: string }>
  export: { price_per_mwh: number | null; series_ref: string | null; cap_mw: number | null }
  connection_limit_mw: number | null
  /** Snake_case codes; the sentence behind each is in `honesty_help`. */
  honesty_notes: string[]
  honesty_help: Record<string, string>
}

export interface BillComponents {
  energy: number | null
  demand: number | null
  capacity: number | null
  fixed: number | null
  network: number | null
  export_credit: number | null
  /** U2 (owner decision 7): the seventh component, "Taxes & levies" (a bill stored
   * before U2 reads 0; optional only for payloads dumped before it). */
  taxes_levies?: number | null
  unavailable: Record<string, string>
}

export interface Bill {
  total: number | null
  annual_bill: number | null
  by_component: BillComponents
  peak_mw_by_billing_period: Record<string, number>
  billing_periods: string[]
  horizon_hours: number
  basis: FinancialBasis
  currency: string
  currency_year: number | null
  /** `tariff_engine` since U2; `bill_calculator` on a bill stored before it. */
  engine: 'bill_calculator' | 'tariff_engine'
  fidelity: Fidelity | null
  honesty_notes: string[]
  partial_billing_periods: string[]
  /** U2: the components the tariff carries an item for (absent or null: not listed). */
  itemised_components?: string[] | null
  unavailable: Record<string, string>
}

// ── the study record (`models/study.py::DecisionStudy`) ──────────────────

/** The guided flow's answers, keyed by intake step (what `services/study/packs.py` reads). */
export interface StudyIntake {
  site?: { zone?: string; connection_mw?: number; year?: number; latitude?: number }
  load?: {
    source?: 'upload' | 'sector_profile'
    upload_id?: string
    /** A draft's load file, carried as text until the study is created (gate S8 BC-S8-5). */
    csv_text?: string
    unit?: 'kW' | 'MW'
    filename?: string
    profile?: string
    annual_mwh?: number
  }
  tariff?: { tariff_id?: string; custom?: Tariff; provenance?: 'user' | 'imported' }
  pv?: { enabled?: boolean; kind?: 'rooftop' | 'utility' }
  [step: string]: unknown
}

export interface DecisionStudy {
  schema_version: number
  study_id: string
  name: string
  question_id: string
  base_project: string
  option_projects: string[]
  perspective: string
  basis: FinancialBasis
  currency_year: number | null
  intake: StudyIntake
  ledger_version: string | null
  ledger: AssumptionsLedger | null
  fidelity_last_run: Fidelity | null
  budget: { solves_max: number; solves_used: number }
  maturity: StudyMaturity
  findings_ref: string | null
  report_ref: string | null
  pack_project: string | null
  created_by: string | null
  created_at: string
  updated_at: string
  stale: boolean
  stale_reasons: string[]
  honesty_notes: string[]
  /** Only on the POST that created a question-pack study. */
  base_project_name?: string
}

/** A ledger row's asset field that reads out of date on an option fork (provenance-graph 02, TCU-07): the
 *  verdict the fork's asset card shows, so `staleNote` words it the same. */
export interface LedgerStale {
  option_id: string
  /** The option's name: the fork the person opens to re-price this cost. */
  option_label: string
  component: string
  name: string
  field: string
  stale: StaleVerdict
}

export interface LedgerPayload {
  study_id: string
  stored: boolean
  ledger: AssumptionsLedger
  maturity: StudyMaturity
  /** By row key; absent or empty when no row's asset field is out of date. */
  stale?: Record<string, LedgerStale[]>
  /** The option forks whose costs could not be checked (unreadable): never read as fresh (GK B F1). */
  stale_unchecked?: { option_id: string; option_label: string }[]
}

// ── run and tornado records (`services/study/runner.py`, `tornado_runner.py`) ──

export type RunStatus = 'running' | 'done' | 'aborted' | 'failed'

export interface CampaignInfo {
  active: boolean
  budget_solves?: number
  spent_solves?: number
  [k: string]: unknown
}

export interface RunRecord {
  status: RunStatus
  study_id: string
  fidelity: Fidelity
  options: string[]
  solved: string[]
  current: string | null
  pending: string[]
  solves_charged: number
  campaign: CampaignInfo | null
  error: string | null
  started_at: number
  finished_at: number | null
}

export interface TornadoRecord {
  status: RunStatus
  kind: 'tornado'
  study_id?: string
  keys?: string[]
  current?: string | null
  solves_estimated?: number
  solves_charged?: number
  campaign?: CampaignInfo | null
  error?: string | null
  started_at?: number
  finished_at?: number | null
  robustness?: Robustness
}

// ── findings (`models/study.py::Findings`) ────────────────────────────────

export interface AssetSize { asset: string; p_nom_opt: number | null; e_nom_opt: number | null; unavailable: Record<string, string> }

export interface OptionResult {
  option_id: string
  label: string
  project_ref: string | null
  solve_status: SolveStatus
  sizes: AssetSize[]
  system_cost: number | null
  bill: number | null
  case_ref: string | null
  engine: Engine
  fidelity: Fidelity | null
  basis: FinancialBasis
  currency_year: number | null
  unavailable: Record<string, string>
}

export interface Verdict {
  status: SectionStatus
  class: VerdictClass | null
  sentence: string | null
  sentence_template: string | null
  facts: Record<string, Figure>
  headline_kpis: Figure[]
  drivers: string[]
  main_caveat: string | null
  option_id: string | null
  disclosures: string[]
  reasons: string[]
}

export interface TornadoRow {
  key: string
  label: string
  unit: string | null
  centre_value: number | null
  low_value: number
  high_value: number
  npv_low: number | null
  npv_high: number | null
  swing: number | null
  evaluation: 'redispatch' | 'capex_only' | 'rate_only' | null
  notes: string[]
  unavailable: Record<string, string>
}

export interface Robustness {
  status: SectionStatus
  method: 'redispatch_fixed_sizes'
  tornado: TornadoRow[]
  pending: string[]
  note: string | null
  option_id: string | null
  npv_centre: number | null
  /** ledger key -> skip code */
  skipped: Record<string, string>
  solves_charged: number
}

export interface BatteryAttribution {
  option_id: string
  status: SectionStatus
  method: 'battery_only' | 'battery_removed_same_pv'
  battery_p_nom_mw: number | null
  battery_npv: number | null
  option_npv: number | null
  reference_npv: number | null
  battery_payback_simple: number | null
  currency_year: number | null
  basis: FinancialBasis
  fidelity: Fidelity | null
  engine: Engine
  notes: string[]
  unavailable: Record<string, string>
}

export interface ValueStream {
  key: string | null
  label: string
  annual_value: number | null
  share: number | null
  engine: Engine
  basis: FinancialBasis
  /** U2: whether the tariff has an item for one of the stream's components (null: not said). */
  itemised?: boolean | null
  unavailable: Record<string, string>
}

export interface Findings {
  /** ADR-0003: false when the run did not solve its options or the baseline. */
  available: boolean
  options: OptionResult[]
  options_status: SectionStatus
  pending_options: string[]
  hashes: {
    ledger_hash: string | null; base_network_hash: string | null; option_network_hashes: Record<string, string>; intake_hash: string | null
    // U2 WP8 (plan §2 C10): the engine inputs the run gave each option fork.
    compiled_hash?: string | null; option_compiled_hashes?: Record<string, string>
    /** The versions of the solve rules that can reach a study when the run was solved. */
    solve_rules?: Record<string, number>
  }
  baseline: { project_ref: string | null; solve_status: SolveStatus; bill: number | null; case_ref: string | null; unavailable: Record<string, string> }
  verdict: Verdict
  robustness: Robustness
  explain: Array<Record<string, unknown>>
  completeness: Record<string, SectionStatus>
  honesty_notes: string[]
  battery_attribution: BatteryAttribution[]
  value_streams: ValueStream[]
  value_streams_option: string | null
  value_streams_status: SectionStatus
  /** S8: what the streams are measured against (null when not established). */
  value_streams_basis?: ValueStreamsBasis | null
}

// ── the investment case (`models/study.py::InvestmentCase`) ──────────────

export interface CashFlowYear {
  year: number
  capex: number
  replacements: number
  opex_fixed: number
  opex_variable: number
  savings: number
  salvage: number | null
  net_cash_flow: number
  discounted_cash_flow: number
  cumulative_discounted: number
  [k: string]: unknown
}

export interface CaseKpis {
  npv: number
  irr: number | null
  payback_simple: number | null
  payback_discounted: number | null
  /** U2 WP8 (§5.4): the storage LCOS of the engine that built the case, on its basis. */
  levelised_cost: number | null
  levelised_cost_basis: 'nominal' | 'real' | null
  capex_total: number
  /** U2 WP8 (§5.4): the residual value at the horizon end (was `salvage_eur`). */
  terminal_value_eur: number | null
  unavailable: Record<string, string>
  [k: string]: unknown
}

export interface InvestmentCase {
  available: boolean
  case_id: string
  study_id: string
  option_id: string
  status: SectionStatus
  basis: FinancialBasis
  currency_year: number | null
  fidelity: Fidelity | null
  engine: Engine
  horizon_years: number
  discount_rate: number
  years: CashFlowYear[]
  kpis: CaseKpis | null
  value_streams: ValueStream[]
  honesty_notes: string[]
}

// ── the report (`models/study.py::DecisionReport`) ───────────────────────

export interface ReportDisclosure { code: string; text: string; source: 'study' | 'tariff' | 'fallback' }

export interface DecisionReport {
  /** ADR-0003: true when the report's verdict is established. */
  available: boolean
  study_id: string
  question_id: string
  generated_at: string
  study_name: string | null
  question_title: string | null
  facts: Record<string, Figure>
  required_disclosures: ReportDisclosure[]
  evidence_gaps: string[]
  not_established: string[]
  honesty_help: Record<string, string>
  basis: FinancialBasis
  currency_year: number | null
  fidelity: Fidelity | null
  maturity: StudyMaturity
  sections: Record<string, { status: SectionStatus; note: string | null; payload: unknown }>
  completeness: Record<string, SectionStatus>
  /** Recomputed on every read (one hash rule with the case route's 409). */
  stale: boolean
  stale_reasons: string[]
  /** The report's verdict on the provenance graph (PG-05): which edges broke, and whether each needs a run. */
  verdict?: GraphVerdict
  honesty_notes: string[]
}

// ── the intake's reads (S8 routes) ───────────────────────────────────────

export interface LoadProfileInfo { profile_id: string; label: string; source: string; synthetic: boolean; note: string }

export interface StudyLibrary {
  library_version: string | null
  currency_year: number
  default_tariff_id: string
  tariffs: Tariff[]
  load_profiles: LoadProfileInfo[]
  load_units: Array<'kW' | 'MW'>
}

export type PreviewPart<T> = ({ status: 'ok' } & T) | { status: 'not_established'; error_kind: string; message: string }

export interface LoadPreview {
  hours: number
  unit: 'kW' | 'MW'
  has_timestamps: boolean
  annual_mwh: number
  peak_mw: number
  connection_mw: number | null
  peak_exceeds_connection: boolean
  notes: string[]
  warnings: Array<{ code: string; message: string }>
}

export interface IntakePreview {
  load: PreviewPart<LoadPreview>
  bill: PreviewPart<{ bill: Bill; tariff: Tariff; notes: string[] }>
}

// ── supply architectures (homer-parity 03a) and the grid-extension break-even (03d) ──

/** The bare record the "Grid extension vs island" card keeps on the open project (not a
 *  question template, so it runs no pack). Study lists leave it out: the card owns it. */
export const GRID_EXTENSION_QUESTION_ID = 'grid_extension'
export const GRID_EXTENSION_STUDY_NAME = 'Grid extension vs island'

export type SupplyArchitectureRowStatus = 'ok' | 'infeasible' | 'failed' | 'not_reached'

export interface SupplyArchitectureSize {
  asset: string
  component: string
  extendable: boolean
  size: number | null
  unit: string
}

/** One row of the 03a table (`services/study/supply_architectures.py`); figures are null unless `ok`. */
export interface SupplyArchitectureRow {
  architecture_id: string
  label: string
  groups: string[]
  status: SupplyArchitectureRowStatus
  total_cost_eur_per_year: number | null
  capex_eur: number | null
  renewable_fraction: number | null
  sizes: SupplyArchitectureSize[]
}

/** `GET …/supply-architectures`: the running comparison's progress, else the last table. */
export interface SupplyArchitecturesRecord {
  /** `running` while it runs; the finished run's status (`done`, `aborted`, `failed`), or
   *  `not_evaluated` when the stored record cannot be read. */
  status: string
  architectures?: string[]
  current?: string | null
  solves_estimated?: number
  solves_charged?: number
  rows?: SupplyArchitectureRow[]
  best_architecture_id?: string | null
  /** Systems whose cost is within the plans' precision of the cheapest one's. */
  undecided_with?: string[]
  stale?: boolean
  error?: string | null
}

/** The basis the grid side is declared in; it must equal the study's on every field. */
export interface GridBasis {
  currency: string
  currency_year: number
  discount_rate: number
  horizon_years: number
}

export interface GridExtensionRequest {
  architecture_id: string
  eur_per_km: number
  grid_supply_npc: number
  grid_basis: GridBasis
  fixed_eur?: number
  max_km?: number
}

export type GridExtensionStatus =
  | 'break_even' | 'offgrid_cheaper_everywhere' | 'grid_cheaper_everywhere'
  | 'beyond_max_km' | 'break_even_not_established'

/** `POST …/grid-extension-break-even` (`routers/grid_extension.py`): `km` is null unless
 *  `break_even` or `beyond_max_km` (ADR-0001: never read as 0). */
export interface GridExtensionResult {
  status: GridExtensionStatus
  km: number | null
  message?: string
  reason?: string
  invalid?: string[]
  architecture_id: string
  total_cost_eur_per_year: number
  offgrid_npc: number
  basis: GridBasis
  approximation: string
}

// ── errors ────────────────────────────────────────────────────────────────

/** A refusal the UI renders in words: HTTP status, the typed code, the backend's message. */
export interface StudyError {
  status: number | null
  code: string | null
  message: string
}

/** Read `{detail: {error_kind|code, message}}` (or a string detail) off an axios error. */
export function studyError(e: unknown): StudyError {
  if (axios.isAxiosError(e)) {
    const status = e.response?.status ?? null
    const detail = (e.response?.data as { detail?: unknown } | undefined)?.detail
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const d = detail as { error_kind?: unknown; code?: unknown; message?: unknown }
      const code = typeof d.error_kind === 'string' ? d.error_kind
        : typeof d.code === 'string' ? d.code : null
      return { status, code, message: typeof d.message === 'string' ? d.message : String(e.message) }
    }
    if (typeof detail === 'string') return { status, code: null, message: detail }
    return { status, code: null, message: e.message }
  }
  const s = e as { status?: number; code?: string; message?: string } | null
  return { status: s?.status ?? null, code: s?.code ?? null, message: s?.message ?? String(e) }
}

// ── the client ────────────────────────────────────────────────────────────

// Every call renders its own refusal in place (a typed code with copy), so
// the interceptor's generic toast is skipped.
const Q = { skipErrorToast: true } as const
const base = (project: string) => `/projects/${encodeURIComponent(project)}/studies`
const item = (project: string, studyId: string) => `${base(project)}/${encodeURIComponent(studyId)}`

/** Absolute URLs for downloads (the browser follows them; not axios). */
export const studyUrls = {
  ledgerCsv: (project: string, studyId: string) => `/api${item(project, studyId)}/ledger.csv`,
  caseXlsx: (project: string, studyId: string, optionId: string) =>
    `/api${item(project, studyId)}/options/${encodeURIComponent(optionId)}/case.xlsx`,
  reportHtml: (project: string, studyId: string) => `/api${item(project, studyId)}/report.html`,
  reportDocx: (project: string, studyId: string) => `/api${item(project, studyId)}/report.docx`,
  reportXlsx: (project: string, studyId: string) => `/api${item(project, studyId)}/report.xlsx`,
}

export type Availability =
  | { available: true }
  | { available: false; code: string; message: string }

export const decisionStudiesApi = {
  /** Whether the study routes answer at all (multi-user mode), probed with a
   * list call on `project`: the refusal fires before project resolution. */
  async availability(project: string): Promise<Availability> {
    try {
      await client.get(`${base(project)}/`, Q)
      return { available: true }
    } catch (e) {
      const err = studyError(e)
      if (err.code === 'decision_studies_unavailable') {
        return { available: false, code: err.code, message: err.message }
      }
      throw e
    }
  },
  list: (project: string) =>
    client.get<DecisionStudy[]>(`${base(project)}/`, Q).then(r => r.data),
  create: (project: string, body: { question_id: string; name: string; intake: StudyIntake; project_name?: string }) =>
    client.post<DecisionStudy>(`${base(project)}/`, body, Q).then(r => r.data),
  get: (project: string, studyId: string) =>
    client.get<DecisionStudy>(item(project, studyId), Q).then(r => r.data),
  /** Per-step apply (spec decision 18): `step` may only carry `intake[step]`. */
  patchStep: (project: string, studyId: string, step: string, value: unknown) =>
    client.patch<DecisionStudy>(item(project, studyId), { step, intake: { [step]: value } }, Q).then(r => r.data),
  remove: (project: string, studyId: string) =>
    client.delete(item(project, studyId), Q).then(() => undefined),

  library: (project: string) =>
    client.get<StudyLibrary>(`${base(project)}/library`, Q).then(r => r.data),
  preview: (project: string, intake: StudyIntake) =>
    client.post<IntakePreview>(`${base(project)}/preview`, { intake }, Q).then(r => r.data),

  ledger: (project: string, studyId: string) =>
    client.get<LedgerPayload>(`${item(project, studyId)}/ledger`, Q).then(r => r.data),
  putLedger: (project: string, studyId: string, body: {
    rows?: Array<{ key: string; value: number; unit: string; source?: string; source_year?: number; currency_year?: number }>
    reseed?: boolean
    reset?: string[]
  }) => client.put<LedgerPayload>(`${item(project, studyId)}/ledger`, body, Q).then(r => r.data),

  startRun: (project: string, studyId: string, body: { fidelity?: Fidelity; budget_solves?: number } = {}) =>
    client.post<RunRecord>(`${item(project, studyId)}/run`, body, Q).then(r => r.data),
  run: (project: string, studyId: string) =>
    client.get<RunRecord>(`${item(project, studyId)}/run`, Q).then(r => r.data),
  abortRun: (project: string, studyId: string) =>
    client.post<{ status: RunStatus; aborting: boolean }>(`${item(project, studyId)}/run/abort`, {}, Q).then(r => r.data),

  findings: (project: string, studyId: string) =>
    client.get<Findings>(`${item(project, studyId)}/findings`, Q).then(r => r.data),
  startTornado: (project: string, studyId: string, body: { budget_solves?: number } = {}) =>
    client.post<TornadoRecord>(`${item(project, studyId)}/findings/tornado`, body, Q).then(r => r.data),
  tornado: (project: string, studyId: string) =>
    client.get<TornadoRecord>(`${item(project, studyId)}/findings/tornado`, Q).then(r => r.data),
  abortTornado: (project: string, studyId: string) =>
    client.post<{ status: RunStatus; aborting: boolean }>(`${item(project, studyId)}/findings/tornado/abort`, {}, Q).then(r => r.data),

  optionCase: (project: string, studyId: string, optionId: string) =>
    client.get<InvestmentCase>(`${item(project, studyId)}/options/${encodeURIComponent(optionId)}/case`, Q).then(r => r.data),

  assembleReport: (project: string, studyId: string) =>
    client.post<DecisionReport>(`${item(project, studyId)}/report`, {}, Q).then(r => r.data),
  report: (project: string, studyId: string) =>
    client.get<DecisionReport>(`${item(project, studyId)}/report`, Q).then(r => r.data),

  /** The study's own settings (here: its currency year); the intake goes through `patchStep`. */
  patchSettings: (project: string, studyId: string, settings: { currency_year?: number }) =>
    client.patch<DecisionStudy>(item(project, studyId), { settings }, Q).then(r => r.data),

  startSupplyArchitectures: (project: string, studyId: string,
                             body: { architectures?: string[]; budget_solves?: number } = {}) =>
    client.post<SupplyArchitecturesRecord>(`${item(project, studyId)}/supply-architectures`, body, Q)
      .then(r => r.data),
  supplyArchitectures: (project: string, studyId: string) =>
    client.get<SupplyArchitecturesRecord>(`${item(project, studyId)}/supply-architectures`, Q).then(r => r.data),
  abortSupplyArchitectures: (project: string, studyId: string) =>
    client.post<{ status: string; aborting: boolean }>(`${item(project, studyId)}/supply-architectures/abort`, {}, Q)
      .then(r => r.data),
  gridExtensionBreakEven: (project: string, studyId: string, body: GridExtensionRequest) =>
    client.post<GridExtensionResult>(`${item(project, studyId)}/grid-extension-break-even`, body, Q)
      .then(r => r.data),
}
