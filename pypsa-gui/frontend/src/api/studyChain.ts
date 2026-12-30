// The study chain's assumptions summary, `GET /projects/{name}/study-chain/assumptions`
// (`services/study_chain/data_gaps.py`, DC chain 05). One row per assumption.
import toast from 'react-hot-toast'
import client, { formatApiDetail } from './client'
import { nk } from '../utils/queryKeys'
import type { FlowTarget } from './flow'

export type AssumptionProvenance =
  'library' | 'user' | 'imported' | 'measured' | 'assumed' | 'client-supplied' | 'datasheet'

export type AssumptionStatus = 'confirmed' | 'provisional'

/** One cell the read-back refused (DC chain 41): where it is and what is allowed. */
export interface DataRequestProblem {
  sheet: string
  cell: string
  key: string
  problem: string
  allowed?: [number | null, number | null]
}

export interface DataRequestResult { applied: number, problems: DataRequestProblem[] }

export interface AssumptionFix {
  card: string
  section: string
  component: string
  entity: string
  field: string
}

export interface AssumptionRow {
  key: string
  stage: string
  label: string
  shown: string
  provenance: AssumptionProvenance
  /** A supplied answer's status (`confirmed` / `provisional`); null otherwise. */
  status?: AssumptionStatus | null
  /** true moves the result, false does not, null is not known yet. */
  moves_result: boolean | null
  source: string | null
  /** record: a current stage record measured it; static: the app expects it; unknown: nothing says. */
  moves_source: 'record' | 'static' | 'unknown'
  stale: boolean
  unreadable: boolean
  /** Keys of rows from other sources that name the same input with a different value. */
  conflicts_with: string[]
  /** The input that edits it; null where no GUI field does (no "›"). */
  fix: AssumptionFix | null
}

export const studyChainApi = {
  getAssumptions: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain/assumptions`,
      { skipErrorToast: true } as never)
      .then(r => (r.data as { rows: AssumptionRow[] }).rows),

  /** The data-request workbook: one sheet per asset class for the assumptions still open. */
  downloadDataRequest: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain/data-request`,
      { skipErrorToast: true, responseType: 'blob' } as never).then(r => r.data as Blob),
  /** Reads the filled workbook back; a refused cell is in `problems`, not applied. */
  uploadDataRequest: (project: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return client.post(`/projects/${encodeURIComponent(project)}/study-chain/data-request`, fd,
      { skipErrorToast: true } as never).then(r => r.data as DataRequestResult)
  },
}

// ── Study basis (DC chain 40), the `basis` of `GET /projects/{name}/study-chain` ──
// (`services/study_chain/basis.py`): the system boundary and the criteria a study is judged by.

export type PassRule = '<=' | '>=' | 'within' | 'reported'

export interface StudyCriterion {
  /** A number, a [low, high] band (`within`), or null when nothing is set (`reported`). */
  value: number | [number, number] | null
  unit: string
  pass_rule: PassRule
  /** `code`: a public code or standard, cited; `user_choice`: assumed or typed, with a note. */
  source: 'code' | 'user_choice'
  metric?: string
  cite?: string
  note?: string
}

export interface StudyBoundary {
  poc: { bus: string | null, link: string | null } | null
  assets_in: string[]
  assets_out: string[]
  grid_role: 'island' | 'grid_connected' | 'both'
  /** Why the boundary was last changed (40b S2b); absent on the template default. */
  note?: string
}

export interface StudyBasis {
  schema_version: number
  boundary: StudyBoundary
  criteria: Record<string, StudyCriterion>
}

/** The basis, whether it is the template default, and why it cannot be read (basis null then). */
export interface StudyBasisState {
  basis: StudyBasis | null
  default: boolean
  problem: string | null
  /** The criteria a stored basis changed from the template default (40b S2); settings never listed. */
  overridden?: string[]
  /** The template default of each overridden criterion, so a view shows what the change departs from. */
  defaults?: Record<string, StudyCriterion>
}

/** The study basis's query key (`GET /study-chain`). Every write that moves the basis
 *  invalidates it: the basis writes, a goal or solver-settings save, a finance save. */
export const studyBasisKey = (project: string | null) => nk(project, 'study-chain', 'state')

export const studyBasisApi = {
  get: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain`, { skipErrorToast: true } as never)
      .then(r => (r.data as { basis: StudyBasisState }).basis),
  /** Override one criterion as a user choice, with why. 422 names the criterion and field; nothing is stored. */
  putCriterion: (project: string, cid: string, value: StudyCriterion['value'], note: string) =>
    client.put(
      `/projects/${encodeURIComponent(project)}/study-chain/basis/criteria/${encodeURIComponent(cid)}`,
      { value, note }, { skipErrorToast: true } as never,
    ).then(r => r.data as StudyBasisState),
  /** Put one criterion back to the template default (undo an override). */
  deleteCriterion: (project: string, cid: string) =>
    client.delete(
      `/projects/${encodeURIComponent(project)}/study-chain/basis/criteria/${encodeURIComponent(cid)}`,
      { skipErrorToast: true } as never,
    ).then(r => r.data as StudyBasisState),
  /** Replace the system boundary, with why (required); the criteria stay as stored. */
  putBoundary: (project: string, boundary: StudyBoundary, note: string) =>
    client.put(
      `/projects/${encodeURIComponent(project)}/study-chain/basis/boundary`,
      { ...boundary, note }, { skipErrorToast: true } as never,
    ).then(r => r.data as StudyBasisState),
}

// ── Stage rows (DC COH 17), the `stages` of `GET /projects/{name}/study-chain` ──
// (`services/study_chain/record.py`): one row per stage in run order, `label` the one word map
// the harness workflow `dc-study-chain` shares (`STAGE_LABELS`).

export type StageStatus =
  'not_run' | 'running' | 'done' | 'out_of_date' | 'failed' | 'skipped' | 'unreadable' | 'not_applicable'

export type StageRun = 'optimisation' | 'reliability_study' | 'load_profile'

export interface StageVerdict { state: 'reached' | 'missed' | 'not_decided', line: string, note?: string }

export interface StageRow {
  stage: string
  label: string
  status: StageStatus
  /** What moved since the record: `ledger:<key>`, `ledger_new:<the row's name>`, `basis:<id>`, `network`, `upstream:<stage>:<status|changed>`, `all_periods`, `connection_schedule`, `branch_limits`, `sizes`, `study_settings:<which>`, `study_rules`, `load_run`, `load_run_gone`. */
  stale_because: string[]
  problem: string | null
  /** A running or failed attempt; `reason` says why a run failed. */
  attempt?: { status: string, reason: string | null, at?: string | null } | null
  /** The stage's stored record; `ran_at` is when it ran. */
  record?: { ran_at?: string | null, verdict?: StageVerdict | null } | null
  /** A done stage's answer on its goal: stored with the reliability study, worked out on this read for the load. */
  verdict?: StageVerdict | null
  /** What a done stage does and does not say, where its name leaves that open; or what is still missing after its study ran. */
  covers?: string | null
  /** `where`: whether the app tracks the stage on this project ("here"), `by`: what marks it; `line`: what more there is to say about it, `lines` the same with only that mode's place. */
  marking?: { where: string, by?: string[], line: string | null, lines?: { guided: string, expert: string } } | null
  /** The state to read in place of the status, where the status alone would mislead. */
  state?: string | null
  /** The user's own runs that bring an open stage forward, in order, and the sentence that asks for them on an out-of-date one. */
  next_run?: { runs: StageRun[], text: string | null } | null
  /** Set on a stage that is not known to apply to the site: it does not, the app can't tell, or it can't check now. */
  applies?: 'absent' | 'undecided' | 'unread'
}

export interface StudyChainStages { started: boolean, readable: boolean, stages: StageRow[] }

/** The stage rows' query key; under `studyBasisKey`, so every basis write refreshes it too. */
export const studyStagesKey = (project: string | null) => [...studyBasisKey(project), 'stages']

export const studyStagesApi = {
  get: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain`, { skipErrorToast: true } as never)
      .then(r => {
        const d = r.data as Partial<StudyChainStages>
        return { started: d.started === true, readable: d.readable !== false, stages: d.stages ?? [] } as StudyChainStages
      }),
}

/** DC chain 46b: one limit of the power-quality check at the point of connection. `unknown` means the
 *  limit cannot be judged (an input is missing), never a pass. */
export interface PqLimitRow {
  id: string
  label: string
  value: number | null
  limit: number | null
  unit: string
  margin: number | null
  verdict: 'pass' | 'fail' | 'unknown'
  source: string
  note: string
}

export interface PqEmissionRow {
  unit: string
  label: string
  rated_mva: number | null
  harmonic_source: string | null
  spectrum_source: string | null
  thd_pct: number | null
  source: string
}

export interface PqFlickerInterval {
  unit: string
  window: string
  interval: number
  step_mw: number
  changes_per_min: number | null
  pst: number | null
  d_pct: number | null
}

/** `fix`: the field that supplies the input, when the backend knows it (a unit's spectrum on its network Load, 46c).
 *  `unreadable`: the input is stored but cannot be read, so the unit is not judged. */
export interface PqDataGap {
  key: string, label: string, why: string
  fix?: FlowTarget | null
  unreadable?: boolean
}
/** The check record against the live check (46c): never `current` without a live fingerprint to compare. */
export type PqRecordState = 'none' | 'current' | 'stale' | 'unknown'

/** `GET /study-chain/power-quality`: read only; the 06 windows are read back, never regenerated. */
export interface PowerQualityCheck {
  verdict: 'pass' | 'fail' | 'incomplete'
  qualifier: string | null
  /** True while any unit rests on the harmonic screen's demo spectra (GK A P2). */
  indicative: boolean
  demo_units: number
  /** True only while the check record is current (46c); it is a check record, never a stage. */
  recorded: boolean
  record_state: PqRecordState
  fingerprint: string
  worst: Pick<PqLimitRow, 'id' | 'label' | 'value' | 'limit' | 'unit' | 'margin'> | null
  rows: PqLimitRow[]
  emissions: PqEmissionRow[]
  flicker: { units: PqFlickerInterval[] } | null
  data_gaps: PqDataGap[]
  windows_state: 'current' | 'stale' | 'none'
  ledger: string[]
}

export const powerQualityKey = (project: string | null) => nk(project, 'study-chain', 'power-quality')
/** The assumptions summary's key: a recorded check's gaps join it (46c). */
export const studyAssumptionsKey = (project: string | null) => nk(project, 'study-chain', 'assumptions')

/** The refusals the card shows in place (no toast): not a data centre, not known, not open. Any other failure keeps
 *  the app's error toast (review-ux al). `network_busy` is tried again, then said in the card (`BusyRead`). */
export const PQ_QUIET_KINDS: ReadonlySet<string> = new Set(['pq_not_dc', 'pq_dc_not_known', 'project_not_open', 'network_busy'])

export const powerQualityApi = {
  get: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain/power-quality`,
      { skipErrorToast: true } as never)
      .then(r => r.data as PowerQualityCheck)
      .catch((err: unknown) => {
        const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
        const kind = detail && typeof detail === 'object' && 'error_kind' in detail
          ? String((detail as { error_kind: unknown }).error_kind) : null
        if (!kind || !PQ_QUIET_KINDS.has(kind)) {
          const msg = formatApiDetail(detail ?? (err as Error)?.message)
          toast.error(msg, { id: msg })
        }
        throw err
      }),
  /** `POST .../power-quality/record`: record the check; answers the view as GET reads it. A refusal keeps the
   *  app's error toast (nothing typed is discarded). */
  record: (project: string) =>
    client.post(`/projects/${encodeURIComponent(project)}/study-chain/power-quality/record`)
      .then(r => r.data as PowerQualityCheck),
}
